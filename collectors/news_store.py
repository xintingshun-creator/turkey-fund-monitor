"""Automated news pipeline: translate -> score -> persist -> rotate daily brief.

Design goals:
  * Real data only. Every stored row keeps the ORIGINAL published date from the
    source and the exact moment WE fetched it — they are never conflated.
  * Automatic Turkish -> Chinese translation via MyMemory (free, no key). If
    translation fails, the item is stored with title_zh = "" and is simply not
    eligible for the brief; we never fabricate a Chinese headline.
  * Importance scoring is deterministic and transparent (see score_importance).
  * Idempotent: re-running never duplicates; new versions update in place.
  * Failure-safe: a failed collection never deletes or overwrites good rows.
  * V4.0 daily rotation: the visible brief keeps exactly four items. At most
    ONE real, newer, non-duplicate story is promoted per Asia/Shanghai calendar day;
    it replaces the oldest item in the current brief and the other three stay
    untouched. If no qualifying story exists, the brief is left unchanged and
    the reason is recorded in the run log for the next scheduled retry.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

import config as C
from app.db import db, get_setting, set_setting, utcnow_iso

SHANGHAI = ZoneInfo("Asia/Shanghai")
TRANSLATE_URL = "https://api.mymemory.translated.net/get"
MAX_TRANSLATE_CHARS = 180

BRIEF_SIZE = 4
BRIEF_SETTING_KEY = "news_brief_ids"
BRIEF_MAX_AGE_DAYS = 7

# Category weights — the brief prioritises macro / monetary policy / real
# estate / capital markets / fund industry, exactly as requested.
CAT_WEIGHT = {
    "macro": 3, "monetary": 3, "real_estate": 2,
    "market": 2, "fund": 2, "regulation_business": 3, "general": 0,
}
# Keyword boosters for "importance".
IMPORTANT_TERMS = [
    "faiz", "faiz kararı", "merkez bankası", "enflasyon", "resesyon",
    "büyüme", "kurlar", "dolar", "euro", "gayrimenkul", "fon", "hisse",
    "borsa", "regülasyon", "vergi", "istihdam", "cari açık", "MB",
]


def ensure_news_table() -> None:
    """Create the news tables if they do not exist. Safe to call any time."""
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS news_items (
            id              TEXT PRIMARY KEY,       -- stable hash of original title
            title_original  TEXT NOT NULL,
            title_zh        TEXT NOT NULL DEFAULT '',
            summary_zh      TEXT NOT NULL DEFAULT '',
            category        TEXT NOT NULL DEFAULT '',
            category_label  TEXT NOT NULL DEFAULT '',
            source_id       TEXT NOT NULL,
            source_name     TEXT NOT NULL,
            published       TEXT,                   -- ORIGINAL source date YYYY-MM-DD
            fetched_at      TEXT NOT NULL,          -- when WE retrieved it (UTC)
            link            TEXT NOT NULL,
            body_original   TEXT,
            importance      INTEGER NOT NULL DEFAULT 0,
            brief_date      TEXT,                   -- YYYY-MM-DD Asia/Shanghai; NULL = not selected
            raw_payload     TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_news_pub ON news_items(published DESC);
        CREATE INDEX IF NOT EXISTS idx_news_brief ON news_items(brief_date DESC, importance DESC);

        CREATE TABLE IF NOT EXISTS news_runs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at      TEXT NOT NULL,
            finished_at     TEXT,
            state           TEXT NOT NULL,          -- ok / partial / no_content / all_failed
            fetched_total   INTEGER NOT NULL DEFAULT 0,
            matched_total   INTEGER NOT NULL DEFAULT 0,
            inserted        INTEGER NOT NULL DEFAULT 0,
            updated         INTEGER NOT NULL DEFAULT 0,
            translated      INTEGER NOT NULL DEFAULT 0,
            brief_date      TEXT,
            brief_ids       TEXT,
            brief_action    TEXT,                   -- replaced / skipped_* 
            brief_added_id  TEXT,
            brief_removed_id TEXT,
            brief_reason    TEXT,
            error           TEXT
        );
        """)
        # Existing databases were created before the rotation audit columns
        # existed. ALTER is skipped in read-only deployments (the committed DB
        # is migrated by the writable GitHub Actions collector before deploy).
        if not C.READ_ONLY:
            cols = {r["name"] for r in con.execute("PRAGMA table_info(news_runs)")}
            for name in ("brief_action", "brief_added_id", "brief_removed_id",
                         "brief_reason"):
                if name not in cols:
                    con.execute("ALTER TABLE news_runs ADD COLUMN %s TEXT" % name)


def _stable_id(title: str) -> str:
    import hashlib
    norm = re.sub(r"\s+", " ", (title or "").strip().lower())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:20]


def translate_tr_zh(text: str) -> tuple[str, str]:
    """Translate Turkish to Simplified Chinese. Returns (translation, engine).

    Returns ("", "failed:<reason>") when no real translation is available —
    never returns a made-up string.
    """
    text = (text or "").strip()
    if not text:
        return "", "empty"
    if len(text) > MAX_TRANSLATE_CHARS:
        text = text[:MAX_TRANSLATE_CHARS]
    params = urllib.parse.urlencode({
        "q": text, "langpair": "tr|zh-CN",
    })
    url = TRANSLATE_URL + "?" + params
    # macOS Python does not read the system keychain, so urllib's default
    # context rejects MyMemory's perfectly valid certificate. Reuse the
    # project's verified CA bundle (exported from the macOS keychain by
    # collectors.base) — full verification, never disabled TLS. This is the
    # same context the TEFAS / FX collectors already use successfully.
    try:
        from collectors.base import _verified_context
        ssl_ctx = _verified_context()
    except Exception:  # noqa: BLE001
        ssl_ctx = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
            })
            if ssl_ctx is not None:
                with urllib.request.urlopen(req, timeout=25, context=ssl_ctx) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            else:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            translated = (data.get("responseData") or {}).get("translatedText", "")
            if not translated or data.get("responseStatus") != 200:
                raise ValueError("empty translation response")
            # MyMemory occasionally returns the source back when it has no match.
            if translated.strip().lower() == text.strip().lower():
                return "", "no_translation"
            return translated.strip(), "mymemory"
        except Exception as exc:  # noqa: BLE001
            if attempt == 2:
                return "", "failed:%s:%s" % (type(exc).__name__, str(exc)[:60])
            time.sleep(1 + attempt)
    return "", "failed"


def score_importance(item: dict) -> int:
    """Deterministic 0-10 importance score, high = more important."""
    score = CAT_WEIGHT.get(item.get("category", ""), 0)
    title = (item.get("title_original") or "")
    low = title.lower()
    hits = 0
    for term in IMPORTANT_TERMS:
        if term.lower() in low:
            hits += 1
    score += min(hits, 4)
    # A real, source-provided publication date is required for freshness.
    if item.get("published"):
        score += 1
    return min(score, 10)


def _brief_sort_key(row) -> tuple:
    """Newest first; importance breaks same-day ties; id keeps it stable."""
    return ((row["published"] or ""), int(row["importance"] or 0), row["id"])


def _get_active_brief(con, today: str, *, persist: bool = True) -> list:
    """Return the current four-item brief, newest first.

    The authoritative membership is the JSON list in settings. The legacy
    ``brief_date`` markers are still maintained for the API/status layer, but
    they can span several days because only one item is replaced per day. The
    first run after upgrading bootstraps the setting from the existing brief.
    """
    raw = get_setting(con, BRIEF_SETTING_KEY)
    if raw:
        try:
            ids = json.loads(raw)
        except (TypeError, ValueError):
            ids = None
        if isinstance(ids, list) and ids and len(ids) <= BRIEF_SIZE:
            marks = ",".join("?" for _ in ids)
            rows = con.execute(
                "SELECT id, title_zh, title_original, category, category_label, "
                "source_name, published, link, importance, fetched_at "
                "FROM news_items WHERE title_zh <> '' AND id IN (%s)" % marks,
                tuple(ids),
            ).fetchall()
            if len(rows) == len(ids):
                return sorted(rows, key=_brief_sort_key, reverse=True)

    # Legacy / first-run bootstrap: prefer the newest brief_date cohort, then
    # fill from the remaining marked rows. On the existing production DB this
    # selects the four rows with brief_date=2026-12-15 and drops the stale
    # 2026-12-14 marker left by the old "re-select four daily" logic.
    rows = con.execute("""
        SELECT id, title_zh, title_original, category, category_label,
               source_name, published, link, importance, fetched_at
        FROM news_items
        WHERE brief_date IS NOT NULL AND title_zh <> ''
        ORDER BY brief_date DESC, published DESC, importance DESC, id
        LIMIT ?
    """, (BRIEF_SIZE,)).fetchall()
    if not rows:
        rows = con.execute("""
            SELECT id, title_zh, title_original, category, category_label,
                   source_name, published, link, importance, fetched_at
            FROM news_items
            WHERE title_zh <> ''
              AND published IS NOT NULL AND published <> ''
              AND published >= date(?, ?)
            ORDER BY published DESC, importance DESC, id
            LIMIT ?
        """, (today, "-%d day" % BRIEF_MAX_AGE_DAYS, BRIEF_SIZE)).fetchall()

    rows = sorted(rows, key=_brief_sort_key, reverse=True)
    if persist and not C.READ_ONLY:
        ids = [r["id"] for r in rows]
        if ids:
            marks = ",".join("?" for _ in ids)
            con.execute(
                "UPDATE news_items SET brief_date=NULL "
                "WHERE brief_date IS NOT NULL AND id NOT IN (%s)" % marks,
                tuple(ids),
            )
            for r in rows:
                con.execute(
                    "UPDATE news_items SET brief_date=COALESCE(brief_date, ?) "
                    "WHERE id=?", (today, r["id"]))
        else:
            con.execute("UPDATE news_items SET brief_date=NULL "
                        "WHERE brief_date IS NOT NULL")
        set_setting(con, BRIEF_SETTING_KEY, json.dumps(ids))
    return rows


def _norm_link(value: str | None) -> str:
    s = (value or "").strip().lower()
    s = re.sub(r"^https?://(www\.)?", "", s)
    return s.rstrip("/")


def _duplicate_against_brief(cand, active_rows: list) -> bool:
    """True if cand repeats any story already visible in the brief.

    Combines exact/near title matching, the shared-prefix rule, identical
    links, and the collector's cross-outlet same-event detector so a reworded
    headline for one event cannot take a second slot.
    """
    ck = _title_key(cand["title_zh"], cand["title_original"])
    try:
        from collectors import news as news_collector
    except Exception:  # noqa: BLE001
        news_collector = None
    for row in active_rows:
        rk = _title_key(row["title_zh"], row["title_original"])
        if ck and rk:
            if ck == rk:
                return True
            if SequenceMatcher(None, ck, rk).ratio() >= 0.86:
                return True
        if _is_dupe(ck, cand["source_name"], cand["published"],
                    [(rk, row["source_name"], row["published"])]):
            return True
        if _norm_link(cand["link"]) == _norm_link(row["link"]):
            return True
        if news_collector is not None:
            try:
                if news_collector._same_event(dict(cand), dict(row)):
                    return True
            except Exception:  # noqa: BLE001
                pass
    return False


# Breaking-news override: a genuinely major event may replace a low-value old
# item even after the day's regular one-item update has already happened.
MAJOR_TERMS = [
    "faiz kararı", "politika faizi", "faiz indirim", "faiz artır",
    "ppk", "para politikası kurulu", "merkez bankası", "央行", "利率决议",
    "降息", "加息", "监管", "spk", "bddk", "resmi gazete",
    "yönetmelik", "tebliğ", "konut kredisi", "gayrimenkul yatırım",
    "düzenleme", "sermaye piyasası kurulu",
]


def _is_major(cand) -> bool:
    title = ((cand["title_zh"] or "") + " " + (cand["title_original"] or "")).lower()
    if any(term.lower() in title for term in MAJOR_TERMS):
        return True
    try:
        return int(cand["importance"] or 0) >= 8
    except (TypeError, ValueError):
        return False


def _select_daily_candidate(con, active_rows: list, today: str):
    """Pick ONE newer, real, translated, non-duplicate story.

    Returns (candidate_dict | None, reason). The candidate must be strictly
    newer (by source publication date) than the oldest visible item: replacing
    an item with an equally old or older story would not be an update.
    Candidate freshness window: the last 24 hours (today and yesterday in
    Asia/Shanghai, since source dates are date-granular); when that yields no
    qualifying story the brief stays unchanged rather than padding with stale
    or fabricated news.
    """
    if not active_rows:
        return None, "no_active_brief"
    oldest = active_rows[-1]
    oldest_pub = oldest["published"] or ""
    active_ids = [r["id"] for r in active_rows]
    active_cats = {(r["category"] or "") for r in active_rows}
    marks = ",".join("?" for _ in active_ids)
    candidates = con.execute("""
        SELECT id, title_zh, title_original, category, category_label,
               source_name, published, link, importance, fetched_at
        FROM news_items
        WHERE title_zh <> ''
          AND brief_date IS NULL
          AND published IS NOT NULL AND published <> ''
          AND published >= date(?, ?)
          AND published <= date(?, '+1 day')
          AND id NOT IN (%s)
        ORDER BY published DESC, importance DESC, fetched_at DESC, id
        LIMIT 300
    """ % marks, (today, "-1 day", today, *active_ids)).fetchall()
    if not candidates:
        return None, "no_new_translated_news"

    # Freshness first; within the same publication date prefer a direction not
    # yet represented in the visible four-item brief (four-direction coverage).
    candidates = sorted(
        candidates,
        key=lambda c: (
            c["published"] or "",
            0 if (c["category"] or "") not in active_cats else 1,
            int(c["importance"] or 0),
            c["fetched_at"] or "",
        ),
        reverse=True,
    )

    saw_newer = False
    for cand in candidates:
        if oldest_pub and (cand["published"] or "") <= oldest_pub:
            # Sorted newest first: everything left is no newer than the item
            # we would replace, so this run must leave the brief untouched.
            break
        saw_newer = True
        if _duplicate_against_brief(cand, active_rows):
            continue
        return dict(cand), None
    return None, ("all_newer_candidates_are_duplicates" if saw_newer
                  else "no_newer_eligible_news")


def _apply_daily_rotation(con, today: str, report_state: str) -> dict:
    """Promote one story per Asia/Shanghai day, replacing the oldest slot.

    A genuinely major event (central-bank decision, SPK/BDDK rule, official
    gazette regulation, major real-estate policy) may additionally replace a
    low-value old item at any time of day.
    """
    active = _get_active_brief(con, today, persist=True)
    active_ids = [r["id"] for r in active]
    base = {"action": "skipped_no_candidate", "added_id": None,
            "removed_id": None, "reason": None, "brief_ids": active_ids}

    if not active:
        base.update(action="skipped_no_active_brief", reason="no_active_brief")
        return base
    if report_state == "all_failed":
        base.update(action="skipped_collection_failed",
                    reason="news_sources_unavailable")
        return base

    done = con.execute(
        "SELECT 1 FROM news_runs WHERE brief_date=? "
        "AND brief_action IN ('replaced','replaced_major') "
        "LIMIT 1", (today,)).fetchone()

    candidate, reason = _select_daily_candidate(con, active, today)
    if not candidate:
        base.update(action="skipped_no_candidate", reason=reason)
        return base

    if done and not _is_major(candidate):
        # The day's one regular update already happened; only a major event
        # is allowed to churn the visible list again.
        base.update(action="skipped_already_updated",
                    reason="one_update_per_day")
        return base

    oldest = active[-1]
    con.execute("UPDATE news_items SET brief_date=NULL WHERE id=?",
                (oldest["id"],))
    con.execute("UPDATE news_items SET brief_date=? WHERE id=?",
                (today, candidate["id"]))
    new_ids = [candidate["id"]] + [r["id"] for r in active
                                   if r["id"] != oldest["id"]]
    set_setting(con, BRIEF_SETTING_KEY, json.dumps(new_ids))
    return {
        "action": "replaced_major" if done else "replaced",
        "added_id": candidate["id"],
        "removed_id": oldest["id"],
        "reason": "major_event" if done else None,
        "brief_ids": new_ids,
    }


def run_news_collection() -> dict:
    """Fetch, translate, score, persist and rotate the four-item brief."""
    ensure_news_table()
    started = utcnow_iso()
    from collectors import news as news_collector

    report = news_collector.collect()   # real RSS fetch + dedupe + classification
    items = report.get("items", [])
    stats = report.get("stats", {})
    inserted = updated = translated = 0
    fetched_at = utcnow_iso()
    errors = []

    # Translate the most important / newest candidates per run. MyMemory is
    # free but rate-limited; translating all items each cycle wastes quota.
    # Freshness comes first so the single daily promotion is not blocked by an
    # untranslated brand-new headline.
    ranked = sorted(
        items,
        key=lambda it: ((it.get("published") or ""), score_importance(it)),
        reverse=True,
    )
    translate_budget = 8

    with db() as con:
        for item in ranked:
            iid = _stable_id(item.get("title_original", ""))
            score = score_importance(item)
            existing = con.execute(
                "SELECT id, title_zh FROM news_items WHERE id=?", (iid,)
            ).fetchone()

            title_zh = existing["title_zh"] if existing else ""
            if not title_zh and translate_budget > 0:
                zh, engine = translate_tr_zh(item.get("title_original", ""))
                translate_budget -= 1
                if zh:
                    title_zh = zh
                    translated += 1
                else:
                    errors.append("%s:%s" % (iid, engine))

            payload = json.dumps(item, ensure_ascii=False)
            if existing:
                con.execute("""
                    UPDATE news_items SET
                      title_zh=?, category=?, category_label=?, source_name=?,
                      published=?, fetched_at=?, link=?, body_original=?,
                      importance=?, raw_payload=?
                    WHERE id=?
                """, (title_zh, item.get("category", ""),
                      item.get("category_label", ""), item.get("source_name", ""),
                      item.get("published"), fetched_at, item.get("link", ""),
                      item.get("body_original", ""), score, payload, iid))
                updated += 1
            else:
                con.execute("""
                    INSERT INTO news_items(
                      id, title_original, title_zh, summary_zh, category,
                      category_label, source_id, source_name, published,
                      fetched_at, link, body_original, importance, raw_payload)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (iid, item.get("title_original", ""), title_zh, "",
                      item.get("category", ""), item.get("category_label", ""),
                      item.get("source_id", ""), item.get("source_name", ""),
                      item.get("published"), fetched_at, item.get("link", ""),
                      item.get("body_original", ""), score, payload))
                inserted += 1

        today = datetime.now(SHANGHAI).date().isoformat()
        state = report.get("state", "unknown")
        rotation = _apply_daily_rotation(con, today, state)
        if errors and state == "ok":
            state = "partial"          # collection ok, some translations failed

        con.execute("""
            INSERT INTO news_runs(started_at, finished_at, state, fetched_total,
                matched_total, inserted, updated, translated, brief_date,
                brief_ids, brief_action, brief_added_id, brief_removed_id,
                brief_reason, error)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (started, utcnow_iso(), state, stats.get("fetched_total", 0),
              stats.get("matched_total", 0), inserted, updated, translated,
              today, json.dumps(rotation["brief_ids"]), rotation["action"],
              rotation["added_id"], rotation["removed_id"],
              rotation["reason"], "; ".join(errors[:8]) or None))
        try:
            from app.archive import log_event
            log_event(
                con, module="news", status=state, data_date=today,
                source="RSS", fields_collected=stats.get("matched_total", 0),
                fields_changed=inserted, message=rotation["reason"],
                error="; ".join(errors[:8]) or None,
                details={"inserted": inserted, "updated": updated,
                         "brief_ids": rotation["brief_ids"],
                         "brief_action": rotation["action"],
                         "fetched_total": stats.get("fetched_total", 0),
                         "translated": translated},
            )
        except Exception:                              # noqa: BLE001
            pass

    return {
        "state": state,
        "stats": stats,
        "inserted": inserted, "updated": updated, "translated": translated,
        "brief_date": today, "brief_ids": rotation["brief_ids"],
        "brief_action": rotation["action"],
        "brief_added_id": rotation["added_id"],
        "brief_removed_id": rotation["removed_id"],
        "brief_reason": rotation["reason"],
        "translation_errors": len(errors),
        "last_run": utcnow_iso(),
    }


def _title_key(zh: str | None, original: str | None) -> str:
    """Normalised title used to spot the same story published twice.

    Wire services re-publish the same item with a longer/shorter headline, so
    an exact match is not enough — compare a normalised prefix instead.
    """
    t = (zh or original or "").strip().lower()
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", t)


def _same_story(a: str, b: str, n: int = 14) -> bool:
    if not a or not b:
        return False
    k = min(len(a), len(b), n)
    return k >= 10 and a[:k] == b[:k]


def _is_dupe(key: str, source: str | None, date: str | None,
             seen: list) -> bool:
    """True when this item repeats a story already in the brief.

    Two rules: a long shared title prefix (re-published wire copy), or the
    same outlet on the same day opening with the same words — which is how a
    single speech gets filed twice under two slightly different headlines.
    """
    for k, s, d in seen:
        if _same_story(key, k):
            return True
        if source and date and s == source and d == date:
            n = min(len(key), len(k), 9)
            if n >= 9 and key[:n] == k[:n]:
                return True
    return False


def load_brief(limit: int = 4) -> dict:
    """Read the persisted four-item brief. Returns source dates + freshness.

    Read-only safe: no writes, no schema changes, no filtering of the active
    brief by age. An old headline stays visible with its true source date until
    a newer qualifying story replaces it; the reader is never shown a fabricated
    or freshly-dated copy of stale news.
    """
    ensure_news_table()
    with db() as con:
        today = datetime.now(SHANGHAI).date().isoformat()
        rows = []
        raw = get_setting(con, BRIEF_SETTING_KEY)
        if raw:
            try:
                ids = json.loads(raw)
            except (TypeError, ValueError):
                ids = None
            if isinstance(ids, list) and ids:
                marks = ",".join("?" for _ in ids)
                rows = con.execute("""
                    SELECT title_zh AS title, title_original, source_name AS source,
                           published AS date, link, category_label AS category,
                           importance, fetched_at, brief_date
                    FROM news_items
                    WHERE title_zh <> '' AND id IN (%s)
                    ORDER BY published DESC, importance DESC, id
                """ % marks, tuple(ids)).fetchall()
        if not rows:
            rows = con.execute("""
                SELECT title_zh AS title, title_original, source_name AS source,
                       published AS date, link, category_label AS category,
                       importance, fetched_at, brief_date
                FROM news_items
                WHERE title_zh <> '' AND brief_date IS NOT NULL
                ORDER BY brief_date DESC, published DESC, importance DESC, id
                LIMIT ?
            """, (max(limit * 2, 8),)).fetchall()
        last = con.execute(
            "SELECT finished_at, state, fetched_total, brief_action, brief_reason, error "
            "FROM news_runs ORDER BY id DESC LIMIT 1").fetchone()
    # Defensive de-duplication at read time: a brief stored before the
    # selection filter existed must not show the same story twice.
    items, seen = [], []
    for r in rows:
        d = dict(r)
        k = _title_key(d.get("title"), d.get("title_original"))
        if _is_dupe(k, d.get("source"), d.get("date"), seen):
            continue
        seen.append((k, d.get("source"), d.get("date")))
        items.append(d)
        if len(items) >= limit:
            break
    return {
        "available": bool(items),
        "items": items,
        "last_collected_at": last["finished_at"] if last else None,
        "last_state": last["state"] if last else None,
        "last_brief_action": last["brief_action"] if last else None,
        "last_brief_reason": last["brief_reason"] if last else None,
        "source_count": len({i["source"] for i in items}),
    }

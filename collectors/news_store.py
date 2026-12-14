"""Automated news pipeline: translate -> score -> persist -> select daily brief.

Design goals (V2):
  * Real data only. Every stored row keeps the ORIGINAL published date from the
    source and the exact moment WE fetched it — they are never conflated.
  * Automatic Turkish -> Chinese translation via MyMemory (free, no key). If
    translation fails, the item is stored with title_zh = "" and is simply not
    eligible for the brief; we never fabricate a Chinese headline.
  * Importance scoring is deterministic and transparent (see score_importance).
  * Idempotent: re-running never duplicates; new versions update in place.
  * Failure-safe: a failed collection never deletes or overwrites good rows.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import config as C
from app.db import db, utcnow_iso

ISTANBUL = ZoneInfo("Europe/Istanbul")
TRANSLATE_URL = "https://api.mymemory.translated.net/get"
MAX_TRANSLATE_CHARS = 180

# Category weights — the brief prioritises macro / monetary policy / real
# estate / capital markets / fund industry, exactly as requested.
CAT_WEIGHT = {
    "macro": 3, "monetary": 3, "real_estate": 2,
    "market": 2, "fund": 2, "general": 0,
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
            brief_date      TEXT,                   -- YYYY-MM-DD Istanbul; NULL = not selected
            raw_payload     TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_news_pub ON news_items(published DESC);
        CREATE INDEX IF NOT EXISTS idx_news_brief ON news_items(brief_date DESC, importance DESC);

        CREATE TABLE IF NOT EXISTS news_runs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at      TEXT NOT NULL,
            finished_at     TEXT,
            state           TEXT NOT NULL,          -- ok / partial / failed
            fetched_total   INTEGER NOT NULL DEFAULT 0,
            matched_total   INTEGER NOT NULL DEFAULT 0,
            inserted        INTEGER NOT NULL DEFAULT 0,
            updated         INTEGER NOT NULL DEFAULT 0,
            translated      INTEGER NOT NULL DEFAULT 0,
            brief_date      TEXT,
            brief_ids       TEXT,
            error           TEXT
        );
        """)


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


def run_news_collection() -> dict:
    """Fetch, translate, score and persist news. Returns a run report."""
    ensure_news_table()
    started = utcnow_iso()
    from collectors import news as news_collector

    report = news_collector.collect()   # real RSS fetch + dedupe + classification
    items = report.get("items", [])
    stats = report.get("stats", {})
    inserted = updated = translated = 0
    fetched_at = utcnow_iso()
    errors = []

    # Translate only the most important candidates per run. MyMemory is free
    # but rate-limited; translating all 35 items each cycle wastes quota and
    # slows the job. Lower-ranked items are stored with the original title and
    # get translated in a later pass if they keep ranking high.
    ranked = sorted(items, key=score_importance, reverse=True)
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

        # Select today's 4 most important translated items in Istanbul time.
        today = datetime.now(ISTANBUL).date().isoformat()
        con.execute("UPDATE news_items SET brief_date=NULL WHERE brief_date=?", (today,))
        candidates = con.execute("""
            SELECT id, published, importance, title_zh, title_original,
                   source_name
            FROM news_items
            WHERE title_zh <> ''
              AND (published IS NULL OR published >= date(?, '-7 day'))
            ORDER BY importance DESC,
                     CASE WHEN published IS NULL THEN 1 ELSE 0 END,
                     published DESC
            LIMIT 40
        """, (today,)).fetchall()
        # Pick four DISTINCT stories: the same item often arrives twice from
        # one source with a re-written headline, and a brief with two copies
        # of one story is worse than a brief with a slightly less important
        # fourth item.
        picked, seen = [], []
        for r in candidates:
            k = _title_key(r["title_zh"], r["title_original"])
            if _is_dupe(k, r["source_name"], r["published"], seen):
                continue
            seen.append((k, r["source_name"], r["published"]))
            picked.append(r)
            if len(picked) == 4:
                break
        brief_ids = [r["id"] for r in picked]
        for iid in brief_ids:
            con.execute("UPDATE news_items SET brief_date=? WHERE id=?", (today, iid))

        state = report.get("state", "unknown")
        if errors and state == "ok":
            state = "partial"          # collection ok, some translations failed
        con.execute("""
            INSERT INTO news_runs(started_at, finished_at, state, fetched_total,
                matched_total, inserted, updated, translated, brief_date,
                brief_ids, error)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
        """, (started, utcnow_iso(), state, stats.get("fetched_total", 0),
              stats.get("matched_total", 0), inserted, updated, translated,
              today, json.dumps(brief_ids), "; ".join(errors[:8]) or None))

    return {
        "state": state,
        "stats": stats,
        "inserted": inserted, "updated": updated, "translated": translated,
        "brief_date": today, "brief_ids": brief_ids,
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
    """Read the persisted daily brief. Returns source dates + freshness."""
    ensure_news_table()
    with db() as con:
        rows = con.execute("""
            SELECT title_zh AS title, title_original, source_name AS source,
                   published AS date, link, category_label AS category,
                   importance, fetched_at, brief_date
            FROM news_items
            WHERE title_zh <> ''
              AND (published IS NULL OR published >= date('now', '-7 day'))
            ORDER BY CASE WHEN brief_date IS NULL THEN 1 ELSE 0 END,
                     importance DESC, published DESC
            LIMIT ?
        """, (max(limit * 6, 24),)).fetchall()
        last = con.execute(
            "SELECT finished_at, state, fetched_total, error FROM news_runs "
            "ORDER BY id DESC LIMIT 1").fetchone()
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
        "source_count": len({i["source"] for i in items}),
    }

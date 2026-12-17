"""Independent news collection TEST module.

Scope
-----
Read-only. Fetches a small set of Turkish market-news feeds, keeps only items
about (1) macroeconomics, (2) real estate and (3) funds / capital markets,
de-duplicates them, and returns structured records.

This module is intentionally NOT imported by the scheduled fund-update
pipeline and never writes to the fund database. It is exercised by
``scripts/news_collect_test.py`` only, and its output is shown on the
standalone ``/news-test`` page.

No article text is invented here: every record keeps the original title,
source, date and link. Chinese summaries are produced separately and merged
in afterwards (see ``scripts/news_apply_summaries.py``).
"""
from __future__ import annotations

import hashlib
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime

from collectors.base import http_get

BEIJING = timezone(timedelta(hours=8))

# ------------------------------------------------------------------ sources
# priority: lower number wins when two outlets report the same event.
SOURCES = [
    {
        "id": "cbrt",
        "name": "CBRT 土耳其央行",
        "url": ("https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/"
                "Bottom+Menu/Diger/RSS/Basin+Duyurulari"),
        "kind": "atom",
        "priority": 1,
    },
    {
        "id": "aa",
        "name": "Anadolu Agency 阿纳多卢通讯社",
        "url": "https://www.aa.com.tr/tr/rss/default?cat=ekonomi",
        "kind": "rss",
        "priority": 2,
    },
    {
        "id": "bloomberght",
        "name": "Bloomberg HT",
        "url": "https://www.bloomberght.com/rss",
        "kind": "rss",
        "priority": 3,
    },
    {
        "id": "forbes",
        "name": "Forbes Türkiye",
        "url": "https://www.forbes.com.tr/rss",
        "kind": "rss",
        "priority": 4,
    },
    {
        "id": "trt",
        "name": "TRT Haber 经济",
        "url": "https://www.trthaber.com/ekonomi_articles.rss",
        "kind": "rss",
        "priority": 5,
    },
]

# ------------------------------------------------------- topic classification
# Patterns are matched against a Turkish->ASCII normalised copy of the text.
CATEGORY_ORDER = ["macro", "real_estate", "funds_capital", "regulation_business"]
CATEGORY_LABEL = {
    "macro": "宏观经济",
    "real_estate": "房地产市场",
    "funds_capital": "基金与资本市场",
    "regulation_business": "监管与商业事件",
}
CATEGORY_RULES = {
    "macro": [
        r"\benflasyon", r"\btufe\b", r"\bufe\b", r"\bfaiz", r"\bppk\b",
        r"\bmerkez bankasi\b", r"\bpara politikasi\b", r"\bmakroihtiyati",
        r"\blikidite", r"\brezerv", r"\bdoviz", r"\bkur\b", r"\bcari acik",
        r"\bodeme dengesi", r"\bdis ticaret", r"\bihracat", r"\bithalat",
        r"\bbuyume", r"\bgsyh\b", r"\bissizlik", r"\bistihdam", r"\bbutce\b",
        r"\bvergi", r"\bkredi", r"\bbankacilik", r"\breel sektor", r"\bekonomi",
        r"\bfiyat istikrar", r"\bsanayi uretimi", r"\bperakende satis",
        r"\bguven endeksi", r"\bfinansman", r"\bsendikasyon", r"\btarife",
        r"\bresesyon", r"\baltin\b", r"\bpetrol",
    ],
    "real_estate": [
        r"\bkonut", r"\bgayrimenkul", r"\bkira\b", r"\bemlak", r"\binsaat",
        r"\bipotek", r"\barsa\b", r"\bkentsel donusum", r"\byabanci yatirimci",
        r"\bmortgage\b", r"\bhousing\b", r"\breal estate\b", r"\btapu\b",
    ],
    "funds_capital": [
        r"\bsermaye piyasasi", r"\bgyf\b", r"\bgsyf\b", r"\bfon\b",
        r"\bfonu\b", r"\bfonlar", r"\bborsa", r"\bbist\b", r"\bhalka arz",
        r"\bmenkul kiymet", r"\bpay piyasasi", r"\bendeks", r"\btemettu",
        r"\bportfoy", r"\btahvil", r"\bbono\b", r"\brepo\b", r"\bkripto",
        r"\bvarlik", r"\bfinansman bonosu",
    ],
    # Fourth requested direction: important regulatory policy, business events
    # and market developments (SPK / BDDK / competition authority / official
    # gazette / M&A / tenders / corporate news).
    "regulation_business": [
        r"\bspk\b", r"\bbddk\b", r"\brekabet kurumu\b", r"\bresmi gazete\b",
        r"\byonetmelik", r"\bteblig", r"\bduzenleme", r"\bdenetim\b",
        r"\bceza\b", r"\bsorusturma", r"\bihale\b", r"\bsatin alma",
        r"\bbirlesme", r"\bdevralma", r"\biflas", r"\bkonkordato",
        r"\btesvik\b", r"\bsirket", r"\bbanka\b", r"\bbankalar\b",
        r"\bticaret\b", r"\byatirim\b",
    ],
}
# A capital-markets item must be anchored to the Turkish market; generic
# words like "kripto" or "endeks" alone are not enough.
FUNDS_TURKEY_ANCHOR = [
    r"\bspk\b", r"\bbist\b", r"\bborsa istanbul", r"\bgyf\b", r"\bgsyf\b",
    r"\bsermaye piyasasi", r"\bhalka arz", r"\bmenkul kiymet",
    r"\bpay piyasasi", r"\bfon\b", r"\bfonu\b", r"\bfonlar", r"\bportfoy",
]
# Out-of-scope subjects: dropped even if a keyword sneaks in.
EXCLUDE_RULES = [
    r"\bmagazin", r"\bdizi\b", r"\bsinema", r"\bkonser", r"\bfutbol",
    r"\bmac\b", r"\bbasketbol", r"\bvoleybol", r"\bspor\b", r"\boyuncu",
    r"\bunlu\b", r"\bpiyango", r"\bhava durumu", r"\bdeprem", r"\bcinayet",
    r"\bkaza\b", r"\byangin", r"\bformula", r"\bpilot", r"\bgta\b",
    r"\boyun\b", r"\boyunlar", r"\bhouser", r"\byarisma", r"\bmakale\b",
    r"\buniversite ogrenci", r"\btenis", r"\btenisci",
]

# Only articles newer than this many days enter the candidate pool. Kept
# deliberately tight: the daily 4-item brief must be genuinely recent market
# news, never padded with stale stories. (The read-time brief window is 7 days.)
MAX_AGE_DAYS = 10

_TR_MAP = str.maketrans({
    "ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g",
    "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c",
})
_TR_MONTHS = {
    "oca": 1, "sub": 2, "mar": 3, "nis": 4, "may": 5, "haz": 6,
    "tem": 7, "agu": 8, "eyl": 9, "eki": 10, "kas": 11, "ara": 12,
}


def norm(text: str) -> str:
    """Turkish-aware lower-case + ASCII fold, for keyword matching only."""
    s = (text or "").translate(_TR_MAP).lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s).strip()


def _tag(el) -> str:
    return el.tag.split("}")[-1]


def parse_date(value: str) -> str:
    """Return YYYY-MM-DD for RFC-822, Turkish long form or ISO input."""
    v = (value or "").strip()
    if not v:
        return ""
    try:
        dt = parsedate_to_datetime(v)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(BEIJING).strftime("%Y-%m-%d")
    except (TypeError, ValueError, IndexError):
        pass
    m = re.match(r"(\d{1,2})\s+([^\s]+)\s+(\d{4})", v)
    if m:
        month = _TR_MONTHS.get(norm(m.group(2))[:3])
        if month:
            return f"{int(m.group(3)):04d}-{month:02d}-{int(m.group(1)):02d}"
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", v)
    if m:
        return m.group(0)
    return ""


def _clean_body(raw: str) -> str:
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw or "")
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    from html import unescape
    s = unescape(s)
    return re.sub(r"\s+", " ", s).strip()[:700]


def parse_feed(xml_text: str) -> list[dict]:
    """Parse RSS 2.0 or Atom into plain records."""
    root = ET.fromstring(xml_text)
    nodes = [el for el in root.iter() if _tag(el) in ("item", "entry")]
    out = []
    for node in nodes:
        title = link = body = date = ""
        for ch in list(node):
            key = _tag(ch)
            if key == "title" and not title:
                title = (ch.text or "").strip()
            elif key == "link" and not link:
                link = (ch.attrib.get("href") or ch.text or "").strip()
            elif key in ("description", "summary", "content") and not body:
                body = ch.text or ""
            elif key in ("pubDate", "published", "updated") and not date:
                date = (ch.text or "").strip()
        out.append({
            "title_original": re.sub(r"\s+", " ", title).strip(),
            "link": link,
            "body_original": _clean_body(body),
            "published": parse_date(date),
        })
    return out


def classify(title: str):
    """Return (category, matched_terms) or (None, []).

    Relevance is judged on the TITLE only: RSS descriptions often mention
    "ekonomi" in passing, which previously pulled in sports and gaming items.
    """
    t = norm(title)
    if any(re.search(rx, t) for rx in EXCLUDE_RULES):
        return None, []
    # "kira sertifikası" is a sukuk instrument, not the rental market.
    t_re = t.replace("kira sertifikasi", " ")
    scored = []
    for cat in CATEGORY_ORDER:
        haystack = t_re if cat == "real_estate" else t
        matched = [rx for rx in CATEGORY_RULES[cat] if re.search(rx, haystack)]
        if matched:
            scored.append((len(matched), CATEGORY_ORDER.index(cat), cat, matched))
    if not scored:
        return None, []
    scored.sort(key=lambda x: (-x[0], x[1]))
    _, _, cat, matched = scored[0]
    if cat == "funds_capital" and not any(
            re.search(rx, t) for rx in FUNDS_TURKEY_ANCHOR):
        return None, []
    terms = [rx.replace("\\b", "") for rx in matched]
    return cat, terms


def _dedupe_key(title: str) -> str:
    t = norm(title)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _item_id(title: str) -> str:
    return hashlib.sha1(_dedupe_key(title).encode("utf-8")).hexdigest()[:12]


_STOP = {
    "daha", "veya", "icin", "olarak", "olan", "gibi", "kadar", "sonra",
    "once", "bugun", "yilin", "ayinda", "yuzde", "dolar", "milyon",
    "milyar", "bin", "yeni", "gore", "dair", "iliskin", "basin", "duyuru",
}


def _signature(title: str) -> set[str]:
    """Significant tokens, used to catch the same event across outlets."""
    return {w for w in _dedupe_key(title).split()
            if len(w) >= 3 and w not in _STOP}


def _decimals(title: str) -> set[str]:
    """Decimal figures such as 1,84 or 31,91 — a strong same-report signal."""
    return set(re.findall(r"\d+[.,]\d+", title))


_QUOTE_TOPICS = {
    "gold": [r"\baltin"],
    "oil": [r"\bpetrol", r"\bbrent\b"],
    "fx": [r"\bdolar\b", r"\beuro\b", r"\bkur\b"],
}
_PRICE_WORDS = [r"\bfiyat", r"\bgram\b", r"\bceyrek\b", r"\bons\b",
                r"\bne kadar\b", r"\bkac\b", r"\bdolar"]


def _quote_topic(title: str) -> str | None:
    t = norm(title)
    for topic, rules in _QUOTE_TOPICS.items():
        if any(re.search(rx, t) for rx in rules):
            return topic
    return None


def _has_price_word(title: str) -> bool:
    t = norm(title)
    return any(re.search(rx, t) for rx in _PRICE_WORDS)


# Turkish statistical releases that are re-reported with different wording.
_INDICATORS = [
    r"insaat maliyet", r"konut satis", r"konut fiyat", r"konut kira",
    r"cari acik", r"dis ticaret acigi", r"issizlik orani",
    r"sanayi uretimi", r"perakende satis", r"guven endeksi",
]


def _same_indicator(a_title: str, b_title: str) -> bool:
    ta, tb = norm(a_title), norm(b_title)
    return any(re.search(rx, ta) and re.search(rx, tb) for rx in _INDICATORS)


def _same_event(a: dict, b: dict) -> bool:
    if a["category"] != b["category"]:
        return False
    # Dates may differ by a day between outlets covering the same story.
    if a["published"] and b["published"]:
        if abs(_date_ordinal(a["published"]) - _date_ordinal(b["published"])) > 1:
            return False
    sa = _signature(a["title_original"])
    sb = _signature(b["title_original"])
    shared = sa & sb
    if len(shared) >= 3:
        return True
    # A short title that shares most of its words with a longer one usually
    # describes the same statistical release (e.g. "inşaat maliyet").
    if len(shared) >= 2 and min(len(sa), len(sb)) > 0 \
            and len(shared) / min(len(sa), len(sb)) >= 0.5:
        return True
    # Two shared decimal figures almost always mean the same statistical release.
    if len(_decimals(a["title_original"]) & _decimals(b["title_original"])) >= 2:
        return True
    if _same_indicator(a["title_original"], b["title_original"]):
        return True
    # Same-day price snapshots for the same instrument are one story.
    topic = _quote_topic(a["title_original"])
    if (topic and topic == _quote_topic(b["title_original"])
            and a["published"] == b["published"]
            and _has_price_word(a["title_original"])
            and _has_price_word(b["title_original"])):
        return True
    return False


def dedupe(candidates: list[dict]) -> list[dict]:
    """Greedy de-duplication keeping the highest-priority / newest report."""
    ordered = sorted(
        candidates,
        key=lambda it: (it["_priority"], -_date_ordinal(it["published"])),
    )
    kept: list[dict] = []
    for item in ordered:
        key = _dedupe_key(item["title_original"])
        if not key:
            continue
        duplicate = False
        for prev in kept:
            if prev["_key"] == key:
                duplicate = True
                break
            if SequenceMatcher(None, prev["_key"], key).ratio() >= 0.82:
                duplicate = True
                break
            if _same_event(prev, item):
                duplicate = True
                break
        if duplicate:
            continue
        item["_key"] = key
        kept.append(item)
    return kept


def _date_ordinal(date_str: str) -> int:
    """Sort helper: higher ordinal = newer article."""
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").toordinal()
    except (TypeError, ValueError):
        return 0


def collect() -> dict:
    """Fetch every source once and return a serialisable test report."""
    started = datetime.now(BEIJING)
    cutoff = (started - timedelta(days=MAX_AGE_DAYS)).strftime("%Y-%m-%d")
    source_reports = []
    candidates: list[dict] = []

    for src in SOURCES:
        t0 = time.time()
        report = {
            "id": src["id"], "name": src["name"], "url": src["url"],
            "kind": src["kind"], "status": "ok",
            "fetched": 0, "matched": 0, "error": None, "elapsed_ms": 0,
        }
        try:
            raw = http_get(src["url"], retries=3, timeout=30)
            records = parse_feed(raw)
            report["fetched"] = len(records)
            for rec in records:
                if not rec["title_original"] or not rec["link"]:
                    continue
                # Ignore stale items that linger in some feeds.
                if rec["published"] and rec["published"] < cutoff:
                    continue
                cat, terms = classify(rec["title_original"])
                if not cat:
                    continue
                report["matched"] += 1
                candidates.append({
                    "id": _item_id(rec["title_original"]),
                    "title_original": rec["title_original"],
                    "title_zh": "",
                    "summary_zh": "",
                    "category": cat,
                    "category_label": CATEGORY_LABEL[cat],
                    "source_id": src["id"],
                    "source_name": src["name"],
                    "published": rec["published"],
                    "link": rec["link"],
                    "body_original": rec["body_original"],
                    "matched_terms": terms,
                    "_priority": src["priority"],
                })
        except Exception as exc:                       # noqa: BLE001
            report["status"] = "failed"
            report["error"] = f"{type(exc).__name__}: {exc}"
        report["elapsed_ms"] = int((time.time() - t0) * 1000)
        source_reports.append(report)

    unique = dedupe(candidates)
    unique.sort(key=lambda it: (it["published"] or "", it["source_name"]), reverse=True)
    for it in unique:
        it.pop("_priority", None)
        it.pop("_key", None)

    ok_sources = [r for r in source_reports if r["status"] == "ok"]
    failed_sources = [r for r in source_reports if r["status"] != "ok"]

    if not ok_sources:
        state = "all_failed"
    elif not unique:
        state = "no_content"
    else:
        state = "ok"

    return {
        "generated_at": started.isoformat(timespec="seconds"),
        "state": state,
        "stats": {
            "sources_total": len(source_reports),
            "sources_ok": len(ok_sources),
            "sources_failed": len(failed_sources),
            "fetched_total": sum(r["fetched"] for r in source_reports),
            "matched_total": len(candidates),
            "unique_total": len(unique),
        },
        "sources": source_reports,
        "items": unique,
    }

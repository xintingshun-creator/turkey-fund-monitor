"""CBRT (Türkiye Cumhuriyet Merkez Bankası) official USD/TRY collector.

Source of truth: https://www.tcmb.gov.tr/kurlar/today.xml (latest bulletin) and
https://www.tcmb.gov.tr/kurlar/YYYYMM/DDMMYYYY.xml (one XML per business day).

Caliber rule (non-negotiable): the dashboard uses **Döviz Satış / ForexSelling**
(the official FX SELLING rate) as the authoritative USD/TRY value. The exact
XML tag is ``ForexSelling`` — NOT the buying value and never a concatenated
``ForexSellingForexBuying``. ForexBuying is stored only as a secondary audit
field and is never shown as the headline rate. Banknote (efektif) rates,
commercial-bank quotes and third-party mid-rates are never mixed in.

The XML endpoints are FETCH-ONLY. The human-readable page users click is a
separate constant (``config.CBRT_FX_OFFICIAL_PAGE``).

Date rule: `rate_date` is the bulletin date printed inside the XML (Istanbul
date). If CBRT has not published today's bulletin yet, the newest published
business day is stored and shown — the Beijing calendar date is never used as
the FX publication date.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import config as C
from app.db import db, utcnow_iso
from collectors.base import CollectError, http_get, log_line

CBRT_TODAY = C.CBRT_FX_TODAY_XML
CBRT_DAY = C.CBRT_FX_DAY_XML
ISTANBUL = ZoneInfo("Europe/Istanbul")
SOURCE = "CBRT"
CACHE_DIR = C.PROBE_DIR / "fx"


def _cache_path(d: date):
    return CACHE_DIR / f"{d.strftime('%Y%m%d')}.xml"


def _fetch_day(d: date, use_cache: bool = True) -> str | None:
    """Return the raw XML for one business day, or None when CBRT has no
    bulletin for that date (weekend / public holiday)."""
    path = _cache_path(d)
    if use_cache and path.exists() and path.stat().st_size > 200:
        return path.read_text(encoding="utf-8")
    url = CBRT_DAY.format(yyyymm=d.strftime("%Y%m"), ddmmyyyy=d.strftime("%d%m%Y"))
    try:
        # retries=1: a missing day is a weekend/holiday, not a transient error,
        # so it must fail fast instead of backing off three times.
        raw = http_get(url, timeout=12, retries=1)
    except CollectError:
        return None                       # 404 = no bulletin that day
    if "Tarih_Date" not in raw:
        return None
    _write_cache(path, raw)
    return raw


def _write_cache(path, raw: str) -> None:
    """Best-effort local cache. The cache is a local speed-up only — on a
    read-only / ephemeral runner (GitHub Actions, Vercel) the directory may be
    missing or unwritable, and that must never break a real collection."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(raw, encoding="utf-8")
    except OSError as exc:
        log_line(f"fx: cache write skipped ({type(exc).__name__}: {exc})")


def _parse(raw: str) -> dict | None:
    try:
        root = ET.fromstring(raw.encode("utf-8"))
    except ET.ParseError:
        return None
    if root.tag != "Tarih_Date":
        return None
    mdy = (root.get("Date") or "").strip()          # MM/DD/YYYY
    try:
        month, day, year = (int(x) for x in mdy.split("/"))
        rate_date = date(year, month, day)
    except (ValueError, TypeError):
        return None
    for cur in root.findall("Currency"):
        if (cur.get("Kod") or cur.get("CurrencyCode")) != "USD":
            continue
        # ForexSelling is the authoritative caliber. If it is missing/invalid
        # we do NOT fall back to ForexBuying — that would silently change the
        # metric. A bulletin without a selling price is treated as unusable.
        buy = (cur.findtext("ForexBuying") or "").strip()
        sell = (cur.findtext("ForexSelling") or "").strip()
        unit = (cur.findtext("Unit") or "1").strip()
        if not sell:
            return None
        try:
            sell_value = float(sell.replace(",", "."))
        except ValueError:
            return None
        # Sanity guard: a positive, plausible USD/TRY quote. A zero/absurd
        # value must never overwrite a valid stored rate.
        if not (0 < sell_value < 10000):
            return None
        buy_value = None
        if buy:
            try:
                bv = float(buy.replace(",", "."))
                buy_value = bv if 0 < bv < 10000 else None
            except ValueError:
                buy_value = None
        return {
            "rate_date": rate_date.isoformat(),
            "usd_sell": sell_value,
            "usd_buy": buy_value,
            "unit": int(unit or 1),
            "bulletin_no": (root.get("Bulten_No") or "").strip() or None,
        }
    return None


def _store(rows: list[dict]) -> int:
    if not rows:
        return 0
    now = utcnow_iso()
    inserted = 0
    with db() as con:
        for r in rows:
            cur = con.execute(
                "INSERT INTO fx_rates(rate_date,usd_sell,usd_buy,unit,bulletin_no,"
                "source,source_url,retrieved_at) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(rate_date) DO UPDATE SET "
                "usd_sell=excluded.usd_sell, usd_buy=excluded.usd_buy, "
                "unit=excluded.unit, bulletin_no=excluded.bulletin_no, "
                "retrieved_at=excluded.retrieved_at "
                "WHERE fx_rates.usd_sell IS NOT excluded.usd_sell "
                "OR fx_rates.usd_buy IS NOT excluded.usd_buy",
                (r["rate_date"], r["usd_sell"], r["usd_buy"], r["unit"],
                 r["bulletin_no"], SOURCE,
                 CBRT_DAY.format(yyyymm=r["rate_date"][:7].replace("-", ""),
                                 ddmmyyyy=r["rate_date"][8:10] + r["rate_date"][5:7]
                                 + r["rate_date"][:4]),
                 now),
            )
            inserted += cur.rowcount
    return inserted


def _business_days(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def update(days_back: int = 120, max_requests: int = 130) -> dict:
    """Fetch every missing business-day bulletin, newest last.

    Incremental by design: after the first backfill only the days that are not
    yet in `fx_rates` are requested, so a 30-minute schedule costs 1-2 HTTP
    calls per run instead of 400.
    """
    today_ist = datetime.now(ISTANBUL).date()
    with db() as con:
        last = con.execute("SELECT MAX(rate_date) m FROM fx_rates").fetchone()["m"]
    if last:
        start = date.fromisoformat(last) + timedelta(days=1)
    else:
        start = today_ist - timedelta(days=days_back)
    if start > today_ist:
        start = today_ist

    days = list(_business_days(start, today_ist))[:max_requests]
    rows, missing = [], []

    def _one(d):
        raw = _fetch_day(d)
        if raw is None:
            return d, None
        return d, _parse(raw)

    # Six parallel readers: one year of daily bulletins in ~30s instead of
    # ~15 minutes of sequential 404 back-offs. Still gentle on the server.
    with ThreadPoolExecutor(max_workers=6) as pool:
        for d, parsed in pool.map(_one, days):
            if parsed:
                rows.append(parsed)
            else:
                missing.append(d.isoformat())
    requested = len(days)

    # Always refresh today's bulletin: CBRT publishes in the afternoon, so the
    # newest business day may already be cached with an older value.
    today_raw = None
    try:
        today_raw = http_get(CBRT_TODAY, timeout=15, retries=2)
    except CollectError as exc:
        log_line(f"fx: today.xml unavailable ({exc})")
    if today_raw:
        parsed = _parse(today_raw)
        if parsed and parsed["rate_date"] not in {r["rate_date"] for r in rows}:
            rows.append(parsed)
            _write_cache(_cache_path(date.fromisoformat(parsed["rate_date"])),
                         today_raw)

    inserted = _store(rows)

    with db() as con:
        latest = con.execute(
            "SELECT * FROM fx_rates ORDER BY rate_date DESC LIMIT 2").fetchall()
    latest = [dict(r) for r in latest]
    change = None
    if len(latest) == 2 and latest[1]["usd_sell"]:
        change = (latest[0]["usd_sell"] / latest[1]["usd_sell"] - 1) * 100
    result = {
        "ok": bool(latest),
        "today_fetch_ok": today_raw is not None,
        "requested": requested,
        "inserted": inserted,
        "latest_date": latest[0]["rate_date"] if latest else None,
        # Authoritative caliber is ForexSelling (Döviz Satış / USD sell rate).
        "latest_rate": latest[0]["usd_sell"] if latest else None,
        "prev_date": latest[1]["rate_date"] if len(latest) == 2 else None,
        "prev_rate": latest[1]["usd_sell"] if len(latest) == 2 else None,
        "change_pct": change,
        "no_bulletin_days": len(missing),
        "source": SOURCE,
        "fetch_url": CBRT_TODAY,
        "official_page": C.CBRT_FX_OFFICIAL_PAGE,
        "caliber": "CBRT ForexSelling (Döviz Satış / USD 卖出价)",
        "message": (f"CBRT USD/TRY 卖出价 {latest[0]['usd_sell']:.4f} "
                    f"（{latest[0]['rate_date']} 公报，ForexSelling），本次新增 {inserted} 个交易日"
                    if latest else "CBRT 汇率暂不可用"),
    }
    log_line("fx: " + result["message"])
    try:
        from app.archive import log_event
        if not result["ok"]:
            ev_status = "failed"
        elif result["today_fetch_ok"]:
            ev_status = "ok"
        else:
            ev_status = "not_published"
        # Only persist an event when the bulletin actually added a new day or
        # when today's bulletin could not be read. A no-change 5-minute check
        # is already visible in the workflow log and must not churn the DB.
        if inserted > 0 or ev_status != "ok":
            with db() as con:
                log_event(
                    con, module="fx", status=ev_status,
                    data_date=result["latest_date"], source=SOURCE,
                    source_url=C.CBRT_FX_OFFICIAL_PAGE,
                    fields_collected=1 if latest else 0,
                    fields_changed=1 if inserted else 0,
                    message=result["message"],
                    error=None if result["ok"] else "CBRT 汇率暂不可用",
                    details={"inserted": inserted, "fetch_url": CBRT_TODAY,
                             "latest_rate": result["latest_rate"],
                             "caliber": "ForexSelling",
                             "no_bulletin_days": result["no_bulletin_days"]},
                )
    except Exception:                                  # noqa: BLE001
        pass
    return result


def backfill(days_back: int = 420) -> dict:
    """One-off gap filler: fetch every business day in the window that is not
    yet stored (holidays are simply absent and stay absent)."""
    today_ist = datetime.now(ISTANBUL).date()
    start = today_ist - timedelta(days=days_back)
    with db() as con:
        have = {r["rate_date"] for r in
                con.execute("SELECT rate_date FROM fx_rates WHERE rate_date>=?",
                            (start.isoformat(),))}
    days = [d for d in _business_days(start, today_ist) if d.isoformat() not in have]

    def _one(d):
        raw = _fetch_day(d)
        return (d, _parse(raw) if raw else None)

    rows = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for _d, parsed in pool.map(_one, days):
            if parsed:
                rows.append(parsed)
    inserted = _store(rows)
    return {"requested": len(days), "inserted": inserted,
            "latest": max((r["rate_date"] for r in rows), default=None)}


if __name__ == "__main__":
    print(update())

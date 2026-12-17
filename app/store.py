"""Read/write business layer. Values are returned as raw numbers (or None);
all presentation formatting happens in the front end."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import config as C
from app.db import (db, get_setting, local_display_date, today_cn,
                    utcnow_iso, write_field_meta)

NUMERIC = C.NUMERIC_FIELDS
TEXT = C.TEXT_FIELDS


def to_float(value):
    """Accept Python numbers, plain decimals and Turkish formatted strings."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace("\u00a0", " ")
    if s in ("", "—", "-", "N/A", "None", "null"):
        return None
    s = s.replace("%", "").replace("₺", "").replace("TL", "").strip()
    neg = s.startswith("-")
    if s[:1] in "+-":
        s = s[1:].strip()
    # Turkish: 1.550.025.973,69  ->  1550025973.69
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        # "1.211.98973" is a thousands separator only if multiple dots exist
        if s.count(".") > 1:
            s = s.replace(".", "")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def _fund(con, code):
    row = con.execute("SELECT * FROM funds WHERE code=?", (code.upper(),)).fetchone()
    return dict(row) if row else None


def list_funds(con, active_only=True):
    sql = "SELECT * FROM funds"
    if active_only:
        sql += " WHERE is_active=1"
    sql += " ORDER BY display_order, id"
    return [dict(r) for r in con.execute(sql)]


def _latest(con, fund_id):
    return con.execute(
        "SELECT * FROM snapshots WHERE fund_id=? ORDER BY data_date DESC, id DESC LIMIT 1",
        (fund_id,),
    ).fetchone()


def _prev(con, fund_id, data_date):
    return con.execute(
        "SELECT * FROM snapshots WHERE fund_id=? AND data_date<? "
        "ORDER BY data_date DESC, id DESC LIMIT 1", (fund_id, data_date),
    ).fetchone()


def _allocations(con, snapshot_id):
    return [dict(r) for r in con.execute(
        "SELECT asset_class,percentage,color FROM allocations "
        "WHERE snapshot_id=? ORDER BY sort_order,id", (snapshot_id,)
    )]


def _overrides(con, fund_id):
    return {r["field_key"]: r["value"] for r in con.execute(
        "SELECT field_key,value FROM overrides WHERE fund_id=?", (fund_id,)
    )}


def _locks(con, fund_id):
    return {r["field_key"] for r in con.execute(
        "SELECT field_key FROM field_locks WHERE fund_id=?", (fund_id,)
    )}


def _display(f):
    """Short display alias, kept separate from the official registered name."""
    return f.get("display_name") or f.get("name") or f["code"]


def _confirmed(value, meta, key):
    """V3.3: only values confirmed by the CURRENT official page are shown.

    Older values retained in SQLite for audit (`carried_forward`, `unverified`,
    `not_disclosed`, `unavailable`) are rendered as an em dash instead of being
    presented as current official data. The database itself is NOT changed.
    """
    if value is None or key == "data_date":
        return value
    m = (meta or {}).get(key)
    if m and m.get("status") != "ok":
        return None
    return value


def _field_meta(con, fund_id):
    return {r["field_key"]: dict(r) for r in con.execute(
        "SELECT * FROM field_meta WHERE fund_id=?", (fund_id,)
    )}


def effective(con, fund):
    """Latest snapshot plus manual overrides. Overrides never mutate history."""
    snap = _latest(con, fund["id"])
    if not snap:
        return None, [], [], []
    d = dict(snap)
    ovs = _overrides(con, fund["id"])
    for key in NUMERIC:
        if key in ovs:
            d[key] = to_float(ovs[key])
    for key in TEXT:
        if key in ovs:
            d[key] = ovs[key]
    alloc = _allocations(con, snap["id"])
    if "allocation" in ovs:
        try:
            parsed = json.loads(ovs["allocation"])
            alloc = [
                {"asset_class": a["asset_class"],
                 "percentage": float(a["percentage"]),
                 "color": a.get("color") or C.ASSET_COLORS.get(a["asset_class"], C.FALLBACK_COLORS[0])}
                for a in parsed
            ]
        except (ValueError, KeyError, TypeError):
            pass
    flags = []
    try:
        flags = json.loads(d.get("qc_flags") or "[]")
    except ValueError:
        pass
    return d, alloc, sorted(_locks(con, fund["id"])), flags


def collection_state(con):
    """V3.2: per-fund collection truth, straight from the database.

    `last_success_at` = last successful official-site read; `last_write_at` =
    last time this fund's business data really changed. They are intentionally
    allowed to differ.
    """
    rows = con.execute(
        "SELECT f.code,f.display_name,s.* FROM fund_collection_status s "
        "JOIN funds f ON f.id=s.fund_id ORDER BY f.display_order,f.id"
    ).fetchall()
    return [dict(r) for r in rows]


def module_status(con):
    """Per-module (funds / fx / news) last success, data date and failure state.

    Every module reports independently so one source's outage can never be
    masked by another's success. Values come only from persisted DB columns —
    never from now() — so a failed collection keeps its last-good timestamp and
    real data date, and an explicit error is surfaced instead of a fake 0.
    """
    out = {}

    # --- funds -----------------------------------------------------------
    last_run = con.execute(
        "SELECT status, finished_at, funds_ok, funds_failed, message "
        "FROM update_runs ORDER BY rowid DESC LIMIT 1").fetchone()
    fund_date = con.execute(
        "SELECT MAX(data_date) FROM snapshots WHERE data_date IS NOT NULL"
    ).fetchone()[0]
    last_success = get_setting(con, "last_success_at")
    out["funds"] = {
        "last_success_at": last_success,
        "last_run_at": last_run["finished_at"] if last_run else None,
        "data_date": fund_date,
        "state": (last_run["status"] if last_run else "none"),
        "ok": bool(last_run and last_run["funds_ok"] and
                   last_run["status"] != "failed"),
        "error": None if (not last_run or last_run["status"] != "failed")
                  else (last_run["message"] or None),
        "source": "TEFAS",
    }

    # --- FX (CBRT ForexBuying) -------------------------------------------
    fx = con.execute(
        "SELECT rate_date, retrieved_at, source, source_url, usd_buy, usd_sell "
        "FROM fx_rates ORDER BY rate_date DESC LIMIT 1").fetchone()
    out["fx"] = {
        "last_success_at": fx["retrieved_at"] if fx else None,
        "data_date": fx["rate_date"] if fx else None,
        "state": "ok" if (fx and fx["usd_buy"] is not None) else "unavailable",
        "ok": bool(fx and fx["usd_buy"] is not None),
        "error": None if (fx and fx["usd_buy"] is not None)
                  else "CBRT 官方汇率尚未采集或买入价缺失",
        "caliber": C.CBRT_FX_CALIBER,
        "source": fx["source"] if fx else "CBRT",
        # User-clickable official query page (never the raw XML endpoint).
        "source_url": C.CBRT_FX_OFFICIAL_PAGE,
        "fetch_url": fx["source_url"] if fx else None,
        "rate": fx["usd_buy"] if fx else None,
    }

    # --- news ------------------------------------------------------------
    nr = con.execute(
        "SELECT finished_at, state, inserted, matched_total, brief_date, error "
        "FROM news_runs ORDER BY id DESC LIMIT 1").fetchone()
    ncount = con.execute(
        "SELECT COUNT(*) FROM news_items WHERE brief_date IS NOT NULL"
    ).fetchone()[0]
    news_states_ok = ("ok", "partial", "no_content")
    out["news"] = {
        "last_success_at": nr["finished_at"] if nr and nr["state"] in news_states_ok else None,
        "last_run_at": nr["finished_at"] if nr else None,
        "data_date": nr["brief_date"] if nr else None,
        "state": nr["state"] if nr else "none",
        "ok": bool(nr and nr["state"] in news_states_ok),
        "error": (nr["error"] if nr and nr["state"] == "failed" else None),
        "brief_count": ncount,
        "source": "RSS (CBRT/AA/Bloomberg HT/Forbes/TRT)",
    }
    return out


def system_status(con):
    # rowid reflects insertion order, which is the true run sequence even if a
    # seed row carries a different UTC offset or the clock is adjusted.
    last = con.execute(
        "SELECT * FROM update_runs ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    # V3.2: this clock is written ONLY by run_update() when a real collection,
    # validation and database insert completed. It is never derived from now().
    last_success = get_setting(con, "last_success_at")
    last_run = get_setting(con, "last_run_at")
    coll = collection_state(con)
    read_times = [r["last_success_at"] for r in coll if r["last_success_at"]]
    labels = {
        "none": "尚未更新", "seed": "初始化数据 · 自动更新待运行",
        "success": "新数据已写入", "partial": "部分写入 · 保留上次数据",
        "unchanged": "采集成功 · 官方数据未变化",
        "no_data": "官方尚未发布新数据 · 保留上次数据",
        "failed": "采集失败 · 保留上次数据", "running": "正在更新",
    }
    status = last["status"] if last else "none"
    return {
        "last_update": local_display_date(last_success) if last_success else "—",
        "last_update_iso": last_success,
        "last_write_at": last_success,
        "last_run_at": last_run or (last["finished_at"] if last else None),
        # Max of the per-fund successful official reads (NOT the write clock).
        "last_collection_at": max(read_times) if read_times else None,
        "today": today_cn(),
        "timezone": C.TIMEZONE,
        "status": status,
        "status_label": labels.get(status, status),
        "funds_ok": last["funds_ok"] if last else 0,
        "funds_failed": last["funds_failed"] if last else 0,
        "message": last["message"] if last else "",
        "collection": coll,
        "clock_is_real_write": bool(last_success),
    }


def overview():
    with db() as con:
        status = system_status(con)
        # The newest valuation date actually present in the database is the
        # only honest proxy for "the market's latest published business day".
        # Deriving it from today's date would mark every fund stale on weekends
        # and holidays; deriving it from the data itself does not. All nine
        # monitored funds publish on the same TEFAS business days, so a fund
        # lagging this date has genuinely NOT received the latest official
        # figures and must be surfaced rather than shown as if fresh.
        latest_date = con.execute(
            "SELECT MAX(data_date) FROM snapshots WHERE data_date IS NOT NULL"
        ).fetchone()[0]
        coll = {r["code"]: r for r in collection_state(con)}
        items = []
        for f in list_funds(con):
            d, _, _, _ = effective(con, f)
            cs = coll.get(f["code"], {})
            if not d:
                items.append({
                    "code": f["code"], "name": _display(f), "empty": True,
                    "data_date": None, "source": None, "stale": True,
                    "collection_status": cs.get("last_attempt_status"),
                    "collection_error": cs.get("last_error"),
                })
                continue
            meta = _field_meta(con, f["id"])
            # Honest freshness: lagging the newest REAL valuation date in the
            # database means this fund's figures are older than what is already
            # available — an anomaly that must be reported, never hidden.
            stale = bool(
                d["origin"] == "seed"
                or (latest_date and d["data_date"] and d["data_date"] < latest_date)
            )
            items.append({
                "code": f["code"], "name": _display(f),
                "data_date": d["data_date"], "source": d["source"],
                "last_price": _confirmed(d["last_price"], meta, "last_price"),
                "total_value": _confirmed(d["total_value"], meta, "total_value"),
                "daily_return": _confirmed(d["daily_return"], meta, "daily_return"),
                "monthly_return": _confirmed(d["monthly_return"], meta, "monthly_return"),
                "ytd_return": _confirmed(d["ytd_return"], meta, "ytd_return"),
                "yearly_return": _confirmed(d["yearly_return"], meta, "yearly_return"),
                "investors": _confirmed(d["investors"], meta, "investors"),
                "shares": _confirmed(d["shares"], meta, "shares"),
                "stale": stale,
                "collection_status": cs.get("last_attempt_status"),
                "collection_error": cs.get("last_error"),
            })
        return {"status": status, "funds": items, "timezone": C.TIMEZONE,
                "brand": C.BRAND, "brand_cn": C.BRAND_CN, "today": today_cn(),
                "data_as_of": latest_date}


def detail(code):
    with db() as con:
        f = _fund(con, code)
        if not f:
            return None
        # V3.9: official links are a CONFIG concern, not collected data. Read
        # them from C.MANAGER_URLS so the six-category links are always the
        # current canonical values (the funds table may hold older copies and
        # has no columns for kap_kind / fund_url_is_home).
        link_cfg = C.MANAGER_URLS.get(f["code"], {})
        f["manager_url"] = link_cfg.get("manager_url") or f.get("manager_url")
        f["fund_url"] = link_cfg.get("fund_url") or f.get("fund_url")
        f["fund_url_is_home"] = bool(link_cfg.get("fund_url_is_home"))
        f["tefas_url"] = link_cfg.get("tefas_url") or f.get("tefas_url")
        f["kap_url"] = link_cfg.get("kap_url") or f.get("kap_url")
        f["kap_kind"] = link_cfg.get("kap_kind", "detail")
        d, alloc, locks, flags = effective(con, f)
        if not d:
            return {"code": f["code"], "name": _display(f), "empty": True}
        meta = _field_meta(con, f["id"])
        # V3.3: an allocation not confirmed by the current official page is
        # shown as "no disclosed allocation", not as a pie chart of old data.
        shown_alloc = alloc if (meta.get("allocation") or {}).get("status") == "ok" else []
        nav_count = con.execute(
            "SELECT COUNT(*) AS n FROM nav_history WHERE fund_id=? "
            "AND COALESCE(caliber,'unit_nav')='unit_nav'", (f["id"],)
        ).fetchone()["n"]
        return {
            "code": f["code"], "name": _display(f),
            "official_name": f.get("official_name") or f["name"],
            "management_company": f.get("management_company"),
            "links": {
                "manager": f.get("manager_url"),
                "fund": f.get("fund_url"),
                "fund_is_home": bool(f.get("fund_url_is_home")),
                "tefas_home": C.TEFAS_HOME,
                "tefas": f.get("tefas_url"),
                "kap_home": C.KAP_HOME,
                "kap": f.get("kap_url"),
                "kap_kind": f.get("kap_kind", "detail"),
            },
            "tefas_status": f.get("tefas_status"),
            "field_meta": meta,
            # V4.0: three consistent official-source groups. Each group carries
            # the same two link labels — 官网 (institution home) and 基金详情
            # (the institution's page for this fund).
            "official_sources": [
                {"label": "基金公司", "en": "Company", "url_label": "官网",
                 "name": f.get("management_company"), "url": f.get("manager_url"),
                 "fund_url": f.get("fund_url"), "fund_url_label": "基金详情",
                 "fund_is_home": bool(f.get("fund_url_is_home")),
                 "kind": "manager"},
                {"label": "TEFAS", "en": "TEFAS", "url_label": "官网",
                 "name": "TEFAS", "url": C.TEFAS_HOME,
                 "fund_url": f.get("tefas_url"), "fund_url_label": "基金详情",
                 "kind": "tefas"},
                {"label": "KAP", "en": "KAP", "url_label": "官网",
                 "name": "KAP", "url": C.KAP_HOME,
                 "fund_url": f.get("kap_url"), "fund_url_label": "基金详情",
                 "fund_kind": f.get("kap_kind", "detail"),
                 "kind": "kap"},
            ],
            "system": {"last_update": local_display_date(get_setting(con, "last_success_at"))
                       if get_setting(con, "last_success_at") else "—",
                       "today": today_cn(), "timezone": C.TIMEZONE},
            "data_date": d["data_date"], "source": d["source"],
            "origin": d["origin"], "retrieved_at": d["retrieved_at"],
            "info": {k: _confirmed(d[k], meta, k) for k in
                     ["last_price", "shares", "total_value", "category_degree",
                      "investors", "market_share"]},
            "returns": {k: _confirmed(d[k], meta, k) for k in
                        ["daily_return", "monthly_return", "ytd_return", "yearly_return"]},
            "allocation": shown_alloc,
            "allocation_total": round(sum(a["percentage"] for a in shown_alloc), 2),
            "nav_available": nav_count > 0,
            "nav_count": nav_count,
            "nav_source": f["nav_source"],
            "locked_fields": locks,
            "qc_flags": flags,
            "status": system_status(con),
        }


PERIOD_DAYS = {"1m": 31, "3m": 92, "1y": 366}


def nav_series(code, period="1y"):
    """Real, per-day unit NAV straight from SQLite.

    V3.3: EVERY point carries its official `source`, its `origin` (auto/seed)
    and the time it was collected, so the chart can prove each value traces
    back to a specific official site. Nothing is interpolated or generated.
    """
    period = period if period in PERIOD_DAYS else "1y"
    with db() as con:
        f = _fund(con, code)
        if not f:
            return None
        # V3.3: only genuine unit-NAV rows are charted. Mixed-caliber official
        # rows are retained in the database for audit but never drawn.
        rows = [dict(r) for r in con.execute(
            "SELECT nav_date,nav_value,source,origin,retrieved_at FROM nav_history "
            "WHERE fund_id=? AND COALESCE(caliber,'unit_nav')='unit_nav' "
            "ORDER BY nav_date", (f["id"],)
        )]
        excluded = con.execute(
            "SELECT COUNT(*) FROM nav_history WHERE fund_id=? "
            "AND COALESCE(caliber,'unit_nav')<>'unit_nav'", (f["id"],)
        ).fetchone()[0]
        if not rows:
            return {"code": f["code"], "period": period, "available": False,
                    "points": [], "count": 0, "total": 0, "source": f["nav_source"],
                    "empty_reason": C.NAV_UNAVAILABLE_REASON.get(
                        f["code"], "官网未提供可验证的历史单位净值数据"),
                    "excluded_caliber": excluded,
                    "integrity": {"duplicate_dates": 0, "non_positive": 0,
                                  "official_only": True, "interpolated": 0}}
        last = datetime.strptime(rows[-1]["nav_date"], "%Y-%m-%d").date()
        cutoff = last - timedelta(days=PERIOD_DAYS[period])
        pts = [
            {"date": r["nav_date"], "value": r["nav_value"],
             "source": r["source"], "origin": r["origin"],
             "retrieved_at": r["retrieved_at"]}
            for r in rows
            if datetime.strptime(r["nav_date"], "%Y-%m-%d").date() >= cutoff
        ]
        dates = [r["nav_date"] for r in rows]
        non_positive = sum(1 for r in rows
                           if not isinstance(r["nav_value"], (int, float))
                           or r["nav_value"] <= 0)
        return {
            "code": f["code"], "period": period, "available": len(pts) > 0,
            "points": pts, "count": len(pts), "total": len(rows),
            "earliest": dates[0], "latest": dates[-1],
            "latest_value": rows[-1]["nav_value"],
            "source": rows[-1]["source"], "nav_source": f["nav_source"],
            "sources": sorted({r["source"] for r in rows if r["source"]}),
            "excluded_caliber": excluded,
            "integrity": {
                "duplicate_dates": len(dates) - len(set(dates)),
                "non_positive": non_positive,
                "official_only": all(r["origin"] in ("auto", "seed", "manual", "import")
                                     for r in rows),
                "interpolated": 0,
            },
        }


FX_PERIOD_DAYS = {"1m": 31, "3m": 92, "1y": 366}


def fx_series(period="1m"):
    """CBRT official USD/TRY BUYING rate (Döviz Alış / ForexBuying).

    Authoritative caliber is ``ForexBuying`` (stored in fx_rates.usd_buy) —
    never ForexSelling and never a concatenated/misspelled field. ForexSelling
    remains stored only as a secondary ``sell`` audit field and is not the
    headline value. The whole stored history uses the same buying caliber.

    The latest point is the most recent PUBLISHED bulletin, which may be older
    than the Beijing calendar date (weekend / Turkish public holiday). We keep
    that last valid official rate and always expose its real ``date`` plus the
    ``retrieved_at`` (last successful fetch) time, so a stale rate can never be
    mistaken for today's. ``source_url`` is the human-readable official query
    page; the raw XML fetch endpoint is exposed separately as ``fetch_url``.
    """
    period = period if period in FX_PERIOD_DAYS else "1m"
    with db() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT rate_date,usd_buy,usd_sell,bulletin_no,source,source_url,retrieved_at "
            "FROM fx_rates ORDER BY rate_date"
        )]
    if not rows:
        return {"available": False, "period": period, "points": [], "count": 0,
                "latest": None, "empty_reason": "CBRT 官方汇率尚未采集"}
    latest, prev = rows[-1], (rows[-2] if len(rows) > 1 else None)
    change = None
    if prev and prev["usd_buy"]:
        change = (latest["usd_buy"] / prev["usd_buy"] - 1) * 100
    last_d = datetime.strptime(latest["rate_date"], "%Y-%m-%d").date()
    cutoff = last_d - timedelta(days=FX_PERIOD_DAYS[period])
    pts = [{"date": r["rate_date"], "rate": r["usd_buy"]}
           for r in rows if r["usd_buy"] is not None
           and datetime.strptime(r["rate_date"], "%Y-%m-%d").date() >= cutoff]

    def _ref(days):
        edge = last_d - timedelta(days=days)
        cand = [r for r in rows
                if datetime.strptime(r["rate_date"], "%Y-%m-%d").date() <= edge]
        return cand[-1] if cand else None

    def _chg(ref):
        if not ref or not ref["usd_buy"]:
            return None
        return (latest["usd_buy"] / ref["usd_buy"] - 1) * 100

    r30, r365 = _ref(30), _ref(365)
    win = [r for r in rows
           if r["usd_buy"] is not None
           and datetime.strptime(r["rate_date"], "%Y-%m-%d").date()
           >= last_d - timedelta(days=365)]
    return {
        "available": True, "period": period,
        "latest": {
            "date": latest["rate_date"],
            "rate": latest["usd_buy"],          # authoritative: ForexBuying
            "buy": latest["usd_buy"],
            "sell": latest["usd_sell"],         # secondary audit reference only
            "bulletin_no": latest["bulletin_no"],
            "change_pct": change,
            "prev_date": prev["rate_date"] if prev else None,
            "prev_rate": prev["usd_buy"] if prev else None,
            "source": latest["source"],
            # Human-readable official page for the user's click.
            "source_url": C.CBRT_FX_OFFICIAL_PAGE,
            # Raw XML endpoint used by the backend collector.
            "fetch_url": latest["source_url"],
            "retrieved_at": latest["retrieved_at"],
        },
        "stats": {
            "chg_30d": _chg(r30), "ref_30d": r30["rate_date"] if r30 else None,
            "chg_1y": _chg(r365), "ref_1y": r365["rate_date"] if r365 else None,
            "low_1y": min((r["usd_buy"] for r in win), default=None),
            "high_1y": max((r["usd_buy"] for r in win), default=None),
        },
        "points": pts, "count": len(pts),
        "coverage": {"first": rows[0]["rate_date"], "last": latest["rate_date"],
                     "total": len(rows)},
        "caliber": "CBRT Döviz Alış / ForexBuying (USD 买入价)",
        "official_page": C.CBRT_FX_OFFICIAL_PAGE,
    }


def fx_history(date_from=None, date_to=None):
    """Full CBRT USD/TRY buying-rate history for export/query."""
    w, p = ["usd_buy IS NOT NULL"], []
    if date_from:
        w.append("rate_date>=?"); p.append(date_from)
    if date_to:
        w.append("rate_date<=?"); p.append(date_to)
    with db() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT rate_date,usd_buy,usd_sell,unit,bulletin_no,source,"
            "source_url,retrieved_at FROM fx_rates WHERE " + " AND ".join(w) +
            " ORDER BY rate_date", p)]
    out = []
    for r in rows:
        out.append({
            "rate_date": r["rate_date"],
            "usd_try_buy": r["usd_buy"],
            "usd_try_sell": r["usd_sell"],
            "unit": r["unit"],
            "bulletin_no": r["bulletin_no"],
            "source": r["source"],
            "source_url": C.CBRT_FX_OFFICIAL_PAGE,
            "caliber": C.CBRT_FX_CALIBER,
            "retrieved_at": r["retrieved_at"],
        })
    return out


def quality_check(values, allocations, prev_values=None):
    """Return anomaly descriptions. Never modifies any value."""
    flags = []
    total = sum(float(a.get("percentage") or 0) for a in allocations)
    if allocations and abs(total - 100) > C.ALLOCATION_SUM_TOLERANCE:
        flags.append({"type": "allocation_sum",
                      "message": "资产配置合计 %.2f%%，偏离 100%% 超过容差" % total})
    lp, sh, tv = values.get("last_price"), values.get("shares"), values.get("total_value")
    if lp and sh and tv:
        expected = lp * sh
        if expected and abs(tv - expected) / tv > C.VALUE_CONSISTENCY_TOLERANCE:
            flags.append({"type": "value_consistency",
                          "message": "净值 × 份额 与基金总规模偏差超过 5%"})
    if prev_values and prev_values.get("last_price") and lp:
        change = abs(lp - prev_values["last_price"]) / prev_values["last_price"]
        if change > C.NAV_JUMP_THRESHOLD:
            flags.append({"type": "nav_jump",
                          "message": "单位净值较上一条变动 %.1f%%，请人工复核" % (change * 100)})
    return flags


# ---------------------------------------------------------------- admin ----
IDENTITY_FIELDS = [
    "name", "display_name", "official_name", "management_company",
    "manager_url", "fund_url", "tefas_url", "kap_url", "tefas_status",
    "code", "display_order",
]


def _archive_effective(con, fund, key, value, when, *, origin, note, source=None):
    """V4.2: record a manual correction / unlock-restore in the archive."""
    from app.archive import (DEFAULT_LABELS, FIELD_UNITS, _canonical_allocation,
                             record_field)
    latest = con.execute(
        "SELECT * FROM snapshots WHERE fund_id=? ORDER BY data_date DESC,id DESC LIMIT 1",
        (fund["id"],)).fetchone()
    ddate = latest["data_date"] if latest else None
    common = dict(
        fund_id=fund["id"], fund_code=fund["code"], field_key=key,
        data_date=ddate,
        source=source or ("manual" if origin == "manual"
                          else (latest["source"] if latest else None)),
        source_label=("人工修正 / Manual" if origin == "manual"
                      else DEFAULT_LABELS.get(key)),
        retrieved_at=when, origin=origin, note=note,
    )
    if key == "allocation":
        rows = value if isinstance(value, list) else json.loads(value or "[]")
        canonical = _canonical_allocation(rows)
        return record_field(con, normalized_value=None, text_value=canonical,
                            raw_value=canonical, unit="%", **common)
    if key in NUMERIC:
        return record_field(con, normalized_value=to_float(value),
                            raw_value=None if value is None else str(value),
                            unit=FIELD_UNITS.get(key), **common)
    text = None if value is None else str(value)
    return record_field(con, normalized_value=None, text_value=text,
                        raw_value=text, unit=FIELD_UNITS.get(key), **common)


def set_manual_field(code, key, value, lock=True):
    """Identity columns live in `funds`; collected numeric/text fields live in
    `overrides` so a manual edit never rewrites the append-only history."""
    if key not in C.ALL_DATA_FIELDS + IDENTITY_FIELDS:
        raise ValueError("unknown field: " + str(key))
    with db() as con:
        f = _fund(con, code)
        if not f:
            return None
        now = utcnow_iso()
        if key == "code":
            new_code = str(value or "").strip().upper()
            if not new_code:
                raise ValueError("基金代码不能为空")
            clash = con.execute("SELECT id FROM funds WHERE code=? AND id<>?",
                                (new_code, f["id"])).fetchone()
            if clash:
                raise ValueError("基金代码 " + new_code + " 已存在")
            con.execute("UPDATE funds SET code=?,updated_at=? WHERE id=?",
                        (new_code, now, f["id"]))
        elif key == "display_order":
            con.execute("UPDATE funds SET display_order=?,updated_at=? WHERE id=?",
                        (int(to_float(value) or 0), now, f["id"]))
        elif key in IDENTITY_FIELDS:
            # Kept in the funds master table — the short display name can NEVER
            # overwrite `name` / `official_name`.
            text = "" if value is None else str(value)
            con.execute(f"UPDATE funds SET {key}=?,updated_at=? WHERE id=?",
                        (text, now, f["id"]))
        else:
            if key == "allocation":
                rows = value if isinstance(value, list) else json.loads(str(value))
                clean = [{"asset_class": str(a["asset_class"]),
                          "percentage": float(a["percentage"]),
                          "color": a.get("color") or C.ASSET_COLORS.get(
                              str(a["asset_class"]), C.FALLBACK_COLORS[0])}
                         for a in rows]
                stored = json.dumps(clean, ensure_ascii=False)
            else:
                stored = "" if value is None else str(value)
            con.execute(
                "INSERT INTO overrides(fund_id,field_key,value,updated_at,note) "
                "VALUES(?,?,?,?,?) ON CONFLICT(fund_id,field_key) DO UPDATE SET "
                "value=excluded.value, updated_at=excluded.updated_at",
                (f["id"], key, stored, now, "manual"),
            )
            if lock:
                con.execute(
                    "INSERT OR IGNORE INTO field_locks(fund_id,field_key,locked_at) VALUES(?,?,?)",
                    (f["id"], key, now),
                )
            _archive_effective(con, f, key, value, now, origin="manual",
                               note="后台人工修改" + ("并锁定" if lock else ""))
    return True


def set_lock(code, key, locked):
    with db() as con:
        f = _fund(con, code)
        if not f:
            return None
        if locked:
            con.execute("INSERT OR IGNORE INTO field_locks(fund_id,field_key,locked_at) VALUES(?,?,?)",
                        (f["id"], key, utcnow_iso()))
        else:
            con.execute("DELETE FROM field_locks WHERE fund_id=? AND field_key=?", (f["id"], key))
            # Unlocking explicitly restores the automatically collected value.
            con.execute("DELETE FROM overrides WHERE fund_id=? AND field_key=?", (f["id"], key))
            if key in NUMERIC + TEXT + ["allocation"]:
                latest = con.execute(
                    "SELECT * FROM snapshots WHERE fund_id=? "
                    "ORDER BY data_date DESC,id DESC LIMIT 1", (f["id"],)).fetchone()
                if latest:
                    if key == "allocation":
                        restored = [dict(r) for r in con.execute(
                            "SELECT asset_class,percentage,color FROM allocations "
                            "WHERE snapshot_id=? ORDER BY sort_order,id", (latest["id"],))]
                    else:
                        restored = latest[key]
                    _archive_effective(con, f, key, restored, utcnow_iso(),
                                       origin="auto", source=latest["source"],
                                       note="解除人工锁定，恢复自动采集值")
    return True


def admin_state(code=None):
    with db() as con:
        funds = []
        for f in list_funds(con, active_only=False):
            d, alloc, locks, flags = effective(con, f)
            funds.append({
                **f,
                "data": {k: (d[k] if d else None) for k in NUMERIC + TEXT},
                "data_date": d["data_date"] if d else None,
                "allocation": alloc,
                "locks": locks,
                "qc_flags": flags,
                "field_meta": _field_meta(con, f["id"]),
            })
        return {
            "funds": funds,
            "field_labels": C.FIELD_LABELS,
            "numeric_fields": NUMERIC,
            "text_fields": TEXT,
            "identity_fields": IDENTITY_FIELDS,
            "status": system_status(con),
            "brand": C.BRAND, "brand_cn": C.BRAND_CN,
            "timezone": C.TIMEZONE,
        }


def _clean_date(value):
    if not value:
        return None
    s = str(value).strip()[:10]
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return s
    except ValueError:
        return None


def _norm_codes(code=None, codes=None):
    parts = []
    for src in (codes, code):
        if src is None:
            continue
        if isinstance(src, (list, tuple, set)):
            parts.extend(src)
        else:
            parts.extend(str(src).replace(";", ",").split(","))
    out = []
    for p in parts:
        c = str(p).strip().upper()
        if c and c not in out:
            out.append(c)
    return out


def history(code=None, limit=300, *, codes=None, field=None, date_from=None,
            date_to=None, source=None, record_type=None, status=None, page=1,
            page_size=None, order="desc", all_rows=False, exclude_recheck=False):
    """Complete historical archive query with filters and explicit totals.

    Supports one code (``code=RAA``), multiple codes (``codes=RAA,NGC`` or a
    list) and all funds (empty selection). Nothing is silently truncated:
    every dataset reports its full row count, ``page_size=0`` (or
    ``all_rows=True``) returns everything, and a very large request is capped
    only with an explicit ``truncated`` flag + total.
    """
    code_list = _norm_codes(code, codes)
    field = (field or "").strip() or None
    date_from = _clean_date(date_from)
    date_to = _clean_date(date_to)
    source = (source or "").strip() or None
    record_type = (record_type or "").strip() or None
    status = (status or "").strip() or None
    order = "asc" if str(order or "").lower() == "asc" else "desc"

    if all_rows:
        ps = 0
    elif page_size is None:
        ps = int(limit) if limit else 200
    else:
        ps = int(page_size)
    if ps < 0:
        ps = 0
    MAX_PAGE = 50000
    capped = ps > MAX_PAGE
    if capped:
        ps = MAX_PAGE
    page = max(1, int(page or 1))
    offset = (page - 1) * ps if ps > 0 else 0
    limit_sql = "" if ps == 0 else " LIMIT ? OFFSET ?"
    page_params = [] if ps == 0 else [ps, offset]
    ord_sql = "ASC" if order == "asc" else "DESC"

    out = {
        "snapshots": [], "nav": [], "archive": [], "provenance": [], "events": [],
        "totals": {"snapshots": 0, "nav": 0, "archive": 0, "provenance": 0,
                   "events": 0},
        "page": page, "page_size": ps, "order": order, "truncated": capped,
        "filters": {"code": code_list[0] if len(code_list) == 1 else None,
                    "codes": code_list, "field": field,
                    "date_from": date_from, "date_to": date_to, "source": source,
                    "record_type": record_type, "status": status},
        "source_options": [], "unknown_code": False, "unknown_codes": [],
    }

    with db() as con:
        fids, unknown = [], []
        for c in code_list:
            f = _fund(con, c)
            if f:
                fids.append(f["id"])
            else:
                unknown.append(c)
        out["unknown_codes"] = unknown
        if unknown and not fids:
            out["unknown_code"] = True
            out["source_options"] = _source_options(con)
            return out

        def _fund_where(alias):
            if not fids:
                return None, []
            return (alias + " IN (" + ",".join(["?"] * len(fids)) + ")", list(fids))

        # ---------------- field-level archive ----------------
        w, p = ["1=1"], []
        if fids:
            clause, params = _fund_where("h.fund_id")
            w.append(clause); p.extend(params)
        if field:
            w.append("h.field_key=?"); p.append(field)
        if date_from:
            w.append("h.data_date>=?"); p.append(date_from)
        if date_to:
            w.append("h.data_date<=?"); p.append(date_to)
        if source:
            w.append("h.source LIKE ?"); p.append("%" + source + "%")
        if record_type:
            w.append("h.record_type=?"); p.append(record_type)
        if status:
            w.append("h.status=?"); p.append(status)
        if exclude_recheck:
            w.append("h.record_type<>'recheck'")
        where = " AND ".join(w)
        out["totals"]["archive"] = con.execute(
            "SELECT COUNT(*) FROM history_archive h WHERE " + where, p).fetchone()[0]
        out["archive"] = [dict(r) for r in con.execute(
            "SELECT h.id,h.fund_code,h.field_key,h.raw_value,h.normalized_value,"
            "h.text_value,h.unit,h.data_date,h.source,h.source_label,h.caliber,"
            "h.retrieved_at,h.run_id,h.origin,h.version,h.record_type,"
            "h.is_current,h.status,h.changed,h.supersedes_id,h.note,h.qc_flags "
            "FROM history_archive h WHERE " + where +
            " ORDER BY h.data_date " + ord_sql + ", h.version " + ord_sql +
            ", h.id " + ord_sql + limit_sql, (*p, *page_params))]

        # ---------------- snapshots (versions preserved) ----------------
        w, p = ["1=1"], []
        if fids:
            clause, params = _fund_where("s.fund_id")
            w.append(clause); p.extend(params)
        if date_from:
            w.append("s.data_date>=?"); p.append(date_from)
        if date_to:
            w.append("s.data_date<=?"); p.append(date_to)
        if source:
            w.append("s.source LIKE ?"); p.append("%" + source + "%")
        if record_type == "original":
            w.append("COALESCE(s.version,1)=1")
        elif record_type == "correction":
            w.append("COALESCE(s.version,1)>1")
        if status == "effective":
            w.append("COALESCE(s.is_current,1)=1")
        elif status == "superseded":
            w.append("COALESCE(s.is_current,1)=0")
        where = " AND ".join(w)
        out["totals"]["snapshots"] = con.execute(
            "SELECT COUNT(*) FROM snapshots s WHERE " + where, p).fetchone()[0]
        out["snapshots"] = [dict(r) for r in con.execute(
            "SELECT s.id,f.code AS fund_code,s.data_date,s.retrieved_at,s.source,"
            "s.origin,s.last_price,s.total_value,s.shares,s.investors,s.qc_flags,"
            "COALESCE(s.version,1) AS version,COALESCE(s.is_current,1) AS is_current,"
            "s.supersedes_id,s.run_id,"
            "CASE WHEN COALESCE(s.version,1)>1 THEN 'correction' ELSE 'original' END AS record_type,"
            "CASE WHEN COALESCE(s.is_current,1)=1 THEN 'effective' ELSE 'superseded' END AS status "
            "FROM snapshots s JOIN funds f ON f.id=s.fund_id WHERE " + where +
            " ORDER BY s.data_date " + ord_sql + ", s.id " + ord_sql + limit_sql,
            (*p, *page_params))]

        # ---------------- NAV history ----------------
        w, p = ["COALESCE(n.caliber,'unit_nav')='unit_nav'"], []
        if fids:
            clause, params = _fund_where("n.fund_id")
            w.append(clause); p.extend(params)
        if date_from:
            w.append("n.nav_date>=?"); p.append(date_from)
        if date_to:
            w.append("n.nav_date<=?"); p.append(date_to)
        if source:
            w.append("n.source LIKE ?"); p.append("%" + source + "%")
        where = " AND ".join(w)
        out["totals"]["nav"] = con.execute(
            "SELECT COUNT(*) FROM nav_history n WHERE " + where, p).fetchone()[0]
        out["nav"] = [dict(r) for r in con.execute(
            "SELECT n.id,f.code AS fund_code,n.nav_date,n.nav_value,n.source,"
            "n.origin,n.caliber,n.retrieved_at "
            "FROM nav_history n JOIN funds f ON f.id=n.fund_id WHERE " + where +
            " ORDER BY n.nav_date " + ord_sql + ", n.id " + ord_sql + limit_sql,
            (*p, *page_params))]

        # ---------------- provenance history ----------------
        w, p = ["1=1"], []
        if fids:
            clause, params = _fund_where("mh.fund_id")
            w.append(clause); p.extend(params)
        if field:
            w.append("mh.field_key=?"); p.append(field)
        if date_from:
            w.append("mh.data_date>=?"); p.append(date_from)
        if date_to:
            w.append("mh.data_date<=?"); p.append(date_to)
        if source:
            w.append("mh.source LIKE ?"); p.append("%" + source + "%")
        where = " AND ".join(w)
        out["totals"]["provenance"] = con.execute(
            "SELECT COUNT(*) FROM field_meta_history mh WHERE " + where, p).fetchone()[0]
        out["provenance"] = [dict(r) for r in con.execute(
            "SELECT mh.id,COALESCE(mh.fund_code,f.code) AS fund_code,mh.field_key,"
            "mh.source,mh.source_url,mh.source_label,mh.data_date,mh.retrieved_at,"
            "mh.status,mh.note,mh.raw_value,mh.unit,mh.caliber,mh.prev_source,"
            "mh.prev_raw_value,mh.prev_status,mh.changed,mh.run_id,mh.recorded_at "
            "FROM field_meta_history mh LEFT JOIN funds f ON f.id=mh.fund_id WHERE "
            + where + " ORDER BY mh.recorded_at " + ord_sql + ", mh.id " + ord_sql
            + limit_sql, (*p, *page_params))]

        # ---------------- collection events (incl. failures) ----------------
        w, p = ["1=1"], []
        if code_list:
            w.append("e.fund_code IN (" + ",".join(["?"] * len(code_list)) + ")")
            p.extend(code_list)
        if date_from:
            w.append("substr(e.attempt_at,1,10)>=?"); p.append(date_from)
        if date_to:
            w.append("substr(e.attempt_at,1,10)<=?"); p.append(date_to)
        if source:
            w.append("e.source LIKE ?"); p.append("%" + source + "%")
        if status in ("updated", "unchanged", "not_published", "failed", "ok",
                      "partial", "no_content"):
            w.append("e.status=?"); p.append(status)
        where = " AND ".join(w)
        out["totals"]["events"] = con.execute(
            "SELECT COUNT(*) FROM collection_events e WHERE " + where, p).fetchone()[0]
        out["events"] = [dict(r) for r in con.execute(
            "SELECT e.id,e.run_id,e.module,e.fund_code,e.attempt_at,e.status,"
            "e.data_date,e.source,e.source_url,e.fields_collected,"
            "e.fields_changed,e.nav_points_added,e.snapshot_id,e.error,"
            "e.message,e.details FROM collection_events e WHERE " + where +
            " ORDER BY e.attempt_at " + ord_sql + ", e.id " + ord_sql + limit_sql,
            (*p, *page_params))]

        out["source_options"] = _source_options(con)
    return out


# ----------------------------------------------------- direct history view --
DATA_TYPE_ALIASES = {
    "snapshots": "snapshots", "snapshot": "snapshots", "daily": "snapshots",
    "current": "snapshots", "快照": "snapshots",
    "nav": "nav", "nav_history": "nav", "navhistory": "nav", "净值": "nav",
    "size": "size", "sizes": "size", "size_history": "size", "规模": "size",
    "returns": "returns", "return": "returns", "returns_history": "returns",
    "收益率": "returns", "investors": "investors", "investor": "investors",
    "investors_history": "investors", "投资者": "investors",
}

TYPE_COLUMNS = {
    "snapshots": [
        ("fund_code", "基金代码", "text"), ("data_date", "数据日期", "date"),
        ("last_price", "单位净值 (TL)", "num"), ("total_value", "基金总规模 (TL)", "num"),
        ("shares", "基金份额", "num"), ("investors", "投资者人数", "num"),
        ("daily_return", "日收益率 (%)", "pct"), ("monthly_return", "月收益率 (%)", "pct"),
        ("ytd_return", "年初至今 (%)", "pct"), ("yearly_return", "近一年 (%)", "pct"),
        ("market_share", "市场份额 (%)", "num"),
        ("category_degree", "类别排名", "text"),
        ("source", "来源", "text"), ("retrieved_at", "采集时间", "time"),
    ],
    "nav": [
        ("fund_code", "基金代码", "text"), ("data_date", "净值日期", "date"),
        ("nav_value", "单位净值 (TL)", "num"), ("source", "来源", "text"),
        ("origin", "写入方式", "text"), ("caliber", "口径", "text"),
        ("retrieved_at", "采集时间", "time"),
    ],
    "size": [
        ("fund_code", "基金代码", "text"), ("data_date", "数据日期", "date"),
        ("total_value", "基金总规模 (TL)", "num"), ("shares", "基金份额", "num"),
        ("source", "来源", "text"), ("source_label", "官网原始标签", "text"),
        ("retrieved_at", "采集时间", "time"),
    ],
    "returns": [
        ("fund_code", "基金代码", "text"), ("data_date", "数据日期", "date"),
        ("daily_return", "日收益率 (%)", "pct"), ("monthly_return", "月收益率 (%)", "pct"),
        ("ytd_return", "年初至今 (%)", "pct"), ("yearly_return", "近一年 (%)", "pct"),
        ("source", "来源", "text"), ("source_label", "官网原始标签", "text"),
        ("retrieved_at", "采集时间", "time"),
    ],
    "investors": [
        ("fund_code", "基金代码", "text"), ("data_date", "数据日期", "date"),
        ("investors", "投资者人数", "num"), ("source", "来源", "text"),
        ("source_label", "官网原始标签", "text"),
        ("retrieved_at", "采集时间", "time"),
    ],
}


def history_records(codes=None, data_type="snapshots", *, date_from=None,
                    date_to=None, order="desc", sort="date", page=1,
                    page_size=50, source=None):
    """Direct, paginated history table for the admin History tab.

    Returns one clean table for the chosen business data type. Same fund +
    same data date appears at most once (current effective version); older
    versions remain preserved in history_archive for audit.
    """
    code_list = _norm_codes(None, codes)
    dt = DATA_TYPE_ALIASES.get(str(data_type or "snapshots").strip().lower(),
                               "snapshots")
    date_from = _clean_date(date_from)
    date_to = _clean_date(date_to)
    order = "asc" if str(order or "").lower() == "asc" else "desc"
    sort = "fund" if str(sort or "").lower() == "fund" else "date"
    source = (source or "").strip() or None
    try:
        ps = int(page_size if page_size is not None else 50)
    except (TypeError, ValueError):
        ps = 50
    if ps < 0:
        ps = 0
    MAX_PAGE = 50000
    truncated = ps > MAX_PAGE
    if truncated:
        ps = MAX_PAGE
    page = max(1, int(page or 1))
    offset = (page - 1) * ps if ps > 0 else 0
    limit_sql = "" if ps == 0 else " LIMIT ? OFFSET ?"
    page_params = [] if ps == 0 else [ps, offset]
    ord_sql = "ASC" if order == "asc" else "DESC"

    cols = TYPE_COLUMNS[dt]
    out = {
        "data_type": dt, "columns": [{"key": k, "label": lab, "type": typ}
                                     for k, lab, typ in cols],
        "rows": [], "total": 0, "page": page, "page_size": ps,
        "pages": 1, "order": order, "sort": sort,
        "codes": code_list, "date_from": date_from, "date_to": date_to,
        "unknown_codes": [], "truncated": truncated,
        "counts": {}, "funds": [], "type_label": {
            "snapshots": "每日基金数据快照", "nav": "历史净值",
            "size": "历史规模", "returns": "历史收益率",
            "investors": "历史投资者人数",
        }[dt],
    }

    with db() as con:
        funds = list_funds(con, active_only=False)
        out["funds"] = [{"code": f["code"], "name": _display(f)} for f in funds]
        valid_codes = {f["code"] for f in funds}
        unknown = [c for c in code_list if c not in valid_codes]
        out["unknown_codes"] = unknown
        code_list = [c for c in code_list if c in valid_codes]
        if unknown and not code_list:
            return out
        out["codes"] = code_list
        fids = []
        if code_list:
            q = ",".join(["?"] * len(code_list))
            fids = [r["id"] for r in con.execute(
                "SELECT id FROM funds WHERE code IN (" + q + ")", code_list)]

        def fund_clause(alias):
            if not fids:
                return None, []
            return (alias + " IN (" + ",".join(["?"] * len(fids)) + ")",
                    list(fids))

        def common_archive_where():
            w, p = ["h.is_current=1"], []
            if fids:
                clause, params = fund_clause("h.fund_id")
                w.append(clause); p.extend(params)
            if date_from:
                w.append("h.data_date>=?"); p.append(date_from)
            if date_to:
                w.append("h.data_date<=?"); p.append(date_to)
            if source:
                w.append("h.source LIKE ?"); p.append("%" + source + "%")
            return w, p

        def order_sql(date_col, code_col):
            if sort == "fund":
                return " ORDER BY " + code_col + " " + ord_sql + ", " + date_col + " " + ord_sql
            return " ORDER BY " + date_col + " " + ord_sql + ", " + code_col + " ASC"

        if dt == "snapshots":
            w, p = ["COALESCE(s.is_current,1)=1"], []
            if fids:
                clause, params = fund_clause("s.fund_id")
                w.append(clause); p.extend(params)
            if date_from:
                w.append("s.data_date>=?"); p.append(date_from)
            if date_to:
                w.append("s.data_date<=?"); p.append(date_to)
            if source:
                w.append("s.source LIKE ?"); p.append("%" + source + "%")
            where = " AND ".join(w)
            out["total"] = con.execute(
                "SELECT COUNT(*) FROM snapshots s WHERE " + where, p).fetchone()[0]
            out["rows"] = [dict(r) for r in con.execute(
                "SELECT f.code AS fund_code,s.data_date,s.last_price,s.total_value,"
                "s.shares,s.investors,s.market_share,s.category_degree,"
                "s.daily_return,s.monthly_return,s.ytd_return,s.yearly_return,"
                "s.source,s.retrieved_at,COALESCE(s.version,1) AS version "
                "FROM snapshots s JOIN funds f ON f.id=s.fund_id WHERE " + where +
                order_sql("s.data_date", "f.code") + limit_sql,
                (*p, *page_params))]

        elif dt == "nav":
            w, p = ["COALESCE(n.caliber,'unit_nav')='unit_nav'"], []
            if fids:
                clause, params = fund_clause("n.fund_id")
                w.append(clause); p.extend(params)
            if date_from:
                w.append("n.nav_date>=?"); p.append(date_from)
            if date_to:
                w.append("n.nav_date<=?"); p.append(date_to)
            if source:
                w.append("n.source LIKE ?"); p.append("%" + source + "%")
            where = " AND ".join(w)
            out["total"] = con.execute(
                "SELECT COUNT(*) FROM nav_history n WHERE " + where, p).fetchone()[0]
            out["rows"] = [dict(r) for r in con.execute(
                "SELECT f.code AS fund_code,n.nav_date AS data_date,"
                "n.nav_value,n.source,n.origin,"
                "COALESCE(n.caliber,'unit_nav') AS caliber,n.retrieved_at "
                "FROM nav_history n JOIN funds f ON f.id=n.fund_id WHERE " + where +
                order_sql("n.nav_date", "f.code") + limit_sql,
                (*p, *page_params))]

        elif dt == "size":
            w, p = common_archive_where()
            w.append("h.field_key IN ('total_value','shares')")
            where = " AND ".join(w)
            base = ("FROM history_archive h WHERE " + where +
                    " GROUP BY h.fund_code,h.data_date")
            out["total"] = con.execute(
                "SELECT COUNT(*) FROM (SELECT 1 " + base + ")", p).fetchone()[0]
            rows = [dict(r) for r in con.execute(
                "SELECT h.fund_code,h.data_date,"
                "MAX(CASE WHEN h.field_key='total_value' THEN h.normalized_value END) AS total_value,"
                "MAX(CASE WHEN h.field_key='shares' THEN h.normalized_value END) AS shares,"
                "COALESCE(MAX(CASE WHEN h.field_key='total_value' THEN h.source END),MAX(h.source)) AS source,"
                "COALESCE(MAX(CASE WHEN h.field_key='total_value' THEN h.source_label END),MAX(h.source_label)) AS source_label,"
                "MAX(h.retrieved_at) AS retrieved_at "
                + base + order_sql("h.data_date", "h.fund_code") + limit_sql,
                (*p, *page_params))]
            out["rows"] = rows

        elif dt == "returns":
            w, p = common_archive_where()
            w.append("h.field_key IN ('daily_return','monthly_return','ytd_return','yearly_return')")
            where = " AND ".join(w)
            base = ("FROM history_archive h WHERE " + where +
                    " GROUP BY h.fund_code,h.data_date")
            out["total"] = con.execute(
                "SELECT COUNT(*) FROM (SELECT 1 " + base + ")", p).fetchone()[0]
            rows = [dict(r) for r in con.execute(
                "SELECT h.fund_code,h.data_date,"
                "MAX(CASE WHEN h.field_key='daily_return' THEN h.normalized_value END) AS daily_return,"
                "MAX(CASE WHEN h.field_key='monthly_return' THEN h.normalized_value END) AS monthly_return,"
                "MAX(CASE WHEN h.field_key='ytd_return' THEN h.normalized_value END) AS ytd_return,"
                "MAX(CASE WHEN h.field_key='yearly_return' THEN h.normalized_value END) AS yearly_return,"
                "COALESCE(MAX(CASE WHEN h.field_key='daily_return' THEN h.source END),MAX(h.source)) AS source,"
                "COALESCE(MAX(CASE WHEN h.field_key='daily_return' THEN h.source_label END),MAX(h.source_label)) AS source_label,"
                "MAX(h.retrieved_at) AS retrieved_at "
                + base + order_sql("h.data_date", "h.fund_code") + limit_sql,
                (*p, *page_params))]
            out["rows"] = rows

        elif dt == "investors":
            w, p = common_archive_where()
            w.append("h.field_key='investors'")
            where = " AND ".join(w)
            out["total"] = con.execute(
                "SELECT COUNT(*) FROM history_archive h WHERE " + where, p).fetchone()[0]
            out["rows"] = [dict(r) for r in con.execute(
                "SELECT h.fund_code,h.data_date,h.normalized_value AS investors,"
                "h.source,h.source_label,h.retrieved_at "
                "FROM history_archive h WHERE " + where +
                order_sql("h.data_date", "h.fund_code") + limit_sql,
                (*p, *page_params))]

        # per-type counts for the selected fund/date scope (for quick overview)
        counts = {}
        w, p = ["COALESCE(s.is_current,1)=1"], []
        if fids:
            clause, params = fund_clause("s.fund_id")
            w.append(clause); p.extend(params)
        if date_from:
            w.append("s.data_date>=?"); p.append(date_from)
        if date_to:
            w.append("s.data_date<=?"); p.append(date_to)
        counts["snapshots"] = con.execute(
            "SELECT COUNT(*) FROM snapshots s WHERE " + " AND ".join(w), p).fetchone()[0]
        w, p = ["COALESCE(n.caliber,'unit_nav')='unit_nav'"], []
        if fids:
            clause, params = fund_clause("n.fund_id")
            w.append(clause); p.extend(params)
        if date_from:
            w.append("n.nav_date>=?"); p.append(date_from)
        if date_to:
            w.append("n.nav_date<=?"); p.append(date_to)
        counts["nav"] = con.execute(
            "SELECT COUNT(*) FROM nav_history n WHERE " + " AND ".join(w), p).fetchone()[0]
        for key, fks in (("size", ("total_value", "shares")),
                         ("returns", ("daily_return", "monthly_return",
                                      "ytd_return", "yearly_return")),
                         ("investors", ("investors",))):
            w, p = common_archive_where()
            w.append("h.field_key IN (" + ",".join(["?"] * len(fks)) + ")")
            p.extend(fks)
            counts[key] = con.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM history_archive h WHERE " +
                " AND ".join(w) + " GROUP BY h.fund_code,h.data_date)", p).fetchone()[0]
        out["counts"] = counts
        if ps > 0:
            out["pages"] = max(1, (out["total"] + ps - 1) // ps)
        else:
            out["pages"] = 1
        if page > out["pages"] and out["total"] > 0:
            out["page"] = out["pages"]
    return out


def _source_options(con):
    try:
        rows = con.execute(
            "SELECT DISTINCT source FROM history_archive WHERE source IS NOT NULL "
            "AND source<>'' ORDER BY source").fetchall()
        return [r["source"] for r in rows]
    except Exception:                                  # noqa: BLE001
        return []


def recent_runs(limit=20):
    with db() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM update_runs ORDER BY rowid DESC LIMIT ?", (limit,)
        )]

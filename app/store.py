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

    # --- FX (CBRT ForexSelling) ------------------------------------------
    fx = con.execute(
        "SELECT rate_date, retrieved_at, source, source_url, usd_buy, usd_sell "
        "FROM fx_rates ORDER BY rate_date DESC LIMIT 1").fetchone()
    out["fx"] = {
        "last_success_at": fx["retrieved_at"] if fx else None,
        "data_date": fx["rate_date"] if fx else None,
        "state": "ok" if (fx and fx["usd_sell"] is not None) else "unavailable",
        "ok": bool(fx and fx["usd_sell"] is not None),
        "error": None if (fx and fx["usd_sell"] is not None)
                  else "CBRT 官方汇率尚未采集或卖出价缺失",
        "caliber": C.CBRT_FX_CALIBER,
        "source": fx["source"] if fx else "CBRT",
        # User-clickable official query page (never the raw XML endpoint).
        "source_url": C.CBRT_FX_OFFICIAL_PAGE,
        "fetch_url": fx["source_url"] if fx else None,
        "rate": fx["usd_sell"] if fx else None,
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
    """CBRT official USD/TRY SELLING rate (Döviz Satış / ForexSelling).

    Authoritative caliber is ``ForexSelling`` — never ForexBuying and never a
    concatenated/misspelled field. ForexBuying remains stored only as a
    secondary ``buy`` audit field and is not the headline value.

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
            "SELECT rate_date,usd_sell,usd_buy,bulletin_no,source,source_url,retrieved_at "
            "FROM fx_rates ORDER BY rate_date"
        )]
    if not rows:
        return {"available": False, "period": period, "points": [], "count": 0,
                "latest": None, "empty_reason": "CBRT 官方汇率尚未采集"}
    latest, prev = rows[-1], (rows[-2] if len(rows) > 1 else None)
    change = None
    if prev and prev["usd_sell"]:
        change = (latest["usd_sell"] / prev["usd_sell"] - 1) * 100
    last_d = datetime.strptime(latest["rate_date"], "%Y-%m-%d").date()
    cutoff = last_d - timedelta(days=FX_PERIOD_DAYS[period])
    pts = [{"date": r["rate_date"], "rate": r["usd_sell"]}
           for r in rows if r["usd_sell"] is not None
           and datetime.strptime(r["rate_date"], "%Y-%m-%d").date() >= cutoff]

    def _ref(days):
        edge = last_d - timedelta(days=days)
        cand = [r for r in rows
                if datetime.strptime(r["rate_date"], "%Y-%m-%d").date() <= edge]
        return cand[-1] if cand else None

    def _chg(ref):
        if not ref or not ref["usd_sell"]:
            return None
        return (latest["usd_sell"] / ref["usd_sell"] - 1) * 100

    r30, r365 = _ref(30), _ref(365)
    win = [r for r in rows
           if r["usd_sell"] is not None
           and datetime.strptime(r["rate_date"], "%Y-%m-%d").date()
           >= last_d - timedelta(days=365)]
    return {
        "available": True, "period": period,
        "latest": {
            "date": latest["rate_date"],
            "rate": latest["usd_sell"],         # authoritative: ForexSelling
            "sell": latest["usd_sell"],
            "buy": latest["usd_buy"],           # secondary audit reference only
            "bulletin_no": latest["bulletin_no"],
            "change_pct": change,
            "prev_date": prev["rate_date"] if prev else None,
            "prev_rate": prev["usd_sell"] if prev else None,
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
            "low_1y": min((r["usd_sell"] for r in win), default=None),
            "high_1y": max((r["usd_sell"] for r in win), default=None),
        },
        "points": pts, "count": len(pts),
        "coverage": {"first": rows[0]["rate_date"], "last": latest["rate_date"],
                     "total": len(rows)},
        "caliber": "CBRT Döviz Satış / ForexSelling (USD 卖出价)",
        "official_page": C.CBRT_FX_OFFICIAL_PAGE,
    }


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


def history(code=None, limit=300):
    with db() as con:
        params, where = [], ""
        if code:
            f = _fund(con, code)
            if f:
                where, params = "WHERE s.fund_id=?", [f["id"]]
        snaps = [dict(r) for r in con.execute(
            "SELECT s.id,f.code AS fund_code,s.data_date,s.retrieved_at,s.source,s.origin,"
            "s.last_price,s.total_value,s.shares,s.investors,s.qc_flags "
            "FROM snapshots s JOIN funds f ON f.id=s.fund_id " + where +
            " ORDER BY s.data_date DESC,s.id DESC LIMIT ?", (*params, limit)
        )]
        navs = [dict(r) for r in con.execute(
            "SELECT n.id,f.code AS fund_code,n.nav_date,n.nav_value,n.source,n.origin "
            "FROM nav_history n JOIN funds f ON f.id=n.fund_id "
            + ("WHERE n.fund_id=? " if params else "") +
            "ORDER BY n.nav_date DESC LIMIT ?", (*params, limit)
        )]
        return {"snapshots": snaps, "nav": navs}


def recent_runs(limit=20):
    with db() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM update_runs ORDER BY rowid DESC LIMIT ?", (limit,)
        )]

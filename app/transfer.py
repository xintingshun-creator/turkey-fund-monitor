"""CSV / Excel import and export. Data and presentation stay fully separated.

V4.3:
- multi-fund filters (``codes=RAA,NGC``) on every dataset;
- business datasets are pivoted and human-readable (size / returns / investors);
- normal Excel/ZIP exports contain ONLY the six fund business datasets
  (internal audit tables remain in the database and API, never in the normal
  download);
- CSV import auto-detects fund code / data type / data date, validates every
  row, de-duplicates identical rows and appends corrections without touching
  any other date or fund.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

import config as C
from app.db import db, insert_allocations, insert_snapshot, utcnow_iso, write_field_meta
from app.store import effective, fx_history, list_funds, to_float

# V3.1: code / official registered name / management company / display alias and
# the four official entry points are exported as separate columns.
IDENTITY_COLUMNS = [
    "display_name", "official_name", "management_company", "manager_url",
    "fund_url", "tefas_url", "kap_url", "tefas_status",
]
CURRENT_COLUMNS = [
    "fund_code", "fund_name", "display_name", "official_name",
    "management_company", "display_order", "data_date", "source",
    "last_price", "shares", "total_value", "investors", "market_share",
    "category_degree", "daily_return", "monthly_return", "ytd_return",
    "yearly_return", "allocation",
] + IDENTITY_COLUMNS
SNAPSHOT_COLUMNS = [
    "fund_code", "data_date", "version", "record_type", "status", "is_current",
    "retrieved_at", "run_id", "source", "origin",
    "last_price", "shares", "total_value", "investors", "market_share",
    "category_degree", "daily_return", "monthly_return", "ytd_return",
    "yearly_return", "allocation", "qc_flags",
]
NAV_COLUMNS = ["fund_code", "nav_date", "nav_value", "source", "origin",
               "caliber", "retrieved_at"]
SIZE_COLUMNS = ["fund_code", "data_date", "total_value", "shares", "source",
                "source_label", "retrieved_at"]
RETURNS_COLUMNS = ["fund_code", "data_date", "daily_return", "monthly_return",
                   "ytd_return", "yearly_return", "source", "source_label",
                   "retrieved_at"]
INVESTORS_COLUMNS = ["fund_code", "data_date", "investors", "source",
                     "source_label", "retrieved_at"]
FX_COLUMNS = ["rate_date", "usd_try_buy", "usd_try_sell", "unit", "bulletin_no",
              "source", "source_url", "caliber", "retrieved_at"]
# Internal audit datasets (kept for the backend / archive API, never offered in
# the normal download selector).
META_COLUMNS = ["fund_code", "field_key", "source", "source_url",
                "source_label", "data_date", "retrieved_at", "status", "note"]
META_HISTORY_COLUMNS = [
    "fund_code", "field_key", "source", "source_url", "source_label",
    "data_date", "retrieved_at", "status", "note", "raw_value", "unit",
    "caliber", "prev_source", "prev_source_url", "prev_raw_value",
    "prev_status", "changed", "run_id", "recorded_at",
]
ARCHIVE_COLUMNS = [
    "fund_code", "field_key", "field_label", "raw_value", "normalized_value",
    "text_value", "unit", "data_date", "source", "source_label", "caliber",
    "retrieved_at", "version", "record_type", "is_current", "status",
    "changed", "supersedes_id", "origin", "run_id", "note", "qc_flags",
]
EVENT_COLUMNS = [
    "id", "run_id", "module", "fund_code", "attempt_at", "status", "data_date",
    "source", "source_url", "fields_collected", "fields_changed",
    "nav_points_added", "snapshot_id", "error", "message", "details",
]
RUN_COLUMNS = ["id", "started_at", "finished_at", "status", "trigger",
               "funds_ok", "funds_failed", "message", "details"]
UPDATE_RECORD_COLUMNS = [
    "record_kind", "run_id", "module", "fund_code", "attempt_at", "finished_at",
    "status", "data_date", "source", "fields_collected", "fields_changed",
    "nav_points_added", "error", "message", "details",
]

# The six user-facing fund business datasets, in display order.
BUSINESS_SHEETS = [
    ("current", "基金当前数据", CURRENT_COLUMNS, "01_current.csv"),
    ("snapshots", "完整历史快照", SNAPSHOT_COLUMNS, "02_snapshots_full.csv"),
    ("nav", "历史净值", NAV_COLUMNS, "03_nav_history.csv"),
    ("size", "历史规模", SIZE_COLUMNS, "04_size_history.csv"),
    ("returns", "收益率历史", RETURNS_COLUMNS, "05_returns_history.csv"),
    ("investors", "投资者人数", INVESTORS_COLUMNS, "06_investors_history.csv"),
]
BUSINESS_KEYS = [b[0] for b in BUSINESS_SHEETS]
FX_SHEET = ("fx", "汇率历史 (CBRT Buying)", FX_COLUMNS, "07_fx_history.csv")

ALIASES = {
    "fund_code": "fund_code", "code": "fund_code", "基金代码": "fund_code",
    "fund_name": "fund_name", "name": "fund_name", "基金名称": "fund_name",
    "display_name": "display_name", "展示简称": "display_name",
    "official_name": "official_name", "正式登记名称": "official_name",
    "management_company": "management_company", "管理公司": "management_company",
    "manager_url": "manager_url", "公司官网": "manager_url",
    "fund_url": "fund_url", "基金官网页面": "fund_url",
    "tefas_url": "tefas_url", "tefas链接": "tefas_url",
    "kap_url": "kap_url", "kap链接": "kap_url",
    "tefas_status": "tefas_status", "tefas状态": "tefas_status",
    "display_order": "display_order", "order": "display_order", "展示顺序": "display_order",
    "data_date": "data_date", "date": "data_date", "数据日期": "data_date",
    "基金数据日期": "data_date", "source": "source", "来源": "source",
    "last_price": "last_price", "单位净值": "last_price", "最新净值": "last_price",
    "shares": "shares", "基金份额": "shares", "total_value": "total_value",
    "基金总规模": "total_value", "基金总价值": "total_value",
    "investors": "investors", "投资者人数": "investors",
    "market_share": "market_share", "市场份额": "market_share",
    "category_degree": "category_degree", "类别排名": "category_degree",
    "daily_return": "daily_return", "日收益率": "daily_return",
    "monthly_return": "monthly_return", "月收益率": "monthly_return",
    "ytd_return": "ytd_return", "年初至今收益率": "ytd_return",
    "yearly_return": "yearly_return", "近一年收益率": "yearly_return",
    "allocation": "allocation", "资产配置": "allocation",
    "nav_date": "nav_date", "净值日期": "nav_date",
    "nav_value": "nav_value", "单位净值历史": "nav_value", "历史净值": "nav_value",
    "field_key": "field_key", "字段": "field_key",
    "field_label": "field_label",
    "normalized_value": "normalized_value", "value": "normalized_value",
    "数值": "normalized_value",
    "text_value": "text_value",
    "source_url": "source_url", "来源网址": "source_url",
    "source_label": "source_label", "官网原始标签": "source_label",
    "retrieved_at": "retrieved_at", "采集时间": "retrieved_at",
    "status": "status", "采集状态": "status",
    "note": "note", "备注": "note",
    "caliber": "caliber",
    "usd_try_buy": "usd_try_buy", "rate_date": "rate_date",
}


def _norm_codes(f):
    raw = f.get("codes")
    if raw is None:
        raw = f.get("code")
    if isinstance(raw, (list, tuple, set)):
        parts = list(raw)
    else:
        parts = str(raw or "").replace(";", ",").split(",")
    out = []
    for p in parts:
        c = str(p).strip().upper()
        if c and c not in out:
            out.append(c)
    return out


def _norm_filters(filters=None):
    f = filters or {}
    codes = _norm_codes(f)
    # Merge a separately supplied single `code` as well.
    single = str(f.get("code") or "").strip().upper()
    if single and single not in codes:
        codes.append(single)
    field = str(f.get("field") or "").strip() or None
    date_from = str(f.get("date_from") or "").strip()[:10] or None
    date_to = str(f.get("date_to") or "").strip()[:10] or None
    source = str(f.get("source") or "").strip() or None
    record_type = str(f.get("record_type") or "").strip() or None
    status = str(f.get("status") or "").strip() or None
    return {"codes": codes, "field": field, "date_from": date_from,
            "date_to": date_to, "source": source, "record_type": record_type,
            "status": status}


def _parse_datasets(raw):
    """Parse a comma-separated / list dataset selection into a clean list."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, (list, tuple, set)):
        parts = list(raw)
    else:
        parts = str(raw).replace(";", ",").split(",")
    out = []
    for p in parts:
        k = str(p).strip().lower()
        if not k:
            continue
        if k == "all":
            return list(BUSINESS_KEYS)
        if k in ("nav_history", "navhistory"):
            k = "nav"
        if k in ("sizes", "size_history"):
            k = "size"
        if k in ("returns_history", "return"):
            k = "returns"
        if k in ("investors_history", "investor"):
            k = "investors"
        if k in ("snapshot",):
            k = "snapshots"
        if k in DATASET_COLUMNS and k not in out:
            out.append(k)
    return out


def _in(column, codes):
    return column + " IN (" + ",".join(["?"] * len(codes)) + ")", list(codes)


def _archive_label(field_key):
    from app.archive import DEFAULT_LABELS
    return C.FIELD_LABELS.get(field_key) or DEFAULT_LABELS.get(field_key) or field_key


def _archive_rows(con, flt, field_keys=None):
    w, p = ["1=1"], []
    if flt["codes"]:
        clause, params = _in("h.fund_code", flt["codes"])
        w.append(clause); p.extend(params)
    if flt["field"]:
        w.append("h.field_key=?"); p.append(flt["field"])
    if field_keys:
        w.append("h.field_key IN (" + ",".join(["?"] * len(field_keys)) + ")")
        p.extend(field_keys)
    if flt["date_from"]:
        w.append("h.data_date>=?"); p.append(flt["date_from"])
    if flt["date_to"]:
        w.append("h.data_date<=?"); p.append(flt["date_to"])
    if flt["source"]:
        w.append("h.source LIKE ?"); p.append("%" + flt["source"] + "%")
    if flt["record_type"]:
        w.append("h.record_type=?"); p.append(flt["record_type"])
    if flt["status"]:
        w.append("h.status=?"); p.append(flt["status"])
    rows = [dict(r) for r in con.execute(
        "SELECT h.fund_code,h.field_key,h.raw_value,h.normalized_value,"
        "h.text_value,h.unit,h.data_date,h.source,h.source_label,h.caliber,"
        "h.retrieved_at,h.version,h.record_type,h.is_current,h.status,h.changed,"
        "h.supersedes_id,h.origin,h.run_id,h.note,h.qc_flags "
        "FROM history_archive h WHERE " + " AND ".join(w) +
        " ORDER BY h.fund_code, h.data_date, h.field_key, h.version, h.id", p)]
    for r in rows:
        r["field_label"] = _archive_label(r["field_key"])
    return rows


def _pivot_archive(con, flt, field_keys):
    """One clean row per fund + data_date from the CURRENT archive values.

    Corrections remain stored in history_archive (is_current=0), so the normal
    history view / export never shows duplicate dates for the same fund.
    """
    w, p = ["h.is_current=1"], []
    w.append("h.field_key IN (" + ",".join(["?"] * len(field_keys)) + ")")
    p.extend(field_keys)
    if flt["codes"]:
        clause, params = _in("h.fund_code", flt["codes"])
        w.append(clause); p.extend(params)
    if flt["field"]:
        w.append("h.field_key=?"); p.append(flt["field"])
    if flt["date_from"]:
        w.append("h.data_date>=?"); p.append(flt["date_from"])
    if flt["date_to"]:
        w.append("h.data_date<=?"); p.append(flt["date_to"])
    if flt["source"]:
        w.append("h.source LIKE ?"); p.append("%" + flt["source"] + "%")
    rows = [dict(r) for r in con.execute(
        "SELECT h.fund_code,h.field_key,h.normalized_value,h.text_value,"
        "h.data_date,h.source,h.source_label,h.retrieved_at,h.version,h.origin "
        "FROM history_archive h WHERE " + " AND ".join(w) +
        " ORDER BY h.fund_code,h.data_date,h.id", p)]
    grouped = {}
    for r in rows:
        key = (r["fund_code"], r["data_date"])
        grouped.setdefault(key, {})[r["field_key"]] = r
    out = []
    for (code, day), fields in grouped.items():
        row = {"fund_code": code, "data_date": day}
        first = None
        for fk in field_keys:
            item = fields.get(fk)
            if not item:
                continue
            if first is None:
                first = item
            if fk in ("category_degree",):
                row[fk] = item["text_value"]
            else:
                row[fk] = item["normalized_value"]
        if first is None:
            continue
        row["source"] = first["source"]
        row["source_label"] = first["source_label"]
        row["retrieved_at"] = max((x["retrieved_at"] or "") for x in fields.values()) or None
        out.append(row)
    out.sort(key=lambda r: (r["fund_code"], r["data_date"]))
    return out


def _datasets(filters=None):
    flt = _norm_filters(filters)
    with db() as con:
        current = []
        for f in list_funds(con, active_only=False):
            if flt["codes"] and f["code"] not in flt["codes"]:
                continue
            d, alloc, _, _ = effective(con, f)
            if not d:
                continue
            current.append({
                "fund_code": f["code"], "fund_name": f["name"],
                "display_order": f["display_order"], "data_date": d["data_date"],
                "source": d["source"],
                **{k: d[k] for k in C.NUMERIC_FIELDS},
                "category_degree": d["category_degree"],
                "allocation": json.dumps(alloc, ensure_ascii=False),
                **{k: f.get(k) for k in IDENTITY_COLUMNS},
            })

        w, p = ["1=1"], []
        if flt["codes"]:
            clause, params = _in("f.code", flt["codes"])
            w.append(clause); p.extend(params)
        if flt["date_from"]:
            w.append("s.data_date>=?"); p.append(flt["date_from"])
        if flt["date_to"]:
            w.append("s.data_date<=?"); p.append(flt["date_to"])
        if flt["source"]:
            w.append("s.source LIKE ?"); p.append("%" + flt["source"] + "%")
        if flt["record_type"] == "original":
            w.append("COALESCE(s.version,1)=1")
        elif flt["record_type"] == "correction":
            w.append("COALESCE(s.version,1)>1")
        if flt["status"] == "effective":
            w.append("COALESCE(s.is_current,1)=1")
        elif flt["status"] == "superseded":
            w.append("COALESCE(s.is_current,1)=0")
        snaps_raw = [dict(r) for r in con.execute(
            "SELECT s.id AS _sid,f.code AS fund_code,s.data_date,"
            "COALESCE(s.version,1) AS version,"
            "CASE WHEN COALESCE(s.version,1)>1 THEN 'correction' ELSE 'original' END AS record_type,"
            "CASE WHEN COALESCE(s.is_current,1)=1 THEN 'effective' ELSE 'superseded' END AS status,"
            "COALESCE(s.is_current,1) AS is_current,s.retrieved_at,s.run_id,"
            "s.source,s.origin,s.last_price,s.shares,s.total_value,s.investors,"
            "s.market_share,s.category_degree,s.daily_return,s.monthly_return,"
            "s.ytd_return,s.yearly_return,s.qc_flags "
            "FROM snapshots s JOIN funds f ON f.id=s.fund_id WHERE " +
            " AND ".join(w) + " ORDER BY f.code, s.data_date, s.id", p)]
        alloc_map = {}
        for a in con.execute(
            "SELECT snapshot_id,asset_class,percentage,color FROM allocations "
            "ORDER BY snapshot_id,sort_order,id"):
            alloc_map.setdefault(a["snapshot_id"], []).append(
                {"asset_class": a["asset_class"], "percentage": a["percentage"]})
        snaps = []
        for s in snaps_raw:
            sid = s.pop("_sid")
            s["allocation"] = json.dumps(alloc_map.get(sid, []), ensure_ascii=False)
            snaps.append(s)

        w, p = ["COALESCE(n.caliber,'unit_nav')='unit_nav'"], []
        if flt["codes"]:
            clause, params = _in("f.code", flt["codes"])
            w.append(clause); p.extend(params)
        if flt["date_from"]:
            w.append("n.nav_date>=?"); p.append(flt["date_from"])
        if flt["date_to"]:
            w.append("n.nav_date<=?"); p.append(flt["date_to"])
        if flt["source"]:
            w.append("n.source LIKE ?"); p.append("%" + flt["source"] + "%")
        navs = [dict(r) for r in con.execute(
            "SELECT f.code AS fund_code,n.nav_date,n.nav_value,n.source,n.origin,"
            "n.caliber,n.retrieved_at FROM nav_history n JOIN funds f ON f.id=n.fund_id "
            "WHERE " + " AND ".join(w) + " ORDER BY f.code,n.nav_date", p)]

        w, p = ["1=1"], []
        if flt["codes"]:
            clause, params = _in("f.code", flt["codes"])
            w.append(clause); p.extend(params)
        if flt["field"]:
            w.append("mh.field_key=?"); p.append(flt["field"])
        if flt["date_from"]:
            w.append("mh.data_date>=?"); p.append(flt["date_from"])
        if flt["date_to"]:
            w.append("mh.data_date<=?"); p.append(flt["date_to"])
        if flt["source"]:
            w.append("mh.source LIKE ?"); p.append("%" + flt["source"] + "%")
        metas = [dict(r) for r in con.execute(
            "SELECT COALESCE(mh.fund_code,f.code) AS fund_code,mh.field_key,"
            "mh.source,mh.source_url,mh.source_label,mh.data_date,mh.retrieved_at,"
            "mh.status,mh.note,mh.raw_value,mh.unit,mh.caliber,mh.prev_source,"
            "mh.prev_source_url,mh.prev_raw_value,mh.prev_status,mh.changed,"
            "mh.run_id,mh.recorded_at FROM field_meta_history mh "
            "LEFT JOIN funds f ON f.id=mh.fund_id WHERE " + " AND ".join(w) +
            " ORDER BY fund_code,mh.field_key,mh.recorded_at,mh.id", p)]

        w, p = ["1=1"], []
        if flt["codes"]:
            clause, params = _in("e.fund_code", flt["codes"])
            w.append(clause); p.extend(params)
        if flt["date_from"]:
            w.append("substr(e.attempt_at,1,10)>=?"); p.append(flt["date_from"])
        if flt["date_to"]:
            w.append("substr(e.attempt_at,1,10)<=?"); p.append(flt["date_to"])
        if flt["source"]:
            w.append("e.source LIKE ?"); p.append("%" + flt["source"] + "%")
        if flt["status"] in ("updated", "unchanged", "not_published", "failed",
                             "ok", "partial", "no_content"):
            w.append("e.status=?"); p.append(flt["status"])
        events = [dict(r) for r in con.execute(
            "SELECT e.id,e.run_id,e.module,e.fund_code,e.attempt_at,e.status,"
            "e.data_date,e.source,e.source_url,e.fields_collected,"
            "e.fields_changed,e.nav_points_added,e.snapshot_id,e.error,"
            "e.message,e.details FROM collection_events e WHERE " + " AND ".join(w) +
            " ORDER BY e.attempt_at, e.id", p)]

        w, p = ["1=1"], []
        if flt["date_from"]:
            w.append("substr(u.started_at,1,10)>=?"); p.append(flt["date_from"])
        if flt["date_to"]:
            w.append("substr(u.started_at,1,10)<=?"); p.append(flt["date_to"])
        runs = [dict(r) for r in con.execute(
            "SELECT u.id,u.started_at,u.finished_at,u.status,u.trigger,"
            "u.funds_ok,u.funds_failed,u.message,u.details FROM update_runs u "
            "WHERE " + " AND ".join(w) + " ORDER BY u.started_at, u.rowid", p)]

        archive = _archive_rows(con, flt)
        size = _pivot_archive(con, flt, ("total_value", "shares"))
        returns = _pivot_archive(con, flt, ("daily_return", "monthly_return",
                                            "ytd_return", "yearly_return"))
        investors = _pivot_archive(con, flt, ("investors",))

    fx_rows = fx_history(flt["date_from"], flt["date_to"]) if "fx" in DATASET_COLUMNS else []
    update_records = []
    for r in runs:
        update_records.append({
            "record_kind": "run", "run_id": r["id"], "module": "run",
            "fund_code": None, "attempt_at": r["started_at"],
            "finished_at": r["finished_at"], "status": r["status"],
            "data_date": None, "source": r["trigger"],
            "fields_collected": r["funds_ok"], "fields_changed": None,
            "nav_points_added": None, "error": None, "message": r["message"],
            "details": r["details"],
        })
    for e in events:
        update_records.append({
            "record_kind": "event", "run_id": e["run_id"], "module": e["module"],
            "fund_code": e["fund_code"], "attempt_at": e["attempt_at"],
            "finished_at": None, "status": e["status"], "data_date": e["data_date"],
            "source": e["source"], "fields_collected": e["fields_collected"],
            "fields_changed": e["fields_changed"],
            "nav_points_added": e["nav_points_added"], "error": e["error"],
            "message": e["message"], "details": e["details"],
        })
    update_records.sort(key=lambda x: (x["attempt_at"] or "", x["record_kind"]),
                        reverse=True)

    return {
        "current": current, "snapshots": snaps, "nav": navs, "size": size,
        "returns": returns, "investors": investors, "fx": fx_rows,
        "archive": archive, "fields": metas, "events": events, "runs": runs,
        "update_records": update_records,
    }


DATASET_COLUMNS = {
    "current": CURRENT_COLUMNS, "snapshots": SNAPSHOT_COLUMNS, "nav": NAV_COLUMNS,
    "size": SIZE_COLUMNS, "returns": RETURNS_COLUMNS,
    "investors": INVESTORS_COLUMNS, "fx": FX_COLUMNS,
    "archive": ARCHIVE_COLUMNS, "fields": META_HISTORY_COLUMNS,
    "events": EVENT_COLUMNS, "runs": RUN_COLUMNS,
    "update_records": UPDATE_RECORD_COLUMNS,
}


def _csv_text(rows, columns):
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return "\ufeff" + out.getvalue()


def export_csv(dataset="current", filters=None):
    data = _datasets(filters)
    if dataset not in DATASET_COLUMNS:
        raise ValueError("未知数据集：" + str(dataset) + "；可选：" +
                         ", ".join(DATASET_COLUMNS))
    return _csv_text(data[dataset], DATASET_COLUMNS[dataset])


def _selected_sheets(datasets=None):
    keys = _parse_datasets(datasets)
    if keys is None:
        keys = list(BUSINESS_KEYS)
    allowed = {b[0]: b for b in BUSINESS_SHEETS}
    allowed["fx"] = FX_SHEET
    out = []
    for k in keys:
        if k in allowed:
            out.append(allowed[k])
    return out or [allowed[k] for k in BUSINESS_KEYS]


def export_zip(filters=None, datasets=None):
    """Business datasets as separate CSV files inside one ZIP.

    Only the six fund business datasets (plus FX history when explicitly
    selected) are included; internal audit tables are never exported here.
    """
    import zipfile
    data = _datasets(filters)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for key, _title, columns, filename in _selected_sheets(datasets):
            zf.writestr(filename, _csv_text(data[key], columns).encode("utf-8"))
    return buf.getvalue()


def export_xlsx(filters=None, datasets=None):
    """Business history workbook — only the six fund data sheets.

    Sheets: 1 基金当前数据 · 2 完整历史快照 · 3 历史净值 · 4 历史规模 ·
    5 收益率历史 · 6 投资者人数 (+ 汇率历史 when explicitly selected).
    No internal audit/provenance/update-log sheets are included.
    Numeric cells are written as real numbers, never formatted strings.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError as exc:
        raise RuntimeError("导出 Excel 需要 openpyxl：pip install -r requirements.txt") from exc
    data = _datasets(filters)
    wb = Workbook()
    wb.remove(wb.active)
    for key, title, columns, _filename in _selected_sheets(datasets):
        ws = wb.create_sheet(title)
        ws.append(columns)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for r in data[key]:
            vals = []
            for c in columns:
                v = r.get(c)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    vals.append(v)
                elif v is None:
                    vals.append(None)
                else:
                    vals.append(str(v))
            ws.append(vals)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col in ws.columns:
            width = max(12, min(40, max(len(str(c.value or "")) for c in col) + 2))
            ws.column_dimensions[col[0].column_letter].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ import --
def _parse_upload(filename: str, raw: bytes):
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        ws = wb.active
        grid = list(ws.iter_rows(values_only=True))
        if not grid:
            return []
        header = [str(c or "").strip() for c in grid[0]]
        return [dict(zip(header, row)) for row in grid[1:] if any(v is not None for v in row)]
    text = raw.decode("utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(text)))


def _normalise(row):
    out = {}
    for k, v in row.items():
        if k is None:
            continue
        key = str(k).strip()
        out[ALIASES.get(key, ALIASES.get(key.lower(), key.lower()))] = v
    return out


def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def _valid_day(value, label="data_date"):
    s = str(value or "").strip()[:10]
    if not s:
        raise ValueError("缺少 " + label + "（日期），不得用导入日期代替")
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        raise ValueError(label + " 格式无效（需 YYYY-MM-DD）：" + repr(value))
    return s


def _detect_dataset(keys):
    keys = set(keys)
    if {"nav_date", "nav_value"} <= keys:
        return "nav"
    if "field_key" in keys and ({"normalized_value", "text_value", "raw_value"} & keys):
        return "archive"
    if "data_date" not in keys and "nav_date" not in keys:
        return None
    if "last_price" in keys:
        return "current"
    if ({"daily_return", "monthly_return", "ytd_return", "yearly_return"} & keys):
        return "returns"
    if "investors" in keys and not ({"total_value", "shares"} & keys):
        return "investors"
    if {"total_value", "shares"} & keys:
        return "size"
    if "data_date" in keys:
        return "current"
    return None


def _same_num(a, b):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        return abs(float(a) - float(b)) <= max(1e-9, abs(float(b)) * 1e-12)
    except (TypeError, ValueError):
        return str(a) == str(b)


def _same_text(a, b):
    return ("" if a is None else str(a)) == ("" if b is None else str(b))


def _archive_current(con, fund_id, field_key, day):
    return con.execute(
        "SELECT * FROM history_archive WHERE fund_id=? AND field_key=? "
        "AND data_date=? AND is_current=1 ORDER BY version DESC,id DESC LIMIT 1",
        (fund_id, field_key, day)).fetchone()


def import_file(filename: str, raw: bytes, dataset: str = "auto") -> dict:
    """Import CSV/XLSX history rows with validation, de-duplication and audit.

    Never touches rows for other funds or other dates. Identical rows are
    skipped as duplicates; a changed value for the same fund+date is appended
    as a new version (old version stays in history_archive).
    """
    rows = _parse_upload(filename, raw)
    if not rows:
        return {"dataset": dataset, "total": 0, "imported": 0, "updated": 0,
                "duplicates": 0, "failed": 0, "skipped": 0,
                "errors": ["文件为空或无法解析"], "details": []}

    norm_rows = [_normalise(r) for r in rows]
    first_keys = set(norm_rows[0].keys()) if norm_rows else set()
    ds = (dataset or "auto").strip().lower()
    if ds in ("", "auto", "detect"):
        ds = _detect_dataset(first_keys)
    elif ds == "snapshots":
        ds = "current"
    if ds not in ("current", "nav", "size", "returns", "investors", "archive", "fields"):
        return {"dataset": ds, "total": len(rows), "imported": 0, "updated": 0,
                "duplicates": 0, "failed": len(rows), "skipped": len(rows),
                "errors": ["无法识别数据类型：请提供基金代码、日期及数据类型字段"
                           "（Current / Snapshots / NAV / Size / Returns / Investors）"],
                "details": []}

    imported = updated = duplicates = failed = 0
    errors, details = [], []

    def note(idx, code, day, status, message):
        if len(details) < 300:
            details.append({"row": idx, "fund_code": code, "data_date": day,
                            "status": status, "message": message})

    with db() as con:
        for idx, r in enumerate(norm_rows, start=2):
            code = str(r.get("fund_code") or "").strip().upper()
            day = None
            try:
                if not code:
                    raise ValueError("缺少基金代码 fund_code")
                fund = con.execute("SELECT * FROM funds WHERE code=?", (code,)).fetchone()
                if not fund:
                    raise ValueError("未知基金代码 " + repr(code))
                fund = dict(fund)
                now = utcnow_iso()

                if ds == "fields":
                    key = str(r.get("field_key") or "").strip()
                    if not key or key not in (C.ALL_DATA_FIELDS + ["nav"]):
                        raise ValueError("field_key 缺失或不是可识别字段")
                    write_field_meta(con, fund["id"], {
                        key: {
                            "source": str(r.get("source") or "import").strip(),
                            "source_url": str(r.get("source_url") or "").strip(),
                            "source_label": str(r.get("source_label") or "").strip(),
                            "data_date": str(r.get("data_date") or "").strip()[:10] or None,
                            "status": str(r.get("status") or "import").strip(),
                            "note": str(r.get("note") or "").strip(),
                        }
                    }, now)
                    imported += 1
                    note(idx, code, r.get("data_date"), "imported", "来源记录已写入")
                    continue

                if ds == "nav":
                    day = _valid_day(r.get("nav_date") or r.get("data_date"), "nav_date")
                    raw_val = r.get("nav_value")
                    val = to_float(raw_val)
                    if val is None or val <= 0:
                        raise ValueError("nav_value 缺失或无效：" + repr(raw_val))
                    src = str(r.get("source") or "import").strip() or "import"
                    low = src.lower()
                    # Guard against cross-fund confusion: a manager-specific
                    # source label may only be imported for that manager's own
                    # fund(s). TEFAS is a shared official source for all funds.
                    mgr_hints = {
                        "RAA": ("rota",), "NGC": ("anatolia",),
                        "BRE": ("atlas",), "SSR": ("astra", "qinvest"),
                        "GF2": ("one portf",), "YG7": ("24 portf",),
                        "NH2": ("neo portf",), "FT1": ("ft portf",),
                        "NUZ": ("ft portf",),
                    }
                    own = mgr_hints.get(code, ())
                    for other, hints in mgr_hints.items():
                        if other == code:
                            continue
                        if any(h in low for h in hints) and not any(h in low for h in own):
                            raise ValueError(
                                "source 为 " + src + " 的历史净值不能归属 " + code +
                                "（该来源属于 " + other + "）")
                    existing = con.execute(
                        "SELECT * FROM nav_history WHERE fund_id=? AND nav_date=?",
                        (fund["id"], day)).fetchone()
                    if existing:
                        if _same_num(existing["nav_value"], val):
                            duplicates += 1
                            note(idx, code, day, "duplicate",
                                 "同日同值已存在，跳过重复导入")
                            continue
                        con.execute(
                            "UPDATE nav_history SET nav_value=?,source=?,origin=?,"
                            "retrieved_at=? WHERE id=?",
                            (val, src, "import", now, existing["id"]))
                        from app.archive import archive_nav_point
                        archive_nav_point(
                            con, fund, nav_date=day, nav_value=val, source=src,
                            retrieved_at=now, origin="import", caliber="unit_nav",
                            raw_value=str(raw_val))
                        updated += 1
                        note(idx, code, day, "updated", "同日净值已更新并保留旧版本")
                        continue
                    con.execute(
                        "INSERT INTO nav_history(fund_id,nav_date,nav_value,source,"
                        "origin,caliber,retrieved_at) VALUES(?,?,?,?,?,?,?)",
                        (fund["id"], day, val, src, "import", "unit_nav", now))
                    from app.archive import archive_nav_point
                    archive_nav_point(
                        con, fund, nav_date=day, nav_value=val, source=src,
                        retrieved_at=now, origin="import", caliber="unit_nav",
                        raw_value=str(raw_val))
                    imported += 1
                    note(idx, code, day, "imported", "历史净值已导入")
                    continue

                if ds == "archive":
                    day = _valid_day(r.get("data_date") or r.get("nav_date"), "data_date")
                    key = str(r.get("field_key") or "").strip()
                    if not key or key not in C.ALL_DATA_FIELDS:
                        raise ValueError("field_key 缺失或不是可识别字段：" + repr(key))
                    if key == "data_date":
                        raise ValueError("field_key=data_date 无需单独导入")
                    raw_v = r.get("normalized_value")
                    if _blank(raw_v):
                        raw_v = r.get("raw_value")
                    if _blank(raw_v):
                        raw_v = r.get("text_value")
                    if _blank(raw_v):
                        raise ValueError("字段 " + key + " 缺少数值")
                    is_text = key in ("category_degree",)
                    if is_text:
                        val = str(raw_v).strip()
                        norm = None
                    else:
                        norm = to_float(raw_v)
                        if norm is None:
                            raise ValueError("字段 " + key + " 不是有效数字：" + repr(raw_v))
                        val = norm
                    prev = _archive_current(con, fund["id"], key, day)
                    if prev and (_same_text(prev["text_value"], val) if is_text
                                 else _same_num(prev["normalized_value"], norm)):
                        duplicates += 1
                        note(idx, code, day, "duplicate",
                             "字段 " + key + " 同日同值已存在，跳过")
                        continue
                    from app.archive import record_field
                    record_field(
                        con, fund_id=fund["id"], fund_code=fund["code"],
                        field_key=key, normalized_value=norm,
                        text_value=val if is_text else None,
                        raw_value=str(raw_v), unit=r.get("unit"),
                        data_date=day,
                        source=str(r.get("source") or "import").strip() or "import",
                        source_label=(str(r.get("source_label") or "").strip() or None),
                        caliber=(str(r.get("caliber") or "").strip() or None),
                        retrieved_at=now, origin="import", recheck=False,
                        note="文件导入")
                    if prev:
                        updated += 1
                        note(idx, code, day, "updated", "字段 " + key + " 已更新并保留旧版本")
                    else:
                        imported += 1
                        note(idx, code, day, "imported", "字段 " + key + " 已导入")
                    continue

                # ---- size / returns / investors / current(snapshot) ----
                if ds == "size":
                    fields = ("total_value", "shares")
                elif ds == "returns":
                    fields = ("daily_return", "monthly_return", "ytd_return",
                              "yearly_return")
                elif ds == "investors":
                    fields = ("investors",)
                else:
                    fields = tuple(C.NUMERIC_FIELDS) + ("category_degree",)

                day = _valid_day(r.get("data_date"), "data_date")

                if ds in ("size", "returns", "investors"):
                    provided = {}
                    for k in fields:
                        if k not in r or _blank(r[k]):
                            continue
                        v = to_float(r[k])
                        if v is None:
                            raise ValueError("字段 " + k + " 不是有效数字：" + repr(r[k]))
                        provided[k] = v
                    if not provided:
                        raise ValueError("该行没有可导入的 " + ds + " 字段")
                    any_imported = any_updated = False
                    for k, v in provided.items():
                        prev = _archive_current(con, fund["id"], k, day)
                        if prev and _same_num(prev["normalized_value"], v):
                            continue
                        from app.archive import record_field
                        record_field(
                            con, fund_id=fund["id"], fund_code=fund["code"],
                            field_key=k, normalized_value=v, text_value=None,
                            raw_value=str(r.get(k)), unit=None, data_date=day,
                            source=str(r.get("source") or "import").strip() or "import",
                            source_label=(str(r.get("source_label") or "").strip() or None),
                            retrieved_at=now, origin="import", recheck=False,
                            note="文件导入")
                        if prev:
                            any_updated = True
                        else:
                            any_imported = True
                    if any_imported:
                        imported += 1
                    if any_updated:
                        updated += 1
                    if not any_imported and not any_updated:
                        duplicates += 1
                        note(idx, code, day, "duplicate",
                             "同日同值已存在，跳过重复导入")
                    else:
                        note(idx, code, day,
                             "updated" if any_updated and not any_imported else "imported",
                             "已写入 " + ", ".join(sorted(provided)))
                    continue

                # current / snapshots
                values = {}
                for k in C.NUMERIC_FIELDS:
                    if k not in r or _blank(r[k]):
                        continue
                    v = to_float(r[k])
                    if v is None:
                        raise ValueError("字段 " + k + " 不是有效数字：" + repr(r[k]))
                    values[k] = v
                for k in ("category_degree",):
                    if k in r and not _blank(r[k]):
                        values[k] = str(r[k]).strip()
                if not values:
                    raise ValueError("缺少可导入的数据字段（如 last_price / total_value）")
                values["data_date"] = day
                alloc = None
                if not _blank(r.get("allocation")):
                    try:
                        parsed = json.loads(str(r["allocation"]))
                        alloc = [{"asset_class": a["asset_class"],
                                  "percentage": float(a["percentage"]),
                                  "color": a.get("color") or C.ASSET_COLORS.get(
                                      a["asset_class"], C.FALLBACK_COLORS[0])}
                                 for a in parsed]
                    except Exception as exc:          # noqa: BLE001
                        raise ValueError("allocation 格式无效：" + str(exc))

                existing = con.execute(
                    "SELECT * FROM snapshots WHERE fund_id=? AND data_date=? "
                    "AND COALESCE(is_current,1)=1 ORDER BY version DESC,id DESC LIMIT 1",
                    (fund["id"], day)).fetchone()
                if existing:
                    same = True
                    for k, v in values.items():
                        if k == "data_date":
                            continue
                        if k == "category_degree":
                            if not _same_text(existing[k], v):
                                same = False
                        elif not _same_num(existing[k], v):
                            same = False
                    if same and alloc is None:
                        duplicates += 1
                        note(idx, code, day, "duplicate",
                             "同基金同日同值已存在，跳过重复导入")
                        continue
                    merged = {k: existing[k] for k in C.NUMERIC_FIELDS}
                    merged["category_degree"] = existing["category_degree"]
                    merged.update(values)
                    sid = insert_snapshot(
                        con, fund["id"], merged, data_date=day,
                        source=str(r.get("source") or "import").strip() or "import",
                        origin="import", retrieved_at=now)
                    if alloc is not None:
                        insert_allocations(con, sid, alloc)
                    from app.archive import archive_snapshot
                    archive_snapshot(
                        con, fund, merged, {}, alloc or [], data_date=day,
                        source=str(r.get("source") or "import").strip() or "import",
                        retrieved_at=now, origin="import", recheck=False)
                    updated += 1
                    note(idx, code, day, "updated",
                         "同基金同日数据已更新为修正版本，旧版本保留")
                    continue

                src = str(r.get("source") or "import").strip() or "import"
                sid = insert_snapshot(
                    con, fund["id"], values, data_date=day, source=src,
                    origin="import", retrieved_at=now)
                if alloc:
                    insert_allocations(con, sid, alloc)
                from app.archive import archive_snapshot
                archive_snapshot(
                    con, fund, values, {}, alloc or [], data_date=day,
                    source=src, retrieved_at=now, origin="import", recheck=False)
                imported += 1
                note(idx, code, day, "imported", "基金快照已导入")
            except Exception as exc:                 # noqa: BLE001
                failed += 1
                message = f"第 {idx} 行：{exc}"
                if len(errors) < 100:
                    errors.append(message)
                note(idx, code or "—", day or "—", "failed", str(exc))

    skipped = duplicates + failed
    return {"dataset": ds, "total": len(rows), "imported": imported,
            "updated": updated, "duplicates": duplicates, "failed": failed,
            "skipped": skipped, "errors": errors[:100], "details": details}

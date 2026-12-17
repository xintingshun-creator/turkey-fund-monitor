"""CSV / Excel import and export. Data and presentation stay fully separated."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

import config as C
from app.db import db, insert_allocations, insert_snapshot, utcnow_iso, write_field_meta
from app.store import effective, list_funds, to_float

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
    "source_url": "source_url", "来源网址": "source_url",
    "source_label": "source_label", "官网原始标签": "source_label",
    "retrieved_at": "retrieved_at", "采集时间": "retrieved_at",
    "status": "status", "采集状态": "status",
    "note": "note", "备注": "note",
}


def _norm_filters(filters=None):
    f = filters or {}
    code = str(f.get("code") or "").strip().upper() or None
    field = str(f.get("field") or "").strip() or None
    date_from = str(f.get("date_from") or "").strip()[:10] or None
    date_to = str(f.get("date_to") or "").strip()[:10] or None
    source = str(f.get("source") or "").strip() or None
    record_type = str(f.get("record_type") or "").strip() or None
    status = str(f.get("status") or "").strip() or None
    return {"code": code, "field": field, "date_from": date_from,
            "date_to": date_to, "source": source, "record_type": record_type,
            "status": status}


def _archive_label(field_key):
    from app.archive import DEFAULT_LABELS
    return C.FIELD_LABELS.get(field_key) or DEFAULT_LABELS.get(field_key) or field_key


def _archive_rows(con, flt, field_keys=None):
    w, p = ["1=1"], []
    if flt["code"]:
        w.append("h.fund_code=?"); p.append(flt["code"])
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
        " ORDER BY h.fund_code, h.field_key, h.data_date, h.version, h.id", p)]
    for r in rows:
        r["field_label"] = _archive_label(r["field_key"])
    return rows


def _datasets(filters=None):
    flt = _norm_filters(filters)
    with db() as con:
        current = []
        for f in list_funds(con, active_only=False):
            if flt["code"] and f["code"] != flt["code"]:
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
        if flt["code"]:
            w.append("f.code=?"); p.append(flt["code"])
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
            " AND ".join(w) + " ORDER BY s.data_date, s.id", p)]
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

        w, p = ["1=1"], []
        if flt["code"]:
            w.append("f.code=?"); p.append(flt["code"])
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
        if flt["code"]:
            w.append("f.code=?"); p.append(flt["code"])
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
        if flt["code"]:
            w.append("e.fund_code=?"); p.append(flt["code"])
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
        size = _archive_rows(con, flt, ("total_value", "shares"))
        returns = _archive_rows(con, flt, ("daily_return", "monthly_return",
                                           "ytd_return", "yearly_return"))
        investors = _archive_rows(con, flt, ("investors",))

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
        "current": current, "snapshots": snaps, "nav": navs, "archive": archive,
        "size": size, "returns": returns, "investors": investors,
        "fields": metas, "events": events, "runs": runs,
        "update_records": update_records,
    }


DATASET_COLUMNS = {
    "current": CURRENT_COLUMNS, "snapshots": SNAPSHOT_COLUMNS, "nav": NAV_COLUMNS,
    "archive": ARCHIVE_COLUMNS, "size": ARCHIVE_COLUMNS,
    "returns": ARCHIVE_COLUMNS, "investors": ARCHIVE_COLUMNS,
    "fields": META_HISTORY_COLUMNS, "events": EVENT_COLUMNS, "runs": RUN_COLUMNS,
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


def export_zip(filters=None):
    """All datasets as separate CSV files inside one ZIP (complete archive)."""
    import zipfile
    data = _datasets(filters)
    order = [
        ("01_current.csv", "current"),
        ("02_nav_history.csv", "nav"),
        ("03_size_history.csv", "size"),
        ("04_returns_history.csv", "returns"),
        ("05_investors_history.csv", "investors"),
        ("06_snapshots_full.csv", "snapshots"),
        ("07_field_provenance.csv", "fields"),
        ("08_update_runs.csv", "update_records"),
        ("09_collection_events.csv", "events"),
        ("10_field_archive.csv", "archive"),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, key in order:
            zf.writestr(name, export_csv(key, filters).encode("utf-8"))
    return buf.getvalue()


def export_xlsx(filters=None):
    """Complete historical archive workbook — exactly 8 worksheets.

    1 基金当前数据 · 2 历史净值 · 3 历史规模 · 4 收益率历史 ·
    5 投资者人数 · 6 完整历史快照 · 7 字段来源记录 · 8 数据更新记录
    Defaults to ALL history (no date limit); user filters are applied when given.
    Numeric cells are written as real numbers, never formatted strings.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError as exc:
        raise RuntimeError("导出 Excel 需要 openpyxl：pip install -r requirements.txt") from exc
    data = _datasets(filters)
    wb = Workbook()
    sheets = [
        ("基金当前数据", CURRENT_COLUMNS, data["current"]),
        ("历史净值", NAV_COLUMNS, data["nav"]),
        ("历史规模", ARCHIVE_COLUMNS, data["size"]),
        ("收益率历史", ARCHIVE_COLUMNS, data["returns"]),
        ("投资者人数", ARCHIVE_COLUMNS, data["investors"]),
        ("完整历史快照", SNAPSHOT_COLUMNS, data["snapshots"]),
        ("字段来源记录", META_HISTORY_COLUMNS, data["fields"]),
        ("数据更新记录", UPDATE_RECORD_COLUMNS, data["update_records"]),
    ]
    wb.remove(wb.active)
    for title, columns, rows in sheets:
        ws = wb.create_sheet(title)
        ws.append(columns)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for r in rows:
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


def import_file(filename: str, raw: bytes, dataset: str = "current") -> dict:
    rows = _parse_upload(filename, raw)
    if not rows:
        return {"imported": 0, "skipped": 0, "errors": ["文件为空或无法解析"]}
    if dataset not in ("current", "nav", "fields"):
        return {"imported": 0, "skipped": 0, "errors": ["不支持的数据集：" + dataset]}

    imported, skipped, errors = 0, 0, []
    with db() as con:
        for idx, raw_row in enumerate(rows, start=2):
            r = _normalise(raw_row)
            code = str(r.get("fund_code") or "").strip().upper()
            fund = con.execute("SELECT * FROM funds WHERE code=?", (code,)).fetchone()
            if not fund:
                skipped += 1
                errors.append(f"第 {idx} 行：未知基金代码 {code!r}")
                continue
            try:
                if dataset == "fields":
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
                    }, utcnow_iso())
                    imported += 1
                    continue

                if dataset == "nav":
                    day = str(r.get("nav_date") or "").strip()[:10]
                    val = to_float(r.get("nav_value"))
                    if not day or val is None:
                        raise ValueError("nav_date / nav_value 缺失")
                    datetime.strptime(day, "%Y-%m-%d")
                    src = str(r.get("source") or "import").strip()
                    low = src.lower()
                    fund_nav_source = (fund["nav_source"] or "").lower()
                    if "rota" in low and fund_nav_source != "rota":
                        raise ValueError(
                            "source 为 Rota Portfoy 的历史净值只能归属 RAA，"
                            "不得挂到其他基金名下")
                    if "tefas" in low and fund_nav_source != "tefas":
                        raise ValueError(
                            "source 为 TEFAS 的历史净值不得归属 RAA；"
                            "RAA 历史净值按 Rota 官网单独记录")
                    cur = con.execute(
                        "INSERT OR IGNORE INTO nav_history(fund_id,nav_date,nav_value,"
                        "source,origin,retrieved_at) VALUES(?,?,?,?,?,?)",
                        (fund["id"], day, val, src, "import", utcnow_iso()),
                    )
                    imported += cur.rowcount
                    if cur.rowcount == 0:
                        skipped += 1
                    continue

                values = {}
                for key in C.NUMERIC_FIELDS + C.TEXT_FIELDS:
                    if key in r:
                        values[key] = to_float(r[key]) if key in C.NUMERIC_FIELDS else (
                            str(r[key]).strip() or None)
                # Identity columns in the editable workbook are real edits, not
                # metadata: keep them in sync so a user can rename / reorder a
                # fund straight from Excel without opening the admin form.
                now = utcnow_iso()
                new_name = str(r.get("fund_name") or "").strip()
                if new_name:
                    con.execute("UPDATE funds SET name=?,updated_at=? WHERE id=?",
                                (new_name, now, fund["id"]))
                # A short display alias never overwrites the registered name.
                for col in IDENTITY_COLUMNS:
                    if col not in r or r[col] is None:
                        continue
                    text = str(r[col]).strip()
                    if not text:
                        continue
                    con.execute(f"UPDATE funds SET {col}=?,updated_at=? WHERE id=?",
                                (text, now, fund["id"]))
                if str(r.get("official_name") or "").strip():
                    con.execute("UPDATE funds SET name=?,updated_at=? WHERE id=?",
                                (str(r["official_name"]).strip(), now, fund["id"]))
                new_order = to_float(r.get("display_order"))
                if new_order is not None:
                    con.execute("UPDATE funds SET display_order=?,updated_at=? WHERE id=?",
                                (int(new_order), now, fund["id"]))

                day = str(r.get("data_date") or "").strip()[:10]
                if not day:
                    # Never substitute the import date for the fund's valuation
                    # date: that would mislabel the age of the data.
                    raise ValueError(
                        "缺少 data_date（基金估值日期），不得用导入日期代替；"
                        "请在文件中明确填写 YYYY-MM-DD")
                datetime.strptime(day, "%Y-%m-%d")
                alloc = []
                if r.get("allocation"):
                    parsed = json.loads(str(r["allocation"]))
                    alloc = [{"asset_class": a["asset_class"],
                              "percentage": float(a["percentage"]),
                              "color": a.get("color") or C.ASSET_COLORS.get(
                                  a["asset_class"], C.FALLBACK_COLORS[0])}
                             for a in parsed]
                sid = insert_snapshot(
                    con, fund["id"], values, data_date=day,
                    source=str(r.get("source") or "import"), origin="import",
                    retrieved_at=utcnow_iso(),
                )
                insert_allocations(con, sid, alloc)
                from app.archive import archive_snapshot
                archive_snapshot(
                    con, fund, values, {}, alloc, data_date=day,
                    source=str(r.get("source") or "import"),
                    retrieved_at=utcnow_iso(), origin="import", recheck=False,
                )
                imported += 1
            except Exception as exc:                 # noqa: BLE001
                skipped += 1
                errors.append(f"第 {idx} 行：{type(exc).__name__}: {exc}")
    return {"imported": imported, "skipped": skipped, "errors": errors[:25]}

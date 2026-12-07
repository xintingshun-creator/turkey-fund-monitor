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
    "fund_code", "data_date", "retrieved_at", "source", "origin",
    "last_price", "shares", "total_value", "investors", "market_share",
    "category_degree", "daily_return", "monthly_return", "ytd_return",
    "yearly_return", "qc_flags",
]
NAV_COLUMNS = ["fund_code", "nav_date", "nav_value", "source", "origin"]
META_COLUMNS = ["fund_code", "field_key", "source", "source_url",
                "source_label", "data_date", "retrieved_at", "status", "note"]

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


def _datasets():
    with db() as con:
        current = []
        for f in list_funds(con, active_only=False):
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
        snaps = [dict(r) for r in con.execute(
            "SELECT f.code AS fund_code,s.data_date,s.retrieved_at,s.source,s.origin,"
            "s.last_price,s.shares,s.total_value,s.investors,s.market_share,"
            "s.category_degree,s.daily_return,s.monthly_return,s.ytd_return,"
            "s.yearly_return,s.qc_flags FROM snapshots s JOIN funds f ON f.id=s.fund_id "
            "ORDER BY s.data_date DESC,s.id DESC"
        )]
        navs = [dict(r) for r in con.execute(
            "SELECT f.code AS fund_code,n.nav_date,n.nav_value,n.source,n.origin "
            "FROM nav_history n JOIN funds f ON f.id=n.fund_id ORDER BY n.nav_date DESC"
        )]
        metas = [dict(r) for r in con.execute(
            "SELECT f.code AS fund_code,m.field_key,m.source,m.source_url,"
            "m.source_label,m.data_date,m.retrieved_at,m.status,m.note "
            "FROM field_meta m JOIN funds f ON f.id=m.fund_id "
            "ORDER BY f.display_order,m.field_key"
        )]
    return {"current": current, "snapshots": snaps, "nav": navs, "fields": metas}


def _csv_text(rows, columns):
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return "\ufeff" + out.getvalue()


def export_csv(dataset="current"):
    data = _datasets()
    key = dataset if dataset in data else "current"
    columns = {"current": CURRENT_COLUMNS, "snapshots": SNAPSHOT_COLUMNS,
               "nav": NAV_COLUMNS, "fields": META_COLUMNS}[key]
    return _csv_text(data[key], columns)


def export_xlsx():
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError as exc:
        raise RuntimeError("导出 Excel 需要 openpyxl：pip install -r requirements.txt") from exc
    data = _datasets()
    wb = Workbook()
    sheets = [
        ("当前数据", CURRENT_COLUMNS, data["current"]),
        ("历史快照", SNAPSHOT_COLUMNS, data["snapshots"]),
        ("历史净值", NAV_COLUMNS, data["nav"]),
        ("字段来源", META_COLUMNS, data["fields"]),
    ]
    wb.remove(wb.active)
    for title, columns, rows in sheets:
        ws = wb.create_sheet(title)
        ws.append(columns)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for r in rows:
            ws.append([r.get(c) for c in columns])
        ws.freeze_panes = "A2"
        for col in ws.columns:
            width = max(12, min(38, max(len(str(c.value or "")) for c in col) + 2))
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
                imported += 1
            except Exception as exc:                 # noqa: BLE001
                skipped += 1
                errors.append(f"第 {idx} 行：{type(exc).__name__}: {exc}")
    return {"imported": imported, "skipped": skipped, "errors": errors[:25]}

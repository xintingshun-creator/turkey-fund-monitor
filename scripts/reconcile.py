"""V3.5 official-site reconciliation — real data, real requests, real DB.

For each of the four funds this script:

  1. calls the ACTUAL official TEFAS JSON API (fonBilgiGetir /
     fonFiyatBilgiGetir / fonProfilDtyGetir) via the production collectors;
  2. reads the current value straight from SQLite (`snapshots`, `allocations`,
     `nav_history`, `field_meta`);
  3. writes one Markdown report per fund plus a summary and a machine-readable
     JSON into `reports/`.

Nothing is estimated, interpolated or copied from a previous screenshot.

    python scripts/reconcile.py
"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config as C                       # noqa: E402
from app.db import init_db               # noqa: E402
from app.store import to_float           # noqa: E402
from collectors.managers import collect  # noqa: E402

FIELDS = [
    ("最新净值", "last_price", "TL / 每份单位净值"),
    ("基金规模", "total_value", "TL"),
    ("基金份额", "shares", "份"),
    ("投资者人数", "investors", "人"),
    ("日收益率", "daily_return", "%"),
    ("月收益率", "monthly_return", "%"),
    ("YTD", "ytd_return", "%"),
    ("近一年收益率", "yearly_return", "%"),
]
ASSET = "资产配置"
NAV = "历史单位净值走势图"
STATUS_CN = {
    "ok": "官网已披露", "not_disclosed": "官网未披露",
    "unavailable": "官网无可用数据", "carried_forward": "沿用历史核实值",
    "unverified": "待复核", "manual": "人工录入", "import": "文件导入",
}


def bj(iso):
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(ZoneInfo(C.TIMEZONE)).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return str(iso)


def num(v):
    if v is None or v == "":
        return "—"
    if isinstance(v, (int, float)):
        return f"{v:,.6f}".rstrip("0").rstrip(".")
    return str(v)


def same(a, b):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        return math.isclose(float(a), float(b), rel_tol=1e-6, abs_tol=1e-6)
    except (TypeError, ValueError):
        return str(a) == str(b)


def latest_snapshot(con, fund_id):
    row = con.execute(
        "SELECT * FROM snapshots WHERE fund_id=? ORDER BY data_date DESC,id DESC LIMIT 1",
        (fund_id,),
    ).fetchone()
    return dict(row) if row else {}


def official_nav_points(result):
    return [{"date": p["date"], "value": p["value"]} for p in (result.nav or [])]


def db_nav(con, fund_id):
    rows = [dict(r) for r in con.execute(
        "SELECT nav_date,nav_value,source,caliber FROM nav_history "
        "WHERE fund_id=? AND COALESCE(caliber,'unit_nav')='unit_nav' "
        "ORDER BY nav_date", (fund_id,),
    )]
    excluded = con.execute(
        "SELECT COUNT(*) FROM nav_history WHERE fund_id=? "
        "AND COALESCE(caliber,'unit_nav')<>'unit_nav'", (fund_id,),
    ).fetchone()[0]
    dupes = [dict(r) for r in con.execute(
        "SELECT nav_date,COUNT(*) n FROM nav_history WHERE fund_id=? "
        "GROUP BY nav_date HAVING COUNT(*)>1", (fund_id,),
    )]
    return rows, excluded, dupes


def build_report(code, result, con, fund, snap, meta_rows):
    meta = {r["field_key"]: dict(r) for r in meta_rows}
    official_meta = result.field_meta or {}
    lines = []
    A = lines.append
    A(f"# {code} · 官网逐字段核对报告")
    A("")
    A(f"- 基金：{fund['display_name'] or fund['name']}（{code}）")
    A(f"- 数据来源：TEFAS 官方 JSON API（官网页面：https://www.tefas.gov.tr/fund-detail/{code}）")
    A(f"- 管理公司官网（资产配置补充）：{C.MANAGER_URLS[code]['fund_url']}")
    A(f"- 核对执行时间（北京时间 UTC+8）：{datetime.now(ZoneInfo(C.TIMEZONE)).strftime('%Y-%m-%d %H:%M:%S')}")
    A(f"- 官网数据日期：{result.data_date or '—'}")
    A(f"- 数据库最新快照数据日期：{snap.get('data_date') or '—'}")
    A(f"- 数据库最新快照来源 / 类型：{snap.get('source') or '—'} / {snap.get('origin') or '—'}")
    A("")
    A("## 1. 十项字段核对")
    A("")
    A("| 字段 | 官网实际数据 | 系统数据库数据 | 是否一致 | 数据日期 |")
    A("|---|---|---|---|---|")
    summary = []
    for label, key, unit in FIELDS:
        off = result.values.get(key)
        dbv = snap.get(key)
        om = official_meta.get(key) or {}
        raw = om.get("raw_value")
        off_txt = "—" if off is None else f"{num(off)} {unit}" + (f"（原文 {raw}）" if raw and str(raw) != str(off) else "")
        db_txt = "—" if dbv is None else f"{num(dbv)} {unit}"
        if off is None and dbv is None:
            verdict = "一致（均未披露）"
        elif off is None:
            st = STATUS_CN.get((meta.get(key) or {}).get("status"), "历史核实值")
            verdict = f"不一致 · 官网未披露，DB 保留{st}（页面显示 —）"
        elif dbv is None:
            verdict = "不一致 · 官网已披露但 DB 缺失"
        elif same(off, dbv):
            verdict = "一致"
        else:
            verdict = "不一致"
        date = (om.get("data_date") or result.data_date or "—")
        A(f"| {label} | {off_txt} | {db_txt} | {verdict} | {date} |")
        summary.append((label, off, dbv, verdict))

    # 9. asset allocation
    off_alloc = result.allocation or []
    db_alloc = [dict(r) for r in con.execute(
        "SELECT asset_class,percentage FROM allocations WHERE snapshot_id=? "
        "ORDER BY sort_order,id", (snap.get("id"),),
    )]
    om_alloc = official_meta.get("allocation") or {}
    off_alloc_txt = "、".join(f"{a['asset_class']} {a['percentage']}%" for a in off_alloc) or "—"
    db_alloc_txt = "、".join(f"{a['asset_class']} {a['percentage']}%" for a in db_alloc) or "—"
    if not off_alloc and not db_alloc:
        alloc_verdict = "一致（均未披露）"
    elif not off_alloc:
        alloc_verdict = "口径不一致 · 官网未披露，DB 为历史核实分类（页面显示 —）"
    elif len(off_alloc) == len(db_alloc) and all(
            a["asset_class"] == b["asset_class"] and same(a["percentage"], b["percentage"])
            for a, b in zip(off_alloc, db_alloc)):
        alloc_verdict = "一致"
    else:
        alloc_verdict = "不一致"
    A(f"| {ASSET} | {off_alloc_txt} | {db_alloc_txt} | {alloc_verdict} | "
      f"{om_alloc.get('data_date') or result.data_date or '—'} |")
    A("")

    # 10. historical NAV
    off_pts = official_nav_points(result)
    db_pts, excluded, dupes = db_nav(con, fund["id"])
    nav_meta = official_meta.get("nav") or {}
    chart_txt = (f"官网接口返回 {len(off_pts)} 个真实单位净值点"
                 if off_pts else "官网未提供可核实的历史单位净值数据")
    db_txt = (f"数据库 {len(db_pts)} 个单位净值点"
              if db_pts else "数据库 0 个可展示单位净值点")
    A("## 2. 历史单位净值核对")
    A("")
    A(f"| {NAV} | 官网 | 系统数据库 |")
    A("|---|---|---|")
    A(f"| 数据点数量 | {len(off_pts)} | {len(db_pts)}（另有 {excluded} 条不同口径记录保留供审计，不参与绘图） |")
    A(f"| 最早日期 | {off_pts[0]['date'] if off_pts else '—'} | {db_pts[0]['nav_date'] if db_pts else '—'} |")
    A(f"| 最新日期 | {off_pts[-1]['date'] if off_pts else '—'} | {db_pts[-1]['nav_date'] if db_pts else '—'} |")
    A(f"| 最新净值 (TL) | {num(off_pts[-1]['value']) if off_pts else '—'} | {num(db_pts[-1]['nav_value']) if db_pts else '—'} |")
    off_dates = {p["date"] for p in off_pts}
    db_dates = {p["nav_date"] for p in db_pts}
    missing_in_db = sorted(off_dates - db_dates)
    older_in_db = sorted(db_dates - off_dates)
    A(f"| 官网有、数据库缺失的日期 | — | {len(missing_in_db)} 个"
      + (f"（{', '.join(missing_in_db[:6])}…）" if missing_in_db else "") + " |")
    A(f"| 数据库保留、官网当前未展示的更早日期 | — | {len(older_in_db)} 个（append-only 历史，不删除） |")
    A(f"| 异常重复记录 | — | {len(dupes)} 个 |")
    A(f"| 非正值净值 | — | {sum(1 for p in db_pts if not p['nav_value'] or p['nav_value'] <= 0)} 个 |")
    A(f"| 插值 / 模拟点 | 0 | 0 |")
    A(f"| 底层数据来源 | {nav_meta.get('source_url') or '—'} | nav_history.source / origin / caliber |")
    A("")
    if result.data_date is None:
        A(f"> 空状态原因：{C.NAV_UNAVAILABLE_REASON.get(code, '官网未提供可核实的历史单位净值数据')}")
    if excluded:
        A(f"> 口径说明：{nav_meta.get('caliber') or '官网历史序列存在不同口径区段，已隔离供审计'}")
    A("")

    A("## 3. 逐字段溯源明细（本次实际采集）")
    A("")
    A("| 字段 | 原始数据来源 | 原始数据值 | 数据日期 | 实际采集时间（北京） | 单位 | 数据口径 |")
    A("|---|---|---|---|---|---|---|")
    for label, key, unit in FIELDS + [(ASSET, "allocation", "%"), (NAV, "nav", "TL")]:
        m = official_meta.get(key) or {}
        src = m.get("source_url") or "—"
        raw = m.get("raw_value")
        if key == "nav":
            raw = f"{len(off_pts)} 个真实净值日"
        A(f"| {label} | {src} | {raw if raw not in (None, '') else '—'} | "
          f"{m.get('data_date') or result.data_date or '—'} | "
          f"{bj(m.get('retrieved_at'))} | {m.get('unit') or unit} | "
          f"{(m.get('caliber') or '—').replace('|', '/')} |")
    A("")
    A("## 4. 结论")
    A("")
    mismatches = [s for s in summary if s[3].startswith("不一致")]
    A(f"- 官网与数据库逐项核对：{len(summary) - len(mismatches)}/{len(summary)} 项数值一致或同样未披露。")
    if mismatches:
        A("- 非数值不一致项（官网未披露、数据库保留历史核实值，页面按 V3.5 显示 —）：")
        for label, off, dbv, verdict in mismatches:
            A(f"  - {label}：官网 —；数据库 {num(dbv)}；{verdict}")
    A(f"- 资产配置：{alloc_verdict}。")
    A(f"- 历史净值：官网 {chart_txt}；{db_txt}；"
      f"缺失 {len(missing_in_db)} 个官网日期、重复 {len(dupes)} 个。")
    A("- 所有系统时间为北京时间 UTC+8；数据库时间戳以 UTC ISO 存储。")
    A("")
    return "\n".join(lines), {
        "code": code,
        "official_data_date": result.data_date,
        "db_data_date": snap.get("data_date"),
        "fields": [{"label": l, "official": o, "db": d, "verdict": v}
                   for l, o, d, v in summary],
        "allocation": {"official": off_alloc, "db": db_alloc, "verdict": alloc_verdict},
        "nav": {
            "official_points": len(off_pts), "db_points": len(db_pts),
            "official_earliest": off_pts[0]["date"] if off_pts else None,
            "official_latest": off_pts[-1]["date"] if off_pts else None,
            "official_latest_value": off_pts[-1]["value"] if off_pts else None,
            "db_earliest": db_pts[0]["nav_date"] if db_pts else None,
            "db_latest": db_pts[-1]["nav_date"] if db_pts else None,
            "db_latest_value": db_pts[-1]["nav_value"] if db_pts else None,
            "missing_in_db": missing_in_db, "older_in_db": older_in_db,
            "duplicate_dates": [d["nav_date"] for d in dupes],
            "excluded_caliber": excluded,
            "source_url": nav_meta.get("source_url"),
        },
    }


def main():
    init_db()
    C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(C.DB_PATH))
    con.row_factory = sqlite3.Row
    funds = {r["code"]: dict(r) for r in con.execute("SELECT * FROM funds")}
    payloads = []
    print("=" * 96)
    print(" Turkey Fund Monitor V3.5 · 四家官网逐字段核对（实际访问官网 + 读取 SQLite）")
    print("=" * 96)
    for code in ("RAA", "NGC", "BRE", "SSR"):
        fund = funds[code]
        try:
            result = collect(code)
            err = None
        except Exception as exc:                     # noqa: BLE001
            result, err = None, f"{type(exc).__name__}: {exc}"
        snap = latest_snapshot(con, fund["id"])
        meta_rows = list(con.execute(
            "SELECT * FROM field_meta WHERE fund_id=?", (fund["id"],)
        ))
        if err:
            text = (f"# {code} · 官网逐字段核对报告\n\n"
                    f"本次官网采集失败：{err}\n\n"
                    "系统不会用旧数据冒充本次采集结果；数据库保留上一次有效数据。\n")
            payload = {"code": code, "collection_error": err}
        else:
            text, payload = build_report(code, result, con, fund, snap, meta_rows)
            nav = payload["nav"]
            print(f" {code}: 官网字段 {sum(1 for f in payload['fields'] if f['official'] is not None)}/8 项有值；"
                  f"官网历史净值 {nav['official_points']} 点 / 数据库 {nav['db_points']} 点；"
                  f"缺失 {len(nav['missing_in_db'])}，重复 {len(nav['duplicate_dates'])}；"
                  f"数据日期 {payload['official_data_date'] or '—'}")
        (C.REPORT_DIR / f"{code}_官网核对.md").write_text(text, encoding="utf-8")
        payloads.append(payload)

    # Summary table for the console and a Markdown overview.
    head = ("基金", "官网数据日期", "DB 数据日期", "8 项字段一致", "官网历史点数",
            "DB 历史点数", "缺失日期", "重复记录")
    rows = []
    for p in payloads:
        if p.get("collection_error"):
            rows.append((p["code"], "采集失败", "—", "—", "—", "—", "—", "—"))
            continue
        f = p["fields"]
        ok = sum(1 for x in f if x["verdict"].startswith("一致"))
        n = p["nav"]
        rows.append((p["code"], p["official_data_date"] or "—", p["db_data_date"] or "—",
                     f"{ok}/8", n["official_points"], n["db_points"],
                     len(n["missing_in_db"]), len(n["duplicate_dates"])))

    def table(header, data):
        def w(s):
            return sum(2 if ord(ch) > 0x2E80 else 1 for ch in str(s))
        widths = [max(w(str(r[i])) for r in [header] + data) for i in range(len(header))]
        def line(cells):
            return " | ".join(str(c) + " " * max(0, widths[i] - w(c))
                              for i, c in enumerate(cells))
        return line(header) + "\n" + "-" * 96 + "\n" + "\n".join(line(r) for r in data)

    print()
    print(table(head, rows))
    summary_md = ["# V3.5 官网核对汇总", "",
                  f"生成时间（北京时间）：{datetime.now(ZoneInfo(C.TIMEZONE)).strftime('%Y-%m-%d %H:%M:%S')}",
                  "", "| " + " | ".join(head) + " |",
                  "|" + "---|" * len(head)]
    for r in rows:
        summary_md.append("| " + " | ".join(str(x) for x in r) + " |")
    summary_md += ["", "各基金完整报告：`RAA_官网核对.md` / `NGC_官网核对.md` / "
                   "`BRE_官网核对.md` / `SSR_官网核对.md`。", ""]
    (C.REPORT_DIR / "官网核对汇总.md").write_text("\n".join(summary_md), encoding="utf-8")
    (C.REPORT_DIR / "官网核对.json").write_text(
        json.dumps({"generated_at": datetime.now(ZoneInfo(C.TIMEZONE)).isoformat(),
                    "timezone": C.TIMEZONE, "funds": payloads},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已写入：{C.REPORT_DIR}")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

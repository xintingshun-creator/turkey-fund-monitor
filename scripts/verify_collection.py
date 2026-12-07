"""V3.2 read-only acceptance report — proof from the DATABASE, not the page.

Prints, for the most recent real collection run:

    基金 | 实际访问的数据来源 | 本次采集结果 | 是否发现新数据 |
    数据库是否更新 | 最近成功采集时间

plus the three independent backend clocks and row-count deltas. It never
modifies anything and never renders "now()" as an update time.

    python scripts/verify_collection.py          # most recent run
    python scripts/verify_collection.py 1         # the run before that one
    python scripts/verify_collection.py <run_id>  # a specific run id
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config as C  # noqa: E402

STATUS_CN = {
    "updated": "采集成功 · 已写入新数据",
    "unchanged": "采集成功 · 官方数据未变化",
    "not_published": "官方尚未发布新数据（官网已访问）",
    "failed": "采集失败",
}


def bj(iso):
    """UTC ISO -> Beijing time (UTC+8), second precision."""
    if not iso:
        return "—"
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo("UTC"))
    return dt.astimezone(ZoneInfo(C.TIMEZONE)).strftime("%Y-%m-%d %H:%M:%S")


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    con = sqlite3.connect(str(C.DB_PATH))
    con.row_factory = sqlite3.Row
    if arg and len(arg) > 20:                    # explicit run id
        run = con.execute("SELECT * FROM update_runs WHERE id=?", (arg,)).fetchone()
    else:
        offset = int(arg) if arg and arg.isdigit() else 0
        run = con.execute(
            "SELECT * FROM update_runs WHERE status!='running' "
            "ORDER BY rowid DESC LIMIT 1 OFFSET ?", (offset,)
        ).fetchone()
    if not run:
        print("数据库中尚无运行记录。请先执行：python scripts/update_once.py")
        return 1
    details = json.loads(run["details"] or "{}")
    results = details.get("results", []) if isinstance(details, dict) else details

    print("=" * 118)
    print(f" Turkey Fund Monitor V3.2 · 真实采集验收报告（数据来自 SQLite，非页面）")
    print(f" 数据库        : {C.DB_PATH}")
    print(f" 本次运行 ID   : {run['id']}")
    print(f" 触发方式      : {run['trigger']}")
    print(f" 运行时间(北京): {bj(run['started_at'])} → {bj(run['finished_at'])}")
    print(f" 运行状态      : {run['status']}")
    print("=" * 118)

    header = ("基金", "实际访问的数据来源", "本次采集结果", "是否发现新数据",
              "数据库是否更新", "最近成功采集时间（北京）")
    rows = []
    for item in results:
        code = item["code"]
        st = item.get("status", "")
        urls = item.get("sources") or []
        hosts = sorted({u.split("/")[2] for u in urls if "//" in u})
        host = ", ".join(hosts) or "—"
        state = con.execute(
            "SELECT s.* FROM fund_collection_status s JOIN funds f ON f.id=s.fund_id "
            "WHERE f.code=?", (code,),
        ).fetchone()
        rows.append((
            code, host, STATUS_CN.get(st, st or "—"),
            "是" if st == "updated" else "否",
            "是" if item.get("db_written") else "否",
            bj(state["last_success_at"] if state else None),
        ))
    # CJK glyphs are double-width; pad by display width.
    def dw(s):
        return sum(2 if ord(ch) > 0x2E80 else 1 for ch in str(s))
    widths = [max(dw(str(r[i])) for r in [header] + rows) for i in range(6)]
    def line(cells):
        return " | ".join(str(c) + " " * max(0, widths[i] - dw(c))
                          for i, c in enumerate(cells))
    print(line(header))
    print("-" * 118)
    for r in rows:
        print(line(r))

    print("\n" + "-" * 118)
    print("逐基金写入证据（本次 run_id 产生的真实行数）")
    for item in results:
        code = item["code"]
        ns = con.execute(
            "SELECT COUNT(*) FROM snapshots s JOIN funds f ON f.id=s.fund_id "
            "WHERE f.code=? AND s.run_id=?", (code, run["id"]),
        ).fetchone()[0]
        nn = con.execute(
            "SELECT COUNT(*) FROM nav_history n JOIN funds f ON f.id=n.fund_id "
            "WHERE f.code=? AND n.origin='auto' AND n.retrieved_at>=? AND n.retrieved_at<=?",
            (code, run["started_at"], run["finished_at"]),
        ).fetchone()[0]
        s = con.execute(
            "SELECT * FROM fund_collection_status s JOIN funds f ON f.id=s.fund_id "
            "WHERE f.code=?", (code,),
        ).fetchone()
        print(f"  {code}: 本次新快照 {ns} 条，本次新净值 {nn} 条；"
              f"累计写入 {s['total_writes']} 次，累计失败 {s['total_failures']} 次；"
              f"最近真实写入 {bj(s['last_write_at'])}；"
              f"最近估值日 {s['last_data_date'] or '—'}")
        if s["last_error"]:
            print(f"      最后错误：{s['last_error']}")

    print("\n" + "-" * 118)
    print("三个时间互不相混（全部来自数据库，北京时间显示）")
    clock = con.execute(
        "SELECT value FROM settings WHERE key='last_success_at'"
    ).fetchone()
    run_at = con.execute(
        "SELECT value FROM settings WHERE key='last_run_at'"
    ).fetchone()
    seeded = con.execute(
        "SELECT value FROM settings WHERE key='seed_loaded_at'"
    ).fetchone()
    print(f"  系统最近真实写入（last_success_at）: {bj(clock['value'] if clock else None)}")
    print(f"  最近一次任务运行（last_run_at）    : {bj(run_at['value'] if run_at else None)}")
    print(f"  种子数据装载（seed_loaded_at）     : {bj(seeded['value'] if seeded else None)}")
    latest = con.execute(
        "SELECT f.code,s.data_date FROM snapshots s JOIN funds f ON f.id=s.fund_id "
        "WHERE s.id=(SELECT MAX(id) FROM snapshots WHERE fund_id=s.fund_id) "
        "ORDER BY f.display_order"
    ).fetchall()
    print("  各基金真实估值日                  : " +
          "，".join(f"{r['code']}={r['data_date']}" for r in latest))
    # Strongest check: the clock value must be the finished_at of a run whose
    # details explicitly say database_written=true. Page refreshes, scheduler
    # starts and `now()` can never satisfy this.
    proof = None
    if clock:
        candidate = con.execute(
            "SELECT id,details,message FROM update_runs WHERE finished_at=?",
            (clock["value"],),
        ).fetchone()
        if candidate:
            d = json.loads(candidate["details"] or "{}")
            proof = bool(d.get("database_written") or
                         (d.get("funds_written") or 0) > 0)
    print(f"  更新时间对应一次真实写入的运行    : "
          f"{'是（已核验 update_runs.details）' if proof else '否 / 尚无真实写入'}")

    print("\n" + "-" * 118)
    print("数据库总量")
    for t in ("funds", "snapshots", "allocations", "nav_history", "field_meta",
              "update_runs", "fund_collection_status"):
        print(f"  {t:24s} {con.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0]:>6d}")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

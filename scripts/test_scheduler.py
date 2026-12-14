"""V3.2 scheduler acceptance test — actually fires the DailyScheduler loop.

The built-in scheduler only exists while `run.py` is alive. This test starts a
REAL `DailyScheduler`, moves only its target time a few seconds into the future
(no collection logic is faked), waits for the loop to fire, and verifies that a
row with trigger='schedule' landed in `update_runs`. Site collection is real.

    python scripts/test_scheduler.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_tmpdir = tempfile.mkdtemp(prefix="tfm-sched-")
os.environ["FUND_MONITOR_DB"] = str(Path(_tmpdir) / "monitor.db")
shutil.copyfile(ROOT / "data" / "monitor.db", os.environ["FUND_MONITOR_DB"])

import config as C                # noqa: E402
from app.db import init_db        # noqa: E402
from app.scheduler import DailyScheduler  # noqa: E402
import app.scheduler as sched     # noqa: E402

C.LOG_FILE = Path(_tmpdir) / "scheduler.log"
C.LOG_DIR = Path(_tmpdir)
_real_next = sched.next_run_time
TZ = ZoneInfo(C.TIMEZONE)


def soon(_now=None):
    return datetime.now(TZ) + timedelta(seconds=3)


def main():
    init_db()
    con = sqlite3.connect(str(C.DB_PATH)); con.row_factory = sqlite3.Row
    before = con.execute("SELECT COUNT(*) FROM update_runs").fetchone()[0]
    clock = con.execute(
        "SELECT value FROM settings WHERE key='last_success_at'"
    ).fetchone()
    clock_before = clock["value"] if clock else None
    con.close()

    sched.next_run_time = soon          # only the fire time is advanced
    C.SCHEDULE_ENABLED = True
    worker = DailyScheduler()
    started = worker.start()
    print(f"调度线程启动：{started}；目标触发时间：{soon().strftime('%H:%M:%S')} (北京时间)")

    deadline = time.time() + 180
    found = None
    while time.time() < deadline:
        con = sqlite3.connect(str(C.DB_PATH)); con.row_factory = sqlite3.Row
        found = con.execute(
            "SELECT * FROM update_runs WHERE trigger='schedule' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        con.close()
        if found and found["finished_at"]:
            break
        time.sleep(1)
    worker.stop()
    sched.next_run_time = _real_next

    con = sqlite3.connect(str(C.DB_PATH)); con.row_factory = sqlite3.Row
    after = con.execute("SELECT COUNT(*) FROM update_runs").fetchone()[0]
    clock = con.execute(
        "SELECT value FROM settings WHERE key='last_success_at'"
    ).fetchone()
    clock_after = clock["value"] if clock else None
    con.close()

    print(f"update_runs 行数：{before} -> {after}")
    if not found or not found["finished_at"]:
        print("验收：FAIL（调度循环未在 180 秒内产生 trigger='schedule' 的运行记录）")
        shutil.rmtree(_tmpdir, ignore_errors=True)
        return 1
    import json
    d = json.loads(found["details"] or "{}")
    wrote = bool(d.get("database_written"))
    print(f"运行 ID：{found['id']}")
    print(f"触发方式：{found['trigger']}  状态：{found['status']}")
    print(f"开始/结束：{found['started_at']} -> {found['finished_at']}")
    print(f"真实数据库写入：{wrote}（funds_written={d.get('funds_written', 0)}）")
    print(f"系统更新时钟：{clock_before} -> {clock_after}")
    ok = ((clock_before == clock_after) if not wrote
          else (clock_after == found["finished_at"]))
    print(f"时钟规则正确：{ok}")
    print(f"验收：{'PASS' if ok else 'FAIL'}")
    shutil.rmtree(_tmpdir, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

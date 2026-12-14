"""V3.2 failure-guard acceptance test (runs on a COPY of the database).

Two real scenarios, both executed through the actual `run_update()`:

  A) RAA's official site fails; the other three are collected normally.
     -> RAA's snapshot / NAV / field provenance must be byte-for-byte intact,
        the failure reason must be recorded, and RAA's last_success_at must
        NOT move. No empty value may overwrite previously verified data.
  B) All four official sites fail.
     -> nothing changes anywhere and the global update clock does NOT move.

The production database is never modified: every run uses a temporary copy.

    python scripts/test_failure_guard.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_tmpdir = tempfile.mkdtemp(prefix="tfm-v32-")
TEST_DB = Path(_tmpdir) / "monitor.db"
shutil.copyfile(ROOT / "data" / "monitor.db", TEST_DB)
os.environ["FUND_MONITOR_DB"] = str(TEST_DB)

import config as C                        # noqa: E402
import collectors.runner as runner        # noqa: E402
from app.db import init_db                # noqa: E402
from collectors.base import CollectError  # noqa: E402

# Keep the test's log lines out of the real operational log.
C.LOG_FILE = Path(_tmpdir) / "test.log"
C.LOG_DIR = Path(_tmpdir)
REAL_COLLECT = runner.collect


def state(con, code):
    row = con.execute("SELECT id FROM funds WHERE code=?", (code,)).fetchone()
    fid = row["id"]
    snap = con.execute(
        "SELECT * FROM snapshots WHERE fund_id=? ORDER BY id DESC LIMIT 1", (fid,)
    ).fetchone()
    nav = [tuple(r) for r in con.execute(
        "SELECT nav_date,nav_value,source FROM nav_history WHERE fund_id=? ORDER BY id",
        (fid,),
    )]
    meta = [tuple(r) for r in con.execute(
        "SELECT field_key,source,data_date,retrieved_at,status FROM field_meta "
        "WHERE fund_id=? ORDER BY field_key", (fid,),
    )]
    st = con.execute(
        "SELECT * FROM fund_collection_status WHERE fund_id=?", (fid,)
    ).fetchone()
    return {
        "snapshot": tuple(snap) if snap else None,
        "nav": nav, "meta": meta,
        "last_success_at": st["last_success_at"] if st else None,
        "last_write_at": st["last_write_at"] if st else None,
        "last_error": st["last_error"] if st else None,
        "status": st["last_attempt_status"] if st else None,
    }


def global_clock(con):
    r = con.execute("SELECT value FROM settings WHERE key='last_success_at'").fetchone()
    return r["value"] if r else None


def run_case(fail_codes, label):
    def patched(code):
        if code.upper() in fail_codes:
            raise CollectError("模拟官网不可访问 / simulated official-site outage")
        return REAL_COLLECT(code)

    runner.collect = patched
    con = sqlite3.connect(str(C.DB_PATH)); con.row_factory = sqlite3.Row
    before = {c: state(con, c) for c in ("RAA", "NGC", "BRE", "SSR")}
    clock_before = global_clock(con)
    con.close()

    result = runner.run_update("failure-guard-test")

    con = sqlite3.connect(str(C.DB_PATH)); con.row_factory = sqlite3.Row
    after = {c: state(con, c) for c in ("RAA", "NGC", "BRE", "SSR")}
    clock_after = global_clock(con)
    con.close()

    print(f"\n=== {label} ===")
    print(f"  运行状态={result['status']} 真实写入基金数={result['funds_written']} "
          f"失败={result['funds_failed']} clock_advanced={result['database_written']}")
    ok = True
    for code in before:
        b, a = before[code], after[code]
        preserved = (b["snapshot"] == a["snapshot"] and
                     b["nav"] == a["nav"] and
                     b["meta"] == a["meta"])
        print(f"  {code}: status={a['status']:15s} 历史数据保持={preserved} "
              f"最近成功采集时间未变={b['last_success_at'] == a['last_success_at']} "
              f"错误已记录={bool(a['last_error'])}")
        if code in fail_codes:
            ok &= preserved
            ok &= (a["status"] == "failed")
            ok &= bool(a["last_error"])
            ok &= (b["last_success_at"] == a["last_success_at"])
            ok &= (b["last_write_at"] == a["last_write_at"])
    print(f"  全局更新时钟：{clock_before} -> {clock_after}  "
          f"未推进={clock_before == clock_after}")
    ok &= (clock_before == clock_after)
    print(f"  验收：{'PASS' if ok else 'FAIL'}")
    return ok


def main():
    init_db()
    try:
        a = run_case({"RAA"}, "场景 A：RAA 官网失败，其余三只正常采集")
        b = run_case({"RAA", "NGC", "BRE", "SSR"}, "场景 B：四只官网全部失败")
        return 0 if (a and b) else 1
    finally:
        runner.collect = REAL_COLLECT
        shutil.rmtree(_tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

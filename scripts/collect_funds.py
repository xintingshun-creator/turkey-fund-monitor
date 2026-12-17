"""Independent scheduled task: TEFAS fund data check / update ONLY.

Runs the existing fund collector (no refactor of the collection logic), retries
transient failures, validates the database, repackages it for the read-only
Vercel deploy and prints a compact JSON report for GitHub Actions.

    python scripts/collect_funds.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import config as C                                # noqa: E402
from app.db import init_db                        # noqa: E402
from collectors.runner import run_update          # noqa: E402
from collect_cycle import normalize_database_for_deploy  # noqa: E402


def _validate_db() -> dict:
    con = sqlite3.connect(str(C.DB_PATH))
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        journal = con.execute("PRAGMA journal_mode").fetchone()[0]
        funds = con.execute("SELECT count(*) FROM funds").fetchone()[0]
        latest = con.execute("SELECT max(data_date) FROM snapshots").fetchone()[0]
        rows = con.execute(
            "SELECT f.code, s.data_date, s.last_price, s.total_value, s.investors "
            "FROM snapshots s JOIN funds f ON f.id=s.fund_id "
            "WHERE s.data_date=(SELECT max(data_date) FROM snapshots) "
            "ORDER BY f.code").fetchall()
    finally:
        con.close()
    bad = [r[0] for r in rows
           if r[2] is not None and (r[2] <= 0 or r[2] > 1e7)]
    return {
        "integrity": integrity, "journal_mode": journal, "funds": funds,
        "latest_data_date": latest,
        "latest_funds": len(rows),
        "invalid_price_codes": bad,
    }


def main() -> int:
    init_db()
    result = {}
    for attempt in range(1, 4):
        try:
            result = run_update("cycle")
        except Exception as exc:                  # noqa: BLE001
            result = {"state": "failed",
                      "error": f"{type(exc).__name__}: {exc}"}
        ok_n = result.get("funds_ok") or 0
        status = result.get("status") or result.get("state") or ""
        if ok_n > 0 and status != "failed":
            break
        if attempt < 3:
            time.sleep(8 * attempt)

    try:
        db_state = normalize_database_for_deploy()
    except Exception as exc:                      # noqa: BLE001
        db_state = {"error": f"{type(exc).__name__}: {exc}"}
    validation = _validate_db()

    ok_n = result.get("funds_ok") or 0
    status = result.get("status") or result.get("state") or ""
    source_down = bool(result.get("source_unavailable"))
    healthy = ok_n > 0 and status != "failed"
    if source_down:
        print("::warning::TEFAS 本次不可达（超时/断连）；未写入任何数据，"
              "网站继续使用上一次成功数据。")

    report = {
        "task": "funds",
        "status": status,
        "funds_ok": ok_n,
        "funds_failed": result.get("funds_failed"),
        "funds_written": result.get("funds_written"),
        "database_written": result.get("database_written"),
        "source_unavailable": source_down,
        "message": result.get("message"),
        "error": result.get("error"),
        "database": db_state,
        "validation": validation,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if validation["integrity"] != "ok":
        print("ERROR: database integrity check failed", file=sys.stderr)
        return 4
    if validation["journal_mode"].lower() == "wal":
        print("ERROR: database still in WAL mode; not deploy-safe", file=sys.stderr)
        return 5
    if validation["invalid_price_codes"]:
        print("ERROR: invalid NAV values for " + ",".join(validation["invalid_price_codes"]),
              file=sys.stderr)
        return 6
    if not healthy and not source_down:
        print("ERROR: fund collection failed", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())

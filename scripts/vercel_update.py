"""Offline update worker for Vercel deployments.

Vercel's serverless functions have a read-only, ephemeral filesystem, so the
site itself cannot collect data. This script runs in GitHub Actions (a normal
writable Linux runner): it performs one real update cycle against the
committed SQLite database, then the workflow commits data/monitor.db back to
the repository. Vercel detects the commit and redeploys, so the public site
always serves the freshly collected real data.

    python scripts/vercel_update.py

Exit code 0 always (the JSON report tells the workflow whether anything was
written). No simulated data is ever produced.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config as C                         # noqa: E402
from app.db import init_db                 # noqa: E402
from collectors.runner import run_update   # noqa: E402


def normalize_database_for_vercel() -> dict:
    """Checkpoint WAL and switch to DELETE journal mode so the committed
    monitor.db is self-contained and readable by Vercel's read-only runtime
    (which cannot create -wal/-shm sidecar files). No data is modified."""
    db = C.DB_PATH
    con = sqlite3.connect(str(db), timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    checkpoint = con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    mode = con.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.commit()
    con.close()
    sidecars = {s: (db.parent / (db.name + s)).exists() for s in ("-wal", "-shm", "-journal")}
    return {
        "checkpoint": list(checkpoint),
        "journal_mode": mode,
        "integrity_check": integrity,
        "sidecar_files_present": sidecars,
    }


def main():
    # In GitHub Actions FUND_MONITOR_READONLY must NOT be set: this worker
    # needs write access to the committed database.
    report = {"mode": "offline-worker", "writable": True}
    try:
        init_db()
        result = run_update("cron")
        report["update"] = result
        status = result.get("status") if isinstance(result, dict) else None
        report["changed"] = bool(
            result.get("total_writes", 0)
        ) if isinstance(result, dict) else True
        report["status"] = status or "ok"
        # Always leave the committed db in a Vercel-safe state, even when no
        # new data arrived: checkpoint + DELETE journal mode.
        report["db_normalization"] = normalize_database_for_vercel()
    except Exception as exc:  # noqa: BLE001
        report["status"] = "error"
        report["error"] = f"{type(exc).__name__}: {exc}"
    print(json.dumps(report, ensure_ascii=False, indent=2))
    # Always exit 0 so a transient source failure does not break the schedule;
    # the report above records the real outcome and the DB is left untouched
    # on failure (run_update's own guard).
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Run ONE full V2 collection cycle: funds + FX + news, in order.

This mirrors exactly what app/scheduler.py does every 30 minutes, and is the
canonical command for cron / launchd / GitHub Actions. It prints a compact
JSON report so operators (and CI) can assert on real outcomes. Nothing is
mocked: every value comes from TEFAS / TCMB / the configured RSS sources.

    python scripts/collect_cycle.py
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config as C                                # noqa: E402
from app.db import init_db                        # noqa: E402
from collectors.runner import run_update          # noqa: E402


def normalize_database_for_deploy() -> dict:
    """Leave monitor.db as a self-contained, read-only-safe single file.

    GitHub Actions commits this file and Vercel opens it with
    mode=ro&immutable=1, which cannot create WAL/SHM sidecars. So after every
    collection we checkpoint all WAL pages into the main file and switch to
    DELETE journal mode. This changes no business data — it only repackages
    the same committed rows into a form a read-only deploy can open. The local
    service will transparently switch back to WAL on its next write.
    """
    src = C.DB_PATH
    tmp = C.DATA_DIR / "monitor.db.deploy.tmp"

    # VACUUM INTO writes a brand-new, fully checkpointed database with a plain
    # rollback journal and NO -wal/-shm sidecars. This is more reliable than
    # toggling PRAGMA journal_mode (which can fail on restrictive filesystems),
    # and it cannot lose data: all committed rows — including those still in
    # the WAL — are written into the fresh file.
    stale = C.DATA_DIR / "monitor.db.deploy.tmp"
    try:
        if stale.exists():
            stale.unlink()
    except OSError:
        pass

    con = sqlite3.connect(str(src), timeout=30)
    try:
        checkpoint = list(con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())
        con.execute("VACUUM INTO '%s'" % str(tmp))
    finally:
        con.close()

    # Verify the fresh file BEFORE replacing the main DB.
    tcon = sqlite3.connect(str(tmp))
    try:
        integrity = tcon.execute("PRAGMA integrity_check").fetchone()[0]
        journal = tcon.execute("PRAGMA journal_mode").fetchone()[0]
        counts = {t: tcon.execute("SELECT count(*) FROM %s" % t).fetchone()[0]
                  for t in ("funds", "snapshots", "fx_rates", "news_items")}
    finally:
        tcon.close()

    if integrity != "ok" or any(v <= 0 for v in counts.values()):
        raise RuntimeError("VACUUM INTO verification failed: integrity=%s counts=%s"
                           % (integrity, counts))

    # Atomically swap the clean, self-contained file in, then best-effort
    # remove any WAL/SHM/journal left by the old file (no-op when absent).
    os.replace(str(tmp), str(src))
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            sidecar = Path(str(src) + suffix)
            if sidecar.exists():
                sidecar.unlink()
        except OSError:
            pass

    return {"checkpoint": checkpoint, "journal_mode": journal,
            "integrity": integrity, "counts": counts, "method": "vacuum_into"}


def main() -> int:
    init_db()

    # 1) funds + FX (TEFAS + TCMB). run_update never overwrites a last-good
    #    snapshot when a source fails; failures are recorded, not hidden.
    try:
        fund_result = run_update("cycle")
    except Exception as exc:  # noqa: BLE001
        fund_result = {"state": "failed", "error": f"{type(exc).__name__}: {exc}"}

    # 2) news (RSS -> classify -> dedupe -> translate -> SQLite), independent
    #    of the fund result so one failure cannot blank the other.
    try:
        from collectors.news_store import run_news_collection
        news_result = run_news_collection()
    except Exception as exc:  # noqa: BLE001
        news_result = {"state": "failed", "error": f"{type(exc).__name__}: {exc}"}

    # Repackage the DB into a single self-contained file for the read-only
    # Vercel deploy. Safe for local runs too (the next local write restores
    # WAL). Done after ALL writes (funds/FX/news) are committed.
    try:
        db_state = normalize_database_for_deploy()
    except Exception as exc:  # noqa: BLE001
        db_state = {"error": f"{type(exc).__name__}: {exc}"}

    report = {
        "database": db_state,
        "funds_fx": {
            "status": fund_result.get("status") or fund_result.get("state"),
            "funds_ok": fund_result.get("funds_ok"),
            "funds_failed": fund_result.get("funds_failed"),
            "funds_written": fund_result.get("funds_written"),
            "database_written": fund_result.get("database_written"),
            "source_unavailable": bool(fund_result.get("source_unavailable")),
            "message": fund_result.get("message"),
            # Per-fund detail so a cloud-only failure is diagnosable from the
            # Actions log alone (never shown to readers; log/DB only).
            "details": [
                {
                    "code": e.get("code"),
                    "status": e.get("status"),
                    "error": (e.get("error") or "")[:300],
                    "reason": (e.get("reason") or "")[:200],
                }
                for e in (fund_result.get("results") or [])
            ],
        },
        "news": {
            "state": news_result.get("state"),
            "inserted": news_result.get("inserted"),
            "updated": news_result.get("updated"),
            "translated": news_result.get("translated"),
            "brief_date": news_result.get("brief_date"),
            "brief_ids": len(news_result.get("brief_ids") or []),
            "brief_action": news_result.get("brief_action"),
            "brief_added_id": news_result.get("brief_added_id"),
            "brief_removed_id": news_result.get("brief_removed_id"),
            "brief_reason": news_result.get("brief_reason"),
            "translation_errors": news_result.get("translation_errors"),
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    # Health is decided from COUNTS, not a status-string whitelist: run_update
    # may report success / unchanged / partial / no_data across different
    # real situations, all of which are healthy as long as at least one fund
    # was reached successfully. A cold start writes all nine ("success"); a
    # weekend reports "unchanged" / "no_data" — neither is a failure. Only a
    # total fund failure (funds_ok == 0) or an explicit "failed" is unhealthy.
    funds_ok_n = fund_result.get("funds_ok") or 0
    fund_status = fund_result.get("status") or fund_result.get("state") or ""
    fund_ok = funds_ok_n > 0 and fund_status != "failed"
    # A source outage is NOT a code failure. When TEFAS is unreachable for the
    # whole cycle nothing was written, the committed database is still valid and
    # the site keeps serving the last good data — so the pipeline reports a
    # warning instead of a red run. Any other kind of failure still fails hard.
    source_down = bool(fund_result.get("source_unavailable"))
    if source_down:
        print("::warning::TEFAS 本次不可达（超时/断连），9 只基金均未采集成功；"
              "未写入任何数据，网站继续使用上一次成功数据。")
    # News "partial" means the RSS collection succeeded and only some
    # translation calls failed — good rows are kept, never faked. "no_content"
    # means the feeds were reachable but had no new eligible story: the brief
    # stays unchanged and the next cycle retries. Only "all_failed" (no source
    # reachable) or an exception is unhealthy.
    news_ok = news_result.get("state") in ("ok", "partial", "no_content")
    ok = (fund_ok or source_down) and news_ok
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())

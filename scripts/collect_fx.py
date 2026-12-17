"""Independent scheduled task: CBRT (TCMB) official FX update ONLY.

Caliber: ForexSelling (Döviz Satış / USD selling rate). Fetch endpoints are the
CBRT XML bulletins; the user-clickable official page is separate config.

    python scripts/collect_fx.py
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
from collectors import fx as fx_collector         # noqa: E402
from collect_cycle import normalize_database_for_deploy  # noqa: E402


def _latest_fx() -> dict:
    con = sqlite3.connect(str(C.DB_PATH))
    con.row_factory = sqlite3.Row
    try:
        row = con.execute(
            "SELECT rate_date, usd_sell, usd_buy, bulletin_no, source_url, retrieved_at "
            "FROM fx_rates ORDER BY rate_date DESC LIMIT 1").fetchone()
        return dict(row) if row else {}
    finally:
        con.close()


def main() -> int:
    init_db()
    result = {}
    for attempt in range(1, 4):
        try:
            result = fx_collector.update()
        except Exception as exc:                  # noqa: BLE001
            result = {"ok": False, "today_fetch_ok": False,
                      "error": f"{type(exc).__name__}: {exc}"}
            try:
                from app.archive import log_event
                from app.db import db
                with db() as con:
                    log_event(con, module="fx", status="failed", source="CBRT",
                              source_url=C.CBRT_FX_OFFICIAL_PAGE,
                              error=f"{type(exc).__name__}: {exc}",
                              message="CBRT 汇率采集异常，保留上一次有效汇率")
            except Exception:                     # noqa: BLE001
                pass
        if result.get("ok") and result.get("today_fetch_ok"):
            break
        if attempt < 3:
            time.sleep(5 * attempt)

    try:
        db_state = normalize_database_for_deploy()
    except Exception as exc:                      # noqa: BLE001
        db_state = {"error": f"{type(exc).__name__}: {exc}"}

    latest = _latest_fx()
    sell = latest.get("usd_sell")
    valid = bool(latest.get("rate_date") and sell is not None
                 and 0 < float(sell) < 10000)

    report = {
        "task": "fx",
        "caliber": "ForexSelling",
        "ok": bool(result.get("ok")) and valid,
        "today_fetch_ok": bool(result.get("today_fetch_ok")),
        "inserted": result.get("inserted"),
        "latest_date": latest.get("rate_date"),
        "latest_usd_sell": sell,
        "latest_usd_buy": latest.get("usd_buy"),
        "bulletin_no": latest.get("bulletin_no"),
        "fetch_url": C.CBRT_FX_TODAY_XML,
        "official_page": C.CBRT_FX_OFFICIAL_PAGE,
        "stored_source_url": latest.get("source_url"),
        "message": result.get("message"),
        "error": result.get("error"),
        "database": db_state,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if not valid:
        print("ERROR: no valid CBRT ForexSelling rate in database", file=sys.stderr)
        return 3
    if not result.get("today_fetch_ok"):
        print("ERROR: CBRT bulletin unreachable after retries; kept last-good rate",
              file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())

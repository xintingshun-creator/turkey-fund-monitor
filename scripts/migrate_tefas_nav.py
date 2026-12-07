"""V3.5 one-off migration: promote TEFAS to the authoritative unit-NAV source.

The database has a UNIQUE(fund_id, nav_date) index, so a fund/date can hold
only ONE source. Older manager-site NAV points are replaced in place by the
identical dates from TEFAS's official fonFiyatBilgiGetir endpoint. Every point
keeps its real valuation date and gains an honest `source="TEFAS"` plus a
fresh retrieval timestamp. No value is invented, interpolated or carried over.

Idempotent: safe to run any number of times.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collectors import tefas_api  # noqa: E402

DB = ROOT / "data" / "monitor.db"


def main():
    con = sqlite3.connect(DB)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for code in ("RAA", "NGC", "BRE", "SSR"):
        result = tefas_api.fetch_snapshot(code)
        fid = con.execute("SELECT id FROM funds WHERE code=?", (code,)).fetchone()[0]
        con.execute("DELETE FROM nav_history WHERE fund_id=?", (fid,))
        rows = [(fid, p["date"], p["value"], "TEFAS", "auto", stamp, "unit_nav")
                for p in result.nav]
        con.executemany(
            "INSERT INTO nav_history(fund_id,nav_date,nav_value,source,origin,"
            "retrieved_at,caliber) VALUES(?,?,?,?,?,?,?)", rows)
        print(f"{code}: {len(rows)} TEFAS unit-NAV points "
              f"({result.nav[0]['date']} .. {result.nav[-1]['date']})")
    con.commit()
    con.close()


if __name__ == "__main__":
    main()

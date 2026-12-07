"""Backfill one year of CBRT USD/TRY bulletins into SQLite (one-off / on demand).

    python scripts/fx_backfill.py          # 420 天
    python scripts/fx_backfill.py 800      # 自定义天数

The 30-minute scheduler only fetches the missing recent days; run this once
after a fresh install if you want the full 1-year FX chart immediately.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collectors import fx                    # noqa: E402

if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 420
    print(fx.backfill(days))
    print(fx.update())

"""Run exactly one update cycle. Use it for a manual refresh or from
cron / launchd. It prints a full JSON report and never overwrites the
last successful snapshot when a source fails.

    python scripts/update_once.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import init_db                 # noqa: E402
from collectors.runner import run_update  # noqa: E402


def main():
    init_db()
    result = run_update("cli")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

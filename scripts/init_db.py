"""Initialise / reset the SQLite database.

    python scripts/init_db.py            # create if empty
    python scripts/init_db.py --force    # rebuild from the verified seed
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import init_db  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--force", action="store_true", help="清空并重新载入初始化数据")
    args = p.parse_args()
    result = init_db(force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

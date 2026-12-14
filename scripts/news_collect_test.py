"""Run one real news-collection test and write data/news_test.json.

Usage
-----
    python scripts/news_collect_test.py

This is a manual test tool. It is not scheduled and it does not touch the
fund database, the collectors/runner pipeline or any existing route.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import config as C                      # noqa: E402
from collectors.news import collect     # noqa: E402

OUT_PATH = C.DATA_DIR / "news_test.json"


def main() -> int:
    data = collect()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    stats = data["stats"]
    print(f"state={data['state']} sources_ok={stats['sources_ok']}/"
          f"{stats['sources_total']} fetched={stats['fetched_total']} "
          f"matched={stats['matched_total']} unique={stats['unique_total']}")
    for src in data["sources"]:
        flag = "OK  " if src["status"] == "ok" else "FAIL"
        extra = "" if src["status"] == "ok" else f"  <- {src['error']}"
        print(f"  [{flag}] {src['name']:<32} fetched={src['fetched']:>3} "
              f"matched={src['matched']:>3} {src['elapsed_ms']:>5}ms{extra}")
    print(f"written: {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

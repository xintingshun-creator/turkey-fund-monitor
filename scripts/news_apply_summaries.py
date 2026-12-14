"""Merge Chinese titles/summaries into data/news_test.json.

The summaries are produced by the assistant from the *original* title and
RSS description only. This script never invents text: it only copies what is
present in the supplied mapping and refuses ids that do not exist.

Usage
-----
    python scripts/news_apply_summaries.py data/news_test_summaries.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import config as C                      # noqa: E402

DATA_PATH = C.DATA_DIR / "news_test.json"


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: news_apply_summaries.py <summaries.json>")
        return 2
    mapping = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))

    known = {item["id"] for item in data["items"]}
    applied, skipped = 0, []
    for item in data["items"]:
        entry = mapping.get(item["id"])
        if not entry:
            skipped.append(item["id"])
            continue
        title_zh = (entry.get("title_zh") or "").strip()
        summary_zh = (entry.get("summary_zh") or "").strip()
        status = (entry.get("status") or "ok").strip()
        if title_zh:
            item["title_zh"] = title_zh
        if summary_zh:
            item["summary_zh"] = summary_zh
        # status: ok | limited (title-level only) | insufficient (no summary)
        item["summary_status"] = status if summary_zh else "insufficient"
        applied += 1

    unknown = [k for k in mapping if k not in known]
    data["stats"]["summarized_total"] = sum(
        1 for item in data["items"] if item.get("summary_zh")
    )
    DATA_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    print(f"applied={applied} skipped={len(skipped)} unknown_ids={unknown}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

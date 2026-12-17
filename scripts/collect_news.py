"""Independent scheduled task: daily news collection / verification / publish.

Timezone: Asia/Shanghai. Scheduled at 08:30 (collect), 08:50 (verify + publish)
and 09:00 (final check) by GitHub Actions. The brief keeps four items; at most
one regular replacement per day, plus major-event override.

    python scripts/collect_news.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import config as C                                # noqa: E402
from app.db import get_setting, init_db           # noqa: E402
from collectors.news_store import run_news_collection  # noqa: E402
from collect_cycle import normalize_database_for_deploy  # noqa: E402

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _verify_brief() -> dict:
    """Source/time integrity check for the four visible items."""
    con = sqlite3.connect(str(C.DB_PATH))
    con.row_factory = sqlite3.Row
    try:
        raw = get_setting(con, "news_brief_ids")
        try:
            ids = json.loads(raw) if raw else []
        except (TypeError, ValueError):
            ids = []
        rows = []
        if ids:
            marks = ",".join("?" for _ in ids)
            rows = [dict(r) for r in con.execute(
                "SELECT id, title_zh, title_original, source_name, published, link "
                "FROM news_items WHERE id IN (%s)" % marks, tuple(ids))]
    finally:
        con.close()
    problems = []
    for r in rows:
        if not (r.get("title_zh") or "").strip():
            problems.append(r["id"] + ":missing_title")
        if not (r.get("source_name") or "").strip():
            problems.append(r["id"] + ":missing_source")
        if not (r.get("link") or "").startswith("http"):
            problems.append(r["id"] + ":missing_link")
        if not (r.get("published") or "").strip():
            problems.append(r["id"] + ":missing_published_date")
    return {"count": len(rows), "ids": ids, "problems": problems,
            "items": [{"id": r["id"], "source": r["source_name"],
                       "published": r["published"], "link": r["link"],
                       "title": r["title_zh"]} for r in rows]}


def main() -> int:
    init_db()
    result = {}
    for attempt in range(1, 4):
        try:
            result = run_news_collection()
        except Exception as exc:                  # noqa: BLE001
            result = {"state": "failed",
                      "error": f"{type(exc).__name__}: {exc}"}
        if result.get("state") in ("ok", "partial", "no_content"):
            break
        if attempt < 3:
            time.sleep(10 * attempt)

    try:
        db_state = normalize_database_for_deploy()
    except Exception as exc:                      # noqa: BLE001
        db_state = {"error": f"{type(exc).__name__}: {exc}"}

    brief = _verify_brief()
    state = result.get("state")
    ok = state in ("ok", "partial", "no_content")

    report = {
        "task": "news",
        "timezone": "Asia/Shanghai",
        "run_at_shanghai": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        "state": state,
        "inserted": result.get("inserted"),
        "updated": result.get("updated"),
        "translated": result.get("translated"),
        "brief_date": result.get("brief_date"),
        "brief_action": result.get("brief_action"),
        "brief_added_id": result.get("brief_added_id"),
        "brief_removed_id": result.get("brief_removed_id"),
        "brief_reason": result.get("brief_reason"),
        "translation_errors": result.get("translation_errors"),
        "brief_verification": brief,
        "error": result.get("error"),
        "database": db_state,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if not ok:
        print("ERROR: news collection failed", file=sys.stderr)
        return 3
    if brief["count"] and brief["problems"]:
        print("ERROR: brief integrity problems: " + ", ".join(brief["problems"]),
              file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())

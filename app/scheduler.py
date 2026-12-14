"""Built-in interval scheduler (Asia/Shanghai / Beijing time, UTC+8).

V3.4: the official sources are CHECKED every 30 minutes, not once a day. A
check is not a publication: only a new official valuation date / bulletin
writes to SQLite (enforced in collectors/runner.py), so running every 30
minutes never fakes an update — it only shortens the delay between the
official publication and this database.

An OS-level scheduler is also supported: call `python scripts/update_once.py`
from launchd/cron. Do not enable both at once (duplicate runs).
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config as C
from collectors.base import log_line
from collectors.runner import run_update


def next_run_time(now: datetime | None = None) -> datetime:
    """Next 30-minute boundary in the market timezone (Europe/Istanbul)."""
    tz = ZoneInfo(C.COLLECT_TZ)
    now = now or datetime.now(tz)
    step = max(1, int(C.UPDATE_INTERVAL_MINUTES))
    base = now.replace(second=0, microsecond=0)
    minutes = (base.minute // step + 1) * step
    return base + timedelta(minutes=minutes)


class IntervalScheduler:
    def __init__(self):
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        if not C.SCHEDULE_ENABLED or self._thread:
            return False
        self._thread = threading.Thread(target=self._loop, name="fund-update",
                                       daemon=True)
        self._thread.start()
        log_line(f"scheduler enabled: every {C.UPDATE_INTERVAL_MINUTES} min "
                 f"({C.COLLECT_TZ}); news every cycle")
        return True

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.is_set():
            target = next_run_time()
            wait = max(1.0, (target - datetime.now(ZoneInfo(C.COLLECT_TZ))).total_seconds())
            if self._stop.wait(min(wait, 900)):
                break
            if datetime.now(ZoneInfo(C.COLLECT_TZ)) < target:
                continue
            try:
                result = run_update("schedule")
                log_line(f"scheduled run {result['status']}", result["run_id"])
            except Exception as exc:                 # noqa: BLE001
                log_line(f"scheduled run raised {type(exc).__name__}: {exc}")
            # V2: news collection runs every cycle (30 min) but is independent
            # of the fund result — a fund failure must not stop news, and vice
            # versa. Duplicate detection + translation budget keep it cheap.
            try:
                from collectors.news_store import run_news_collection
                nr = run_news_collection()
                log_line(f"scheduled news: state={nr.get('state')} "
                         f"inserted={nr.get('inserted')} "
                         f"translated={nr.get('translated')}")
            except Exception as exc:                 # noqa: BLE001
                log_line(f"scheduled news raised {type(exc).__name__}: {exc}")
            time.sleep(60)                           # avoid a same-minute double run


# Backwards-compatible alias (older imports).
DailyScheduler = IntervalScheduler

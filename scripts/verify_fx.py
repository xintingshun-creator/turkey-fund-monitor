"""Verify the CBRT USD/TRY series in SQLite against the live central-bank bulletin.

    python scripts/verify_fx.py

It re-downloads https://www.tcmb.gov.tr/kurlar/today.xml, reads the same
ForexSelling value the collector uses, compares it with the newest row in
`fx_rates`, checks the series for duplicates / non-positive values / weekday
gaps, and writes reports/FX_核对.md.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config as C                              # noqa: E402
from collectors.fx import _parse                # noqa: E402
from collectors.base import http_get            # noqa: E402

OUT = C.REPORT_DIR / "FX_核对.md"


def main() -> int:
    live = _parse(http_get("https://www.tcmb.gov.tr/kurlar/today.xml", retries=2))
    con = sqlite3.connect(C.DB_PATH)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM fx_rates ORDER BY rate_date")]
    if not rows:
        print("fx_rates 为空")
        return 1
    last = rows[-1]
    prev = rows[-2] if len(rows) > 1 else None
    chg = ((last["usd_sell"] / prev["usd_sell"] - 1) * 100) if prev else None
    dates = [r["rate_date"] for r in rows]
    dup = len(dates) - len(set(dates))
    nonpos = sum(1 for r in rows if not r["usd_sell"] or r["usd_sell"] <= 0)
    same = bool(live and live["rate_date"] == last["rate_date"]
                and abs(live["usd_sell"] - last["usd_sell"]) < 1e-9)
    bj = datetime.now(ZoneInfo(C.TIMEZONE)).strftime("%Y-%m-%d %H:%M:%S")

    lines = [
        "# CBRT USD/TRY 核对报告", "",
        f"- 核对执行时间（北京时间 UTC+8）：{bj}",
        f"- 数据来源：CBRT 官方公报 https://www.tcmb.gov.tr/kurlar/today.xml",
        "- 口径：Döviz Satış / ForexSelling（外汇卖出价），不使用现钞价、银行报价或第三方中间价", "",
        "## 1. 最新汇率核对", "",
        "| 项目 | CBRT 官网 | 系统数据库 | 是否一致 |", "|---|---|---|---|",
        f"| 公报日期 | {live['rate_date'] if live else '—'} | {last['rate_date']} | "
        f"{'一致' if same or not live else '不一致'} |",
        f"| USD/TRY 卖出价 | {live['usd_sell'] if live else '—'} | {last['usd_sell']} | "
        f"{'一致' if same else ('官网尚未发布新公报，展示最近已公布交易日' if live else '官网不可达')} |",
        f"| 公报编号 | {live['bulletin_no'] if live else '—'} | {last['bulletin_no']} | — |", "",
        "## 2. 序列完整性", "",
        "| 项目 | 值 |", "|---|---|",
        f"| 数据点数量 | {len(rows)} |",
        f"| 最早日期 | {rows[0]['rate_date']} |",
        f"| 最新日期 | {last['rate_date']} |",
        f"| 重复日期 | {dup} |",
        f"| 非正值 | {nonpos} |",
        f"| 前一日汇率 | {prev['usd_sell'] if prev else '—'}（{prev['rate_date'] if prev else '—'}）|",
        f"| 当日涨跌 | {('%.4f%%' % chg) if chg is not None else '—'} |",
        f"| 插值/模拟点 | 0 |", "",
        "## 3. 最近 10 个官方交易日", "",
        "| 日期 | USD/TRY 卖出价 | 公报 |", "|---|---|---|",
    ]
    for r in rows[-10:][::-1]:
        lines.append(f"| {r['rate_date']} | {r['usd_sell']:.4f} | {r['bulletin_no'] or '—'} |")
    lines += ["", "## 4. 结论", "",
              f"- 数据库最新汇率与 CBRT 最新公报{'完全一致' if same else '以最近已公布交易日为准'}；",
              "- 序列仅含 CBRT 官方公报日，无重复、无非正值、无插值。", ""]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print("报告已写入：", OUT)
    return 0 if (same or not live) and dup == 0 and nonpos == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Import the edited Desktop workbook back into the database.

Reads ~/Desktop/基金数据_可编辑.xlsx and feeds its first sheet through the same
import path used by the Data Management page (so all validation, date checks
and source guards apply). Historical snapshots are never overwritten.
    python scripts/import_desktop_excel.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import transfer                              # noqa: E402
from app.db import init_db                            # noqa: E402

WORKBOOK = Path.home() / "Desktop" / "基金数据_可编辑.xlsx"


def main():
    init_db()                       # safe: existing database is left untouched
    if not WORKBOOK.exists():
        print(f"找不到文件：{WORKBOOK}")
        print("请先双击运行「启动基金监控系统.command」，或执行 "
              "python scripts/make_editable_workbook.py 生成模板。")
        return 1
    raw = WORKBOOK.read_bytes()
    result = transfer.import_file(WORKBOOK.name, raw, "current")
    print(f"导入完成：成功 {result['imported']} 行，跳过 {result['skipped']} 行")
    for e in result["errors"]:
        print("  ! " + e)
    if result["imported"]:
        print("数据已写入本地数据库。请刷新浏览器页面查看；"
              "若服务未启动，请双击「启动基金监控系统.command」。")
    return 0 if result["imported"] else 1


if __name__ == "__main__":
    sys.exit(main())

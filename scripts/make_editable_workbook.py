"""Create the double-clickable editable workbook on the Desktop.

Only the '当前数据' sheet is meant to be edited; the second sheet explains
each column. Re-run to regenerate a clean copy of the current database values:
    python scripts/make_editable_workbook.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import transfer                              # noqa: E402

OUT = Path.home() / "Desktop" / "基金数据_可编辑.xlsx"

HELP = [
    ("fund_code", "基金代码：必填，用于匹配系统里的基金。不要在 Excel 里改代码；请用 Data Management 页面改。"),
    ("fund_name", "正式登记名称：不要用展示简称覆盖它。"),
    ("display_name", "展示简称：总览页和基金列表显示的名字，如 Rota / MG 港湾 / 帕莎 / STAG（VC）。"),
    ("official_name", "正式登记名称（与 fund_name 保持一致）。"),
    ("management_company", "基金管理公司名称。"),
    ("display_order", "展示顺序：数字，默认 RAA=1、NGC=2、BRE=3、SSR=4。"),
    ("data_date", "基金数据日期：必填 YYYY-MM-DD，是官方数据实际对应的估值日期，不能留空，也不能用系统更新时间代替。"),
    ("source", "来源：Rota Portfoy / Anatolia Portfoy / Atlas Portfoy / Astra Portföy / QInvest；按数据实际出处填写。TEFAS 目前只作官方入口，不作为已确认来源。"),
    ("last_price", "单位净值 (TL)"),
    ("shares", "基金份额"),
    ("total_value", "基金总规模 (TL)"),
    ("investors", "投资者人数"),
    ("market_share", "市场份额，按百分数数值填写（0,17 表示 0,17%）"),
    ("category_degree", "近一年类别排名，文本，如 71/335"),
    ("daily_return", "日收益率，百分数数值（1,47 表示 +1,47%，负数写 -0,0002）"),
    ("monthly_return", "月收益率，同上；不同官网披露周期不同，不得混用口径"),
    ("ytd_return", "年初至今收益率，同上；官网未披露请留空，页面显示 —，不要填 0"),
    ("yearly_return", "近一年收益率，同上；官网未披露请留空"),
    ("allocation", "资产配置：JSON 文本，分类名称按来源官网原文。不得为凑满 100% 调整数字。"),
    ("manager_url / fund_url / tefas_url / kap_url", "四只基金各自的官方入口网址；TEFAS 链接只作入口，不代表已确认可用数据来源。"),
    ("tefas_status", "该基金 TEFAS 交易/披露状态的如实说明。"),
    ("", ""),
    ("怎么生效", "改完保存本文件 → 双击桌面「导入我改好的数据.command」→ 刷新浏览器页面。"),
    ("会覆盖历史吗", "不会。导入按新增快照处理，旧记录完整保留，可在 Data Management → 历史数据 查看。"),
    ("改页面的设计", "本文件只改数据。改颜色、字体、间距、布局请用桌面「页面设计_可编辑.css」，改完双击「应用我的页面设计.command」。"),
    ("改错了怎么办", "重新生成本文件：python scripts/make_editable_workbook.py；或在 Data Management 里直接改回并锁定。"),
]


def main():
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    rows = transfer._datasets()["current"]
    wb = Workbook()
    ws = wb.active
    ws.title = "当前数据"
    ws.append(transfer.CURRENT_COLUMNS)
    for r in rows:
        ws.append([r.get(c) for c in transfer.CURRENT_COLUMNS])
    head = PatternFill("solid", fgColor="12305B")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = head
        cell.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "A2"
    for col in ws.columns:
        width = max(13, min(46, max(len(str(c.value or "")) for c in col) + 3))
        ws.column_dimensions[col[0].column_letter].width = width

    hs = wb.create_sheet("填写说明")
    hs.append(["字段 / 事项", "说明"])
    for k, v in HELP:
        hs.append([k, v])
    for cell in hs[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = head
    hs.column_dimensions["A"].width = 22
    hs.column_dimensions["B"].width = 96
    for row in hs.iter_rows(min_row=2):
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
    hs.freeze_panes = "A2"

    wb.active = 0
    wb.save(OUT)
    print(f"written: {OUT}  ({len(rows)} funds)")


if __name__ == "__main__":
    main()

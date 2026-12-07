"""Rota Portfoy collector (RAA).

Works against the official site only:
  * fund page  -> unit price, total value, four disclosed returns,
                  asset allocation, disclosed data date
  * /api/Fon/GetFundDataByDatePeriod?fundCode=RAA&period=5
              -> ~1 year of REAL historical unit NAV (not returns)

No value is computed, estimated or copied from another fund.
"""
from __future__ import annotations

import re
from html import unescape

import config as C
from app.store import to_float
from collectors.base import (
    CollectError, CollectResult, ParseError, http_get, http_json,
    parse_long_english_date, parse_turkish_date,
)

RETURN_LABELS = {
    "Daily Return": "daily_return",
    "Monthly Return": "monthly_return",
    "YTD Return": "ytd_return",
    "Yearly Return": "yearly_return",   # official wording, NOT relabelled as TEFAS 1Y
}


class RotaCollector:
    source = "Rota Portfoy"
    fund_code = "RAA"

    def fetch(self) -> CollectResult:
        html = http_get(C.ROTA_FUND_URL)
        page = unescape(html)
        values: dict = {}

        price = re.search(r"Fund Share Price</dt>\s*<dd[^>]*>\s*\u20ba?\s*([\d.,]+)", page)
        total = re.search(r"Total Value</dt>\s*<dd[^>]*>\s*\u20ba?\s*([\d.,]+)", page)
        if not price or not total:
            raise ParseError("Rota 页面未找到 Fund Share Price / Total Value")
        values["last_price"] = to_float(price.group(1))
        values["total_value"] = to_float(total.group(1))

        for label, key in RETURN_LABELS.items():
            m = re.search(
                re.escape(label) + r"</div>.{0,1600}?([+\-]?\s*%\s*[\d.,]+)",
                page, re.S,
            )
            values[key] = to_float(m.group(1)) if m else None

        date_m = re.search(r'id="fund-detail-date"[^>]*>([^<]+)', page)
        data_date = parse_long_english_date(date_m.group(1)) if date_m else None
        if not data_date:
            raise ParseError("Rota 页面未找到可解析的数据日期")

        allocation = self._allocation(page)
        nav = self.fetch_nav()
        notes = [
            "收益率按 Rota 官网原始口径：Daily / Monthly / YTD / Yearly Return",
            "Shares、Number of Investors、Market Share、Category Degree 由 TEFAS 补充接口提供，本采集器不生成这些值",
        ]
        return CollectResult(
            fund_code=self.fund_code, source=self.source, data_date=data_date,
            values=values, allocation=allocation, nav=nav, notes=notes,
        )

    def _allocation(self, page: str) -> list[dict]:
        labels_m = re.search(r"labels:\s*\[([^\]]+)\]", page)
        data_m = re.search(r"data:\s*\[([\d.,\s]+)\]", page)
        if not labels_m or not data_m:
            raise ParseError("Rota 页面未找到资产配置数组")
        labels = re.findall(r'"([^"]+)"', labels_m.group(1))
        numbers = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", data_m.group(1))]
        if len(labels) != len(numbers) or not labels:
            raise ParseError("Rota 资产配置名称与占比数量不一致")
        return [
            {"asset_class": name,
             "percentage": pct,
             "color": C.ASSET_COLORS.get(name, C.FALLBACK_COLORS[i % len(C.FALLBACK_COLORS)])}
            for i, (name, pct) in enumerate(zip(labels, numbers))
        ]

    def fetch_nav(self) -> list[dict]:
        """period=5 is the official 'last 1 year' series of unit NAV values."""
        payload = http_json(C.ROTA_NAV_API, {"fundCode": self.fund_code, "period": "5"})
        if payload.get("status") != 200 or not isinstance(payload.get("data"), list):
            raise ParseError("Rota 历史净值接口未返回有效数据")
        rows = []
        for item in payload["data"]:
            date = parse_turkish_date(item.get("date", ""))
            value = item.get("value")
            if date and isinstance(value, (int, float)):
                rows.append({"date": date, "value": float(value)})
        if not rows:
            raise ParseError("Rota 历史净值接口返回空序列")
        return rows


def fetch_supplement_from_tefas(code: str) -> dict:
    """Placeholder for the dedicated TEFAS supplement interface.

    Rota does not publish Shares / Investors / Market Share / Category Degree.
    A separate official TEFAS channel is required; while TEFAS is blocked this
    returns an empty dict so the caller keeps missing values as NULL ("—").
    """
    return {}

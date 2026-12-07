"""TEFAS collector (NGC / BRE / SSR).

CURRENT TECHNICAL LIMITATION (verified 2026-12-01):
  * The site's former public JSON endpoints under /api/DB/* are retired.
    The API gateway answers ERR-002 "ApiProxy is not found for related URL
    (/uga/fonbilgilendirme/portal/service/<method>)" for every known method.
  * https://www.tefas.gov.tr/en/fund-detailed-analysis/<CODE> and the site
    root both answer "Request Rejected" (WAF / support-ID page) to ordinary
    HTTP clients AND to a real headless Chrome from this machine.

Therefore the collector performs a genuine request, fails honestly, and NEVER
fabricates values. Two supported recovery paths are provided:
  1. A locally saved OFFICIAL TEFAS page at data/manual/tefas/<CODE>.html
     (File > Save Page As in a browser that can reach the site) is parsed by
     the same parser below. It is still TEFAS official data, not third-party.
  2. The Data Management page accepts CSV/Excel import of official values.

If TEFAS later opens an API or lifts the restriction, only this module needs
to change; the rest of the system is source-agnostic.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

import config as C
from app.store import to_float
from collectors.base import (
    CollectError, CollectResult, ParseError, SourceBlocked, http_get, text_of,
)

KNOWN_RETIRED_METHODS = [
    "BindHistoryInfo", "BindHistoryAllocation", "BindFundInfo",
    "GetFundInfo", "BindFundDetail", "BindFundPrice",
]


class TefasCollector:
    source = "TEFAS"

    def __init__(self, code: str):
        self.code = code.upper()

    def fetch(self) -> CollectResult:
        manual = C.MANUAL_TEFAS_DIR / f"{self.code}.html"
        meta_path = C.MANUAL_TEFAS_DIR / f"{self.code}.meta.json"
        if manual.exists():
            if not meta_path.exists():
                raise ParseError(
                    "找到本地 TEFAS 官方页面，但缺少 <CODE>.meta.json。"
                    '请在其中写明 {"data_date": "YYYY-MM-DD"} 作为基金估值日期；'
                    "系统不会把取数日期当作估值日期。"
                )
            try:
                data_date = json.loads(meta_path.read_text(encoding="utf-8"))["data_date"]
                datetime.strptime(data_date, "%Y-%m-%d")
            except Exception as exc:
                raise ParseError(f"meta.json 的 data_date 无效：{exc}") from exc
            html = manual.read_text(encoding="utf-8", errors="replace")
            return self._parse(html, data_date, "解析本地保存的 TEFAS 官方页面")

        url = C.TEFAS_DETAIL_URL.format(code=self.code)
        try:
            html = http_get(url, extra_headers={"Referer": "https://www.tefas.gov.tr/en"})
        except SourceBlocked as exc:
            raise SourceBlocked(
                f"TEFAS 详情页被 WAF 拦截（{exc}）。已探测的官方 API 方法 "
                f"{', '.join(KNOWN_RETIRED_METHODS)} 均返回 ERR-002/404（接口已下线）。"
                "本次不写入任何数据，保留上一次成功记录。"
            ) from exc
        except CollectError as exc:
            raise CollectError(f"TEFAS 请求失败：{exc}") from exc
        return self._parse(html, None, "TEFAS 官网详情页 HTTP 响应")

    def probe_api(self) -> dict:
        """Document the current state of the retired official API."""
        results = {}
        for method in KNOWN_RETIRED_METHODS:
            try:
                http_get(C.TEFAS_API_BASE + method, params={"fonkod": self.code},
                         retries=1, timeout=10,
                         extra_headers={"Accept": "application/json"})
                results[method] = "200 (structure changed - parser needs review)"
            except CollectError as exc:
                results[method] = str(exc)[:160]
        return results

    def _parse(self, html: str, data_date: str | None, note: str) -> CollectResult:
        """Parse the official detail page. Tolerant to markup, strict on values."""
        text = text_of(html)
        if "Request Rejected" in text:
            raise SourceBlocked("本地文件是 WAF 拦截页，不是有效的 TEFAS 官方页面")

        def grab(pattern, cast=to_float):
            m = re.search(pattern, text, re.I)
            return cast(m.group(1).strip()) if m else None

        values = {
            "last_price": grab(r"Last Price \(TL\)\s+([\d.,]+)"),
            "shares": grab(r"Shares \(Number\)\s+([\d.,]+)"),
            "total_value": grab(r"Fund Total Value \(TL\)\s+([\d.,]+)"),
            "category_degree": grab(r"Last 1 Year Category Degree\s+([\w\-/]+)", str),
            "investors": grab(r"Number of Investors\s+([\d.,]+)"),
            "market_share": grab(r"Market Share\s+%?([\d.,]+)"),
            "daily_return": grab(r"Daily Return \(%\)\s+%?(-?[\d.,]+)"),
            # Official TEFAS wording is "Last 1 Month Return"; it is mapped
            # explicitly and never silently equated with other YTD figures.
            "monthly_return": grab(r"Last 1 Month Return\s+%?(-?[\d.,]+)"),
            "ytd_return": None,       # TEFAS detail page does not publish YTD
            "yearly_return": grab(r"Last 1 Year Return\s+%?(-?[\d.,]+)"),
        }
        if values["last_price"] is None:
            raise ParseError("TEFAS 页面未解析出 Last Price，拒绝写入不完整数据")

        allocation = []
        for name, pct in re.findall(
            r"([A-Za-z][A-Za-z ()]+?)\s+([\d.,]+)%\s*(?=[A-Z]|$)", text
        ):
            name = name.strip()
            if any(k in name.lower() for k in ["real estate", "lease", "deposit", "participation", "bond", "equity"]):
                allocation.append({
                    "asset_class": name,
                    "percentage": to_float(pct),
                    "color": C.ASSET_COLORS.get(name, C.FALLBACK_COLORS[len(allocation) % 4]),
                })

        if not data_date:
            # The live page exposes no reliable "as of" date in its text.
            # Never substitute the retrieval date for the valuation date.
            raise ParseError(
                "TEFAS 官网页面未提供可核实的估值日期。为避免把取数日期误当成"
                "基金数据日期，本次不自动写入；请通过 Data Management 导入并指定"
                "data_date，或使用本地官方页面 + meta.json。"
            )
        return CollectResult(
            fund_code=self.code, source=self.source, data_date=data_date,
            values=values, allocation=allocation,
            notes=[note,
                   "收益率口径：Daily Return (%) / Last 1 Month Return / "
                   "Last 1 Year Return；TEFAS 页面未披露 YTD",
                   "资产配置按 TEFAS 披露分类，不合并、不穿透、不转换"],
        )

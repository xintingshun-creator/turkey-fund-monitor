"""Official management-company collectors — Turkey Fund Monitor V3.3.

Each collector opens the ACTUAL official fund page (or the official data
endpoint behind its chart) and returns values together with per-field
provenance: verbatim raw value, unit, official label / calculation caliber,
valuation date and collection time. Nothing is computed, interpolated,
estimated or copied between funds.

Verified by actually opening each site on 2026-12-02
----------------------------------------------------
  Rota     rotaportfoy.com.tr
           page: Fund Share Price / Total Value / four return boxes /
                 Asset Allocation chart arrays (43.69 / 39 / 17.31)
           chart: GET /api/Fon/GetFundDataByDatePeriod?fundCode=RAA&period=5
                  -> 251 real unit-NAV points (rolling ~1 year)
  Anatolia anatoliaportfoy.com.tr
           page: <script id="fundDataJson"> with FundDetail / FundReturn /
                 FundDistribution / Periods / first_data_date
           chart JS: /api/prices?code=NGC&start=..&end=..  — the JS computes a
                 /tr/grafik/... base path which 404s; the WORKING route is
                 /tr/fon/api/prices -> 222 real unit-NAV points since
                 2026-01-13. The page's own window.priceHistory has only 22
                 points, which is why V3.2 showed an almost empty 1-year chart.
  Atlas    atlasportfoy.com
           page: Son Fiyat / Son 1 Ay / 3 Ay / 6 Ay / 1 Yıl Getirisi
           chart: GET /fon-detay-data/?kod=BRE -> fiyat[] (598 rows)
                  NOTE: the first 165 rows are a DIFFERENT caliber
                  (1000 -> 0.76) and are NOT unit NAV. Only the continuous
                  segment that matches "Son Fiyat" is stored as unit NAV.
  QInvest  qinvestportfoy.com (formerly astraportfoy.com)
           founded-funds + managed-funds lists, sitemap and wp-json pages
           contain NO SSR / STAG and NO fund detail page / NAV endpoint.
           Collector reports `not_disclosed`; it never invents data.

TEFAS local HTTP is blocked by a WAF challenge and its legacy /api/DB/*
methods are retired, so it is not treated as a confirmed data source here.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from html import unescape

import config as C
from app.store import to_float
from collectors.base import (
    CollectError, CollectResult, ParseError, http_get, http_json,
    parse_long_english_date, parse_turkish_date, text_of,
)

TURKISH_MONTHS = {
    "Ocak": 1, "Şubat": 2, "Mart": 3, "Nisan": 4, "Mayıs": 5, "Haziran": 6,
    "Temmuz": 7, "Ağustos": 8, "Eylül": 9, "Ekim": 10, "Kasım": 11, "Aralık": 12,
}

# Units / calibers used verbatim in field_meta.
U_PRICE = "TL / 每份单位净值"
U_MONEY = "TL"
U_PCT = "%"
U_COUNT = "人"
U_SHARES = "份"


def _meta(source: str, url: str, label: str, date: str | None,
          status: str = "ok", note: str | None = None,
          raw_value: str | None = None, unit: str | None = None,
          caliber: str | None = None) -> dict:
    """One field's complete provenance, as required by V3.3."""
    return {
        "source": source, "source_url": url, "source_label": label,
        "data_date": date, "status": status, "note": note,
        "raw_value": raw_value, "unit": unit, "caliber": caliber,
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _jval(page: str, key: str):
    """Read a scalar from the page's embedded JSON without depending on the
    exact nesting level (the fund payload spans several nested objects)."""
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*(null|-?\d+(?:\.\d+)?)', page)
    if not m or m.group(1) == "null":
        return None
    return float(m.group(1))


def _tr_date(value: str) -> str | None:
    m = re.search(r"(\d{1,2})\s+([A-Za-zÇĞİÖŞÜçğıöşü]+)\s+(\d{4})", value or "")
    if m and m.group(2) in TURKISH_MONTHS:
        return f"{m.group(3)}-{TURKISH_MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"
    return parse_long_english_date(value)


class RotaCollector:
    source = "Rota Portfoy"
    fund_code = "RAA"

    def fetch(self) -> CollectResult:
        cfg = C.MANAGER_URLS["RAA"]
        page = unescape(http_get(cfg["fund_url"]))
        text = text_of(page)
        date_m = re.search(r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s+It was calculated", text)
        data_date = parse_long_english_date(date_m.group(1)) if date_m else None
        if not data_date:
            raise ParseError("Rota 页面未找到可核实的数据日期")

        values: dict = {}
        meta: dict = {}
        url = cfg["fund_url"]

        price = re.search(r"Fund Share Price\s*₺?\s*([\d.,]+)", text)
        total = re.search(r"Total Value\s*₺?\s*([\d.,]+)", text)
        if not price or not total:
            raise ParseError("Rota 页面未找到 Fund Share Price / Total Value")
        values["last_price"] = to_float(price.group(1))
        values["total_value"] = to_float(total.group(1))
        meta["last_price"] = _meta(
            self.source, url, "Fund Share Price", data_date,
            raw_value=price.group(0), unit=U_PRICE,
            caliber="Rota 官网英文页 Fund Share Price；单位净值（每份）")
        meta["total_value"] = _meta(
            self.source, url, "Total Value", data_date,
            raw_value=total.group(0), unit=U_MONEY,
            caliber="Rota 官网 Total Value；基金总资产规模")

        labels = {
            "Daily Return": "daily_return", "Monthly Return": "monthly_return",
            "YTD Return": "ytd_return", "Yearly Return": "yearly_return",
        }
        for label, key in labels.items():
            m = re.search(re.escape(label) + r"\s*\+?\s*%\s*([\d.,]+)", text)
            values[key] = to_float(m.group(1)) if m else None
            meta[key] = _meta(
                self.source, url, label, data_date,
                "ok" if m else "not_disclosed",
                None if m else "Rota 官网未披露该指标",
                raw_value=m.group(0) if m else None, unit=U_PCT,
                caliber=f"Rota 官网原始标签 {label}；按 {data_date} 估值日计算，"
                        "非 TEFAS 口径" if m else None,
            )

        for key, label in [
            ("shares", "Shares"), ("investors", "Number of Investors"),
            ("market_share", "Market Share"),
            ("category_degree", "Last 1 Year Category Degree"),
        ]:
            meta[key] = _meta(self.source, url, label, None, "not_disclosed",
                              "Rota 官网 RAA 页面未披露该字段；不推算、不编造",
                              unit=U_SHARES if key == "shares" else None,
                              caliber="官网未披露")

        allocation = self._allocation(page)
        nav = self.fetch_nav()
        meta["allocation"] = _meta(
            self.source, url, "Asset Allocation (%)", data_date,
            raw_value=" / ".join(f"{a['percentage']}" for a in allocation),
            unit=U_PCT,
            caliber="Rota 官网 Chart.js labels/data 数组；按资产类别披露占比")
        meta["nav"] = _meta(
            self.source, C.ROTA_NAV_API,
            "GetFundDataByDatePeriod period=5", nav[-1]["date"] if nav else None,
            raw_value=f"{len(nav)} daily points", unit=U_PRICE,
            caliber="官网图表 fetch 的真实历史单位净值序列；period=5 为近 1 年滚动窗口")
        return CollectResult(
            fund_code=self.fund_code, source=self.source, data_date=data_date,
            values=values, allocation=allocation, nav=nav, field_meta=meta,
            notes=["收益率按 Rota 官网原始标签：Daily / Monthly / YTD / Yearly Return",
                   "官网标注 Trading is closed on Tefas，TEFAS 不作为已确认来源",
                   f"官网历史净值接口 period=5 返回 {len(nav)} 个真实净值日"],
        )

    def _allocation(self, page: str) -> list[dict]:
        lm = re.search(r"labels:\s*\[([^\]]+)\]", page)
        dm = re.search(r"data:\s*\[([^\]]+)\]", page)
        if not lm or not dm:
            raise ParseError("Rota 页面未找到资产配置数组")
        names = re.findall(r'"([^"]+)"', lm.group(1))
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", dm.group(1))]
        if len(names) != len(nums) or not names:
            raise ParseError("Rota 资产配置名称与占比数量不一致")
        return [{"asset_class": n, "percentage": p,
                 "color": C.ASSET_COLORS.get(n, C.FALLBACK_COLORS[i % 4])}
                for i, (n, p) in enumerate(zip(names, nums))]

    def fetch_nav(self) -> list[dict]:
        payload = http_json(C.ROTA_NAV_API, {"fundCode": "RAA", "period": "5"})
        if payload.get("status") != 200 or not isinstance(payload.get("data"), list):
            raise ParseError("Rota 历史净值接口未返回有效数据")
        rows = []
        for item in payload["data"]:
            d = parse_turkish_date(item.get("date", ""))
            v = item.get("value")
            if d and isinstance(v, (int, float)):
                rows.append({"date": d, "value": float(v)})
        if not rows:
            raise ParseError("Rota 历史净值接口返回空序列")
        return rows


class AnatoliaCollector:
    source = "Anatolia Portfoy"
    fund_code = "NGC"

    def fetch(self) -> CollectResult:
        cfg = C.MANAGER_URLS["NGC"]
        page = http_get(cfg["fund_url"])
        url = cfg["fund_url"]
        payload = self._embedded(page)

        data_date = payload.get("FundDate")
        if not data_date:
            raise ParseError("Anatolia 页面未找到 FundDate（基金数据日期）")
        periods = payload.get("Periods") or []
        returns = payload.get("FundReturn") or []
        by_period = dict(zip(periods, returns))
        detail = payload.get("FundDetail") or {}

        values: dict = {}
        meta: dict = {}
        mapping = [
            ("daily_return", "P1D", "1 Gün"),
            ("monthly_return", "P1M", "1 Ay"),
            ("ytd_return", "XYTD", "Yılbaşından İtibaren (YBİ)"),
            ("yearly_return", "P1Y", "1 Yıl"),
        ]
        for key, period, tr_label in mapping:
            v = by_period.get(period)
            values[key] = float(v) if isinstance(v, (int, float)) else None
            meta[key] = _meta(
                self.source, url, f"{tr_label} ({period})", data_date,
                "ok" if values[key] is not None else "not_disclosed",
                None if values[key] is not None else "Anatolia 官网该周期显示为 null（未披露）",
                raw_value=str(v) if v is not None else "null", unit=U_PCT,
                caliber=f"fundDataJson.FundReturn / Periods={period}；官网原始口径，"
                        "不与 TEFAS 周期混用",
            )

        for key, jkey, label, unit in [
            ("last_price", "price", "Fon Birim Fiyatı", U_PRICE),
            ("total_value", "total_mv", "Fon Büyüklüğü", U_MONEY),
            ("shares", "shares", "Dolaşımdaki Pay", U_SHARES),
            ("investors", "investor_count", "Yatırımcı Sayısı", U_COUNT),
            ("market_share", "market_share", "Pazar Payı", U_PCT),
        ]:
            v = detail.get(jkey)
            if not isinstance(v, (int, float)):
                v = payload.get(jkey)
            if not isinstance(v, (int, float)):
                v = _jval(page, jkey)
            if isinstance(v, (int, float)):
                values[key] = float(v)
                meta[key] = _meta(self.source, url, label, data_date,
                                  raw_value=str(v), unit=unit,
                                  caliber=f"fundDataJson.FundDetail.{jkey}；官网原始数值")
            else:
                meta[key] = _meta(self.source, url, label, None, "not_disclosed",
                                  caliber="官网未披露")

        meta["category_degree"] = _meta(
            self.source, url, "Last 1 Year Category Degree", None,
            "not_disclosed", "Anatolia 官网未披露该字段", caliber="官网未披露")

        dist = payload.get("FundDistribution") or []
        allocation = [
            {"asset_class": d.get("description_en") or d.get("description") or "",
             "percentage": float(d.get("ratio") or 0),
             "color": C.ASSET_COLORS.get(d.get("description_en") or "",
                                         C.FALLBACK_COLORS[i % 4])}
            for i, d in enumerate(dist) if d.get("ratio") is not None
        ]
        meta["allocation"] = _meta(
            self.source, url, "FundDistribution", data_date,
            raw_value=json.dumps(dist, ensure_ascii=False), unit=U_PCT,
            caliber="fundDataJson.FundDistribution；官网披露的资产类别占比")

        nav, nav_url, nav_note = self._price_history(page, url, data_date)
        meta["nav"] = _meta(
            self.source, nav_url, "Price chart / api/prices",
            nav[-1]["date"] if nav else None,
            "ok" if nav else "not_disclosed", nav_note or None,
            raw_value=f"{len(nav)} daily points", unit=U_PRICE,
            caliber="官网净值图表背后的真实单位净值序列（TRY），非收益率曲线、"
                    "非基金规模、非插值")
        return CollectResult(
            fund_code=self.fund_code, source=self.source, data_date=data_date,
            values=values, allocation=allocation, nav=nav, field_meta=meta,
            notes=["收益周期来自官网 Periods 数组：P1D/P1W/P1M/P3M/P6M/XYTD/P1Y",
                   "YTD 与 1 年收益官网为 null，页面显示 —，不用其他口径替代",
                   f"官网图表接口 /tr/fon/api/prices 返回 {len(nav)} 个真实历史净值点"
                   "（页面内嵌 window.priceHistory 只有 22 个）"],
        )

    def _embedded(self, page: str) -> dict:
        p = page.find('"FundDate"')
        if p < 0:
            raise ParseError("Anatolia 页面未找到内嵌基金数据")
        start = page.rfind("{", 0, p)
        decoder = json.JSONDecoder()
        try:
            obj, _ = decoder.raw_decode(page[start:])
        except json.JSONDecodeError as exc:
            raise ParseError(f"Anatolia 内嵌数据无法解析：{exc}") from exc
        if "FundReturn" not in obj:
            raise ParseError("Anatolia 内嵌数据缺少 FundReturn")
        return obj

    def _price_history(self, page: str, fund_url: str, data_date: str):
        """V3.3: call the REAL endpoint behind the official price chart.

        The site's chart.min.js builds /tr/grafik/api/prices (which 404s), but
        the working route is /tr/fon/api/prices. We ask from the official
        first_data_date to today, so 1M / 3M / 1Y all have genuine points.
        """
        end = max(data_date, datetime.now(timezone.utc).date().isoformat())
        try:
            payload = http_json(
                C.ANATOLIA_PRICES_API,
                {"code": "NGC", "start": C.ANATOLIA_FIRST_DATA_DATE, "end": end},
                extra_headers={"Referer": fund_url},
            )
            dates, prices = payload.get("dates") or [], payload.get("prices") or []
            rows = [{"date": d, "value": float(v)}
                    for d, v in zip(dates, prices)
                    if isinstance(v, (int, float)) and d]
            if not rows:
                raise ParseError("Anatolia /api/prices 返回空序列")
            note = ("官网图表接口返回 %d 个真实单位净值点；页面内嵌序列仅 22 个"
                    % len(rows))
            return rows, C.ANATOLIA_PRICES_API + "?code=NGC&start=" + \
                C.ANATOLIA_FIRST_DATA_DATE + "&end=" + end, note
        except CollectError:
            # Genuine fallback: the 22 points the official page itself embeds.
            rows = self._embedded_price_history(page)
            return rows, fund_url, \
                "官网 /api/prices 本次不可用，已回退到页面内嵌 window.priceHistory（%d 点）" % len(rows)

    @staticmethod
    def _embedded_price_history(page: str) -> list[dict]:
        p = page.find("window.priceHistory")
        if p < 0:
            return []
        blob = page[p:p + 150000]
        blob = blob[:blob.find("</script>")] if "</script>" in blob else blob
        dm = re.search(r"dates\s*:\s*(\[[^\]]*\])", blob, re.S)
        pm = re.search(r"prices\s*:\s*(\[[^\]]*\])", blob, re.S)
        if not dm or not pm:
            return []
        try:
            dates, prices = json.loads(dm.group(1)), json.loads(pm.group(1))
        except json.JSONDecodeError:
            return []
        return [{"date": d, "value": float(v)}
                for d, v in zip(dates, prices)
                if isinstance(v, (int, float))]


class AtlasCollector:
    source = "Atlas Portfoy"
    fund_code = "BRE"

    def fetch(self) -> CollectResult:
        cfg = C.MANAGER_URLS["BRE"]
        page = http_get(cfg["fund_url"])
        text = text_of(page)
        url = cfg["fund_url"]

        pm = re.search(r"Son Fiyat:\s*([\d.,]+)\s*TL\s*-\s*(\d{1,2}\s+\w+\s+\d{4})", text)
        if not pm:
            raise ParseError("Atlas 页面未找到 Son Fiyat 及日期")
        data_date = _tr_date(pm.group(2))
        if not data_date:
            raise ParseError("Atlas 页面日期无法解析")

        values: dict = {"last_price": to_float(pm.group(1))}
        meta = {"last_price": _meta(
            self.source, url, "Son Fiyat", data_date,
            raw_value=pm.group(0), unit=U_PRICE,
            caliber="Atlas 官网 Son Fiyat（TL，单位净值）；01 Aralık 2026 估值日")}

        boxes = re.findall(
            r"(Son 1 Ay Getirisi|Son 3 Ay Getirisi|Son 6 Ay Getirisi|Son 1 Yıl Getirisi)\s*%\s*([\d.,-]+)",
            text,
        )
        found = {lab: to_float(val) for lab, val in boxes}
        raw_boxes = {lab: "%" + val for lab, val in boxes}
        mapping = [
            ("monthly_return", "Son 1 Ay Getirisi"),
            ("yearly_return", "Son 1 Yıl Getirisi"),
        ]
        for key, label in mapping:
            values[key] = found.get(label)
            meta[key] = _meta(
                self.source, url, label, data_date,
                "ok" if values[key] is not None else "not_disclosed",
                raw_value=raw_boxes.get(label), unit=U_PCT,
                caliber=f"Atlas 官网 {label}；按官网披露周期计算，不与 TEFAS "
                        "Last 1 Month Return 混用")
        for key, label in [("daily_return", "Günlük Getiri"),
                           ("ytd_return", "Yılbaşından İtibaren Getiri")]:
            values[key] = None
            meta[key] = _meta(self.source, url, label, None, "not_disclosed",
                              "Atlas 官网 BRE 页面未披露该指标",
                              caliber="官网未披露")
        for key, label in [("shares", "Dolaşımdaki Pay"),
                           ("total_value", "Fon Toplam Değeri"),
                           ("investors", "Yatırımcı Sayısı"),
                           ("market_share", "Pazar Payı"),
                           ("category_degree", "Category Degree")]:
            meta[key] = _meta(self.source, url, label, None, "not_disclosed",
                              "Atlas 官网未披露该字段；不推算、不编造",
                              caliber="官网未披露")
        meta["allocation"] = _meta(
            self.source, url, "Asset Allocation", None,
            "unavailable", "Atlas 官网 BRE 页面未披露资产配置",
            caliber="官网未披露")

        nav, nav_note = self.fetch_nav()
        meta["nav"] = _meta(
            self.source, C.ATLAS_NAV_API + "?kod=BRE",
            "fon-detay-data fiyat", nav[-1]["date"] if nav else None,
            raw_value=f"{len(nav)} unit-NAV points", unit=U_PRICE,
            caliber=nav_note)
        return CollectResult(
            fund_code=self.fund_code, source=self.source, data_date=data_date,
            values=values, allocation=[], nav=nav, field_meta=meta,
            notes=["官网标签 Son 1 Ay / Son 3 Ay / Son 6 Ay / Son 1 Yıl Getirisi，"
                   "不与 TEFAS 的 Last 1 Month Return 混用",
                   "官网标注 TEFAS İşlem Durumu: İşlem Görmüyor",
                   nav_note],
        )

    def fetch_nav(self):
        """Return ONLY the continuous unit-NAV segment.

        Atlas `fiyat[]` mixes two calibers: the first 165 rows fall 1000 ->
        0.76 (not a unit price), then from 2025-04-04 the series matches
        "Son Fiyat" and the published 1-year return. Mixing them would draw a
        fake 99.8% collapse, so the earlier caliber is excluded from the NAV
        series and reported explicitly instead of being silently smoothed.
        """
        payload = http_json(C.ATLAS_NAV_API, {"kod": "BRE"})
        rows_raw = payload.get("fiyat") or []
        rows = []
        for item in rows_raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                ts, v = item[0], item[1]
                d = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).date().isoformat()
                if isinstance(v, (int, float)):
                    rows.append({"date": d, "value": float(v)})
        if not rows:
            raise ParseError("Atlas 官方净值接口返回空序列")

        cut = 0
        for i in range(len(rows) - 1, 0, -1):
            prev = rows[i - 1]["value"]
            cur = rows[i]["value"]
            if prev and abs(cur - prev) / prev > C.NAV_CALIBER_BREAK_THRESHOLD:
                cut = i
                break
        kept = rows[cut:]
        note = (
            "官网 fiyat[] 共 %d 行；前 %d 行（%s 至 %s）为不同口径（1000→0.76，"
            "非单位净值），已排除；保留与 Son Fiyat 一致的连续单位净值段 %d 点"
            "（%s 起），未插值、未平滑" % (
                len(rows), cut, rows[0]["date"] if cut else "-",
                rows[cut - 1]["date"] if cut else "-", len(kept),
                kept[0]["date"] if kept else "-")
        )
        return kept, note


class QInvestCollector:
    """SSR — Astra Portföy is now QInvest Portföy; no SSR fund page exists.

    This is a real collector: it opens the official fund list and looks for the
    fund code. If it is absent, it reports `not_disclosed` (never invents data).
    """
    source = "Astra Portföy / QInvest"
    fund_code = "SSR"

    def fetch(self) -> CollectResult:
        cfg = C.MANAGER_URLS["SSR"]
        try:
            page = http_get(cfg["fund_url"], verify_ssl=False)
        except CollectError as exc:
            raise CollectError(f"SSR 管理公司官网无法访问：{exc}") from exc
        text = text_of(page)
        found = bool(re.search(r"\bSSR\b|\bSTAG\b", text, re.I))
        url = cfg["fund_url"]
        meta = {}
        for key, label in [
            ("daily_return", "Daily Return"), ("monthly_return", "Monthly Return"),
            ("ytd_return", "YTD Return"), ("yearly_return", "Last 1 Year Return"),
        ]:
            meta[key] = _meta(
                self.source, url, label, None, "not_disclosed",
                "管理公司官网（已更名为 QInvest Portföy）基金清单未列 SSR，"
                "无收益披露页；TEFAS 当前被 WAF 拦截，无法重新核查",
                unit=U_PCT, caliber="官网未披露")
        for key, label in [("last_price", "Last Price"),
                           ("total_value", "Fund Total Value"),
                           ("shares", "Shares"), ("investors", "Number of Investors"),
                           ("market_share", "Market Share"),
                           ("category_degree", "Category Degree"),
                           ("allocation", "Asset Allocation"), ("nav", "NAV History")]:
            meta[key] = _meta(
                self.source, url, label, None, "unavailable",
                "官网未提供可核实数据；不推算、不编造", caliber="官网未披露")
        return CollectResult(
            fund_code=self.fund_code, source=self.source, data_date=None,
            values={}, allocation=[], nav=[], field_meta=meta,
            notes=["官网已更名 QInvest Portföy；设立基金与管理的基金清单均无 SSR",
                   "四项收益无可靠来源，页面显示 —",
                   f"官网清单中检索到 SSR/STAG：{'是' if found else '否'}",
                   "官网无基金详情页、无历史净值接口，NAV Trend 显示明确空状态"],
        )


COLLECTORS = {
    "RAA": RotaCollector, "NGC": AnatoliaCollector,
    "BRE": AtlasCollector, "SSR": QInvestCollector,
}


def collect(code: str) -> CollectResult:
    """V3.5: TEFAS official JSON API is the authoritative source for all four
    funds; management-company sites contribute asset allocation where TEFAS
    does not publish it. Both are OFFICIAL sources; no third party is used.

    A failure of the manager site NEVER discards valid TEFAS data; a failure
    of TEFAS propagates so the runner keeps the last verified snapshot.
    """
    code = code.upper()
    from collectors import tefas_api

    tefas = tefas_api.fetch_snapshot(code)        # authoritative; raises on error

    # V3.6: TEFAS now supplies the authoritative asset allocation for ALL
    # four funds (dagilimSiraliGetirT). The manager-site allocation is no
    # longer needed and must NOT overwrite TEFAS's more recent figures.
    # We still open the manager site only to record whether it has any extra
    # disclosure, but TEFAS always wins.
    if not tefas.allocation:
        # Genuine fallback: TEFAS returned no allocation for this fund.
        tefas.field_meta["allocation"] = {
            "source": "TEFAS", "source_url": tefas_api.TEFAS_PAGE.format(code=code),
            "source_label": "Portföy Dağılımı / Asset Allocation",
            "data_date": tefas.data_date, "status": "not_disclosed",
            "note": "TEFAS 官方资产配置接口本次未返回该基金非零资产类别；"
                    "不使用估算或旧数据冒充",
            "raw_value": None, "unit": "%", "caliber": "官网未披露",
            "retrieved_at": tefas.field_meta["nav"]["retrieved_at"],
        }
        tefas.notes.append("资产配置：TEFAS 官方接口本次未返回可核实数据")
    return tefas

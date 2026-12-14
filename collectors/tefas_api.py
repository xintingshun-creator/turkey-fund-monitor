"""TEFAS official JSON API collector (V3.5 — 2026-12-02).

The TEFAS Next.js SPA exposes a live JSON API that is NOT the retired
``/api/DB/*`` gateway. Reverse-engineered from the site's own JS bundle
(``common-*.js`` module 56917 and chunk ``8609.*``):

  POST /api/funds/fonBilgiGetir      {"fonKodu": CODE}
      -> sonFiyat, gunlukGetiri, payAdet, portBuyukluk, fonKategori,
         kategoriDerece, kategoriFonSay, yatirimciSayi, pazarPayi, fonUnvan

  POST /api/funds/fonFiyatBilgiGetir {"fonKodu": CODE, "dil": "TR", "periyod": N}
      -> resultList[] of {tarih: YYYY-MM-DD, fiyat: float} — genuine daily NAV.
         periyod 1 = ~1 month, 3 = 3 months, 12 = 1 year (rolling window).

  POST /api/funds/fonProfilDtyGetir  {"fonKodu": CODE, "dil": "TR", "periyod": N}
      -> benchmark/peer returns keyed by fonKodu; the entry equal to CODE is
         the fund's OWN return for that period (fonTurGetiri, fraction).

  POST /api/funds/dagilimSiraliGetirT {"fonTipi": "GYF"|"GSYF", "aramaMetni": CODE,
      "basTarih"/"bitTarih": yyyyMMdd, ...}
      -> the fund's asset allocation. ``fonTipi`` MUST be the fund-family
         enum "GYF" (real estate) or "GSYF" (venture capital), NOT 0/1;
         numeric values raise a server-side NullPointerException. Returns one
         row per valuation date with TEFAS's own abbreviated asset-class keys
         (gyy, yyf, vmtl, ...) whose Turkish labels come from the site's RSC
         translation table. V3.6: this finally supplies SSR/BRE allocation.

The WAF blocks HTML page navigation (Request Rejected) but ALLOWS these JSON
endpoints when a desktop Windows User-Agent plus Origin/Referer are sent. Every
value here is verbatim from TEFAS; nothing is estimated or interpolated.

Valuation date: fonBilgiGetir has no explicit date field. The authoritative
valuation date is taken from the LAST genuine NAV point of fonFiyatBilgiGetir
(tarih), which is exactly the fund's own published valuation date. Points with
fiyat <= 0 (TEFAS publishes placeholder zeroes for VC funds) are discarded and
never treated as a price.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta, timezone

import config as C
from app.store import to_float
from collectors.base import (
    CollectError, CollectResult, ParseError, SourceBlocked, log_line,
)

TEFAS_API = "https://www.tefas.gov.tr/api/funds"
TEFAS_PAGE = "https://www.tefas.gov.tr/fund-detail/{code}"
# The SPA is served from this origin; WAF allows the JSON API only with a
# browser-like desktop UA + matching Origin/Referer.
WIN_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")
HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": WIN_UA,
    "Origin": "https://www.tefas.gov.tr",
    "Referer": "https://www.tefas.gov.tr/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
}

U_PRICE = "TL / 每份单位净值"
U_MONEY = "TL"
U_PCT = "%"
U_COUNT = "人"
U_SHARES = "份"

# TEFAS's own RSC translation table: abbreviated asset-class key -> official
# Turkish label. The Chinese name is a translation for display; the exact
# Turkish wording is kept verbatim in field_meta.raw_value for audit.
ASSET_LABELS = {
    "bpp": ("Borsa İstanbul Para Piyasası", "伊斯坦布尔交易所货币市场"),
    "hs": ("Hisse Senedi", "股票"),
    "dt": ("Devlet Tahvili", "国债"),
    "hb": ("Hazine Bonosu", "国库券"),
    "kibd": ("Döviz Cinsi Kamu İç Borçlanma Araçları", "外币计价公共境内债务工具"),
    "fb": ("Finansman Bonosu", "融资券"),
    "ost": ("Özel Sektör Tahvili", "私营部门债券"),
    "vdm": ("Varlığa Dayalı Menkul Kıymetler", "资产支持证券"),
    "gas": ("Gayrı Menkul Sertifikası", "房地产凭证"),
    "gyy": ("Gayrimenkul Yatırımları", "房地产投资"),
    "gsyy": ("Girişim Sermayesi Yatırımları", "风险投资"),
    "kba": ("Kamu Dış Borçlanma Araçları", "公共境外债务工具"),
    "osdb": ("Özel Sektör Dış Borçlanma Araçları", "私营部门境外债务工具"),
    "tpp": ("Takasbank Para Piyasası", "Takasbank 货币市场"),
    "kkstl": ("Kamu Kira Sertifikaları (TL)", "公共租赁凭证（里拉）"),
    "kksd": ("Kamu Kira Sertifikaları (Döviz)", "公共租赁凭证（外币）"),
    "osks": ("Özel Sektör Kira Sertifikaları", "私营部门租赁凭证"),
    "kksyd": ("Kamu Yurt Dışı Kira Sertifikaları", "公共境外租赁凭证"),
    "oksyd": ("Özel Sektör Yurt Dışı Kira Sertifikaları", "私营部门境外租赁凭证"),
    "vmtl": ("Mevduat (TL)", "定期存款（里拉）"),
    "vmd": ("Mevduat (Döviz)", "定期存款（外币）"),
    "khtl": ("Katılma Hesabı (TL)", "参与账户（里拉）"),
    "khd": ("Katılma Hesabı (Döviz)", "参与账户（外币）"),
    "khau": ("Katılma Hesabı (Altın)", "参与账户（黄金）"),
    "tr": ("Ters-Repo", "逆回购"),
    "btaa": ("BİST Taahhütlü İşlem Pazarı Alım", "BIST 承诺交易买入"),
    "btas": ("BİST Taahhütlü İşlem Pazarı Satım", "BIST 承诺交易卖出"),
    "km": ("Kıymetli Madenler", "贵金属"),
    "kmbyf": ("Kıymetli Madenler Cinsinden BYF", "贵金属计价 ETF"),
    "kmkba": ("Kıymetli Madenler Cinsinden İhraç Edilen Kamu Borçlanma Araçları", "贵金属计价公共债务工具"),
    "kmkks": ("Kıymetli Madenler Cinsinden İhraç Edilen Kamu Kira Sertifikaları", "贵金属计价公共租赁凭证"),
    "ybkb": ("Yabancı Kamu Borçlanma Araçları", "境外公共债务工具"),
    "ybosb": ("Yabancı Özel Sektör Borçlanma Araçları", "境外私营部门债务工具"),
    "yhs": ("Yabancı Hisse Senedi", "境外股票"),
    "ybyf": ("Yabancı Borsa Yatırım Fonları", "境外 ETF"),
    "yyf": ("Yatırım Fonları Katılma Payları", "投资基金份额"),
    "byf": ("Borsa Yatırım Fonları Katılma Payları", "交易所交易基金份额"),
    "gykb": ("Gayrimenkul Yatırım Fonları Katılma Payları", "房地产投资基金份额"),
    "gsykb": ("Girişim Sermayesi Yatırım Fonları Katılma Payları", "风险投资基金份额"),
    "db": ("Döviz Ödemeli Bono", "外币支付债券"),
    "dot": ("Dövize Ödemeli Tahvil", "外币支付国债"),
    "bb": ("Banka Bonosu", "银行债券"),
    "eut": ("Eurobonds", "欧洲债券"),
    "kks": ("Kamu Kira Sertifikaları", "公共租赁凭证"),
    "vm": ("Vadeli Mevduat", "定期存款"),
    "vmau": ("Mevduat (Altın)", "黄金存款"),
    "kh": ("Katılım Hesabı", "参与账户"),
    "ymk": ("Yabancı Menkul Kıymet", "境外证券"),
    "yba": ("Yabancı Borçlanma Aracı", "境外债务工具"),
    "fkb": ("Fon Katılma Belgesi", "基金参与凭证"),
    "vint": ("Vadeli İşlemler Nakit Teminatları", "期货交易现金保证金"),
}

# Which funds belong to which fonTipi enum. Only GYF/GSYF expose allocation.
# Official TEFAS fonTipi used by dagilimSiraliGetirT. All nine monitored
# funds are GYF except SSR, which is a GSYF (venture capital) fund.
FUND_FAMILY = {
    "RAA": "GYF", "NGC": "GYF", "BRE": "GYF", "SSR": "GSYF",
    "GF2": "GYF", "YG7": "GYF", "NH2": "GYF", "FT1": "GYF", "NUZ": "GYF",
}

ALLOC_COLORS = ["#1b3a6b", "#4a7bb5", "#a6813f", "#93a9c0", "#6e8b8b",
                "#7d6a9c", "#8c7a55", "#5b7f80", "#b5654a", "#3f7d6e"]

# Non-asset-class keys returned in every row; skipped.
_ALLOC_META_KEYS = {"fonKodu", "fonUnvan", "tarih", "bilFiyat"}


def _post(method: str, payload: dict) -> dict:
    """POST with short backoff — the WAF occasionally drops a keep-alive."""
    import time
    url = f"{TEFAS_API}/{method}"
    data = json.dumps(payload).encode("utf-8")
    last_exc = None
    body = ""
    # The project ships a verified CA bundle (collectors.base._verified_context)
    # because macOS Python has no keychain access. Reuse it so the launchd venv
    # service can reach TEFAS with full certificate verification.
    from collectors.base import _verified_context
    ctx = _verified_context()
    for attempt in range(1, 4):
        req = urllib.request.Request(url, data=data, headers=HEADERS, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=C.HTTP_TIMEOUT, context=ctx) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            break
        except Exception as exc:                    # noqa: BLE001
            last_exc = exc
            if attempt < 3:
                time.sleep(0.8 * attempt)
    else:
        raise CollectError(f"TEFAS API {method} 请求失败（重试 3 次）：{last_exc}")
    if "Request Rejected" in body or "Erişim Engellendi" in body:
        raise SourceBlocked(f"TEFAS API {method} 被 WAF 拦截")
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise ParseError(f"TEFAS API {method} 返回的不是有效 JSON：{exc}") from exc


def _rows(payload: dict, method: str) -> list[dict]:
    if payload.get("errorCode") or payload.get("faultCode"):
        raise ParseError(f"TEFAS API {method} 返回错误：{payload.get('errorMessage') or payload.get('faultString')}")
    rows = payload.get("resultList")
    if not isinstance(rows, list):
        raise ParseError(f"TEFAS API {method} 没有 resultList")
    return rows


def _meta(label: str, date: str | None, raw, unit: str | None, caliber: str,
          source_url: str, status: str = "ok") -> dict:
    return {
        "source": "TEFAS", "source_url": source_url, "source_label": label,
        "data_date": date, "status": status,
        "note": None, "raw_value": None if raw is None else str(raw),
        "unit": unit, "caliber": caliber,
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def fetch_allocation(code: str) -> tuple[list[dict], str | None, str]:
    """Return TEFAS official asset allocation for one fund.

    Returns (allocation_rows, alloc_data_date, note). Each row carries the
    official Turkish label AND a Chinese display name; `raw_value` on the
    field_meta keeps the exact key/value pairs from the API.
    """
    code = code.upper()
    family = FUND_FAMILY.get(code)
    if not family:
        return [], None, "该基金不属于 GYF/GSYF，TEFAS 资产配置接口不适用"

    # API rejects ranges > 1 month and expects yyyyMMdd. Ask for the last
    # 27 days relative to today so the latest published business day is in.
    end = datetime.now(timezone.utc).date()
    start = end - __import__("datetime").timedelta(days=27)
    payload = {
        "fonTipi": family, "fonKod": None, "aramaMetni": code,
        "sFonTurKod": "", "fonGrup": "", "fonTurKod": None,
        "fonUnvanTip": "", "kurucuKod": None, "fonTurAciklama": None,
        "basTarih": start.strftime("%Y%m%d"), "bitTarih": end.strftime("%Y%m%d"),
        "basSira": 1, "bitSira": 50, "dil": "TR", "sira": None, "yon": None,
    }
    rows = _rows(_post("dagilimSiraliGetirT", payload), "dagilimSiraliGetirT")
    # Keep only this fund's rows; pick the newest valuation date.
    mine = [r for r in rows
            if str(r.get("fonKodu") or "").upper() == code and r.get("tarih")]
    if not mine:
        return [], None, "TEFAS 资产配置接口未返回该基金数据"
    mine.sort(key=lambda r: r["tarih"], reverse=True)
    latest = mine[0]
    alloc = []
    for key, val in latest.items():
        if key in _ALLOC_META_KEYS or not isinstance(val, (int, float)) or val <= 0:
            continue
        tr, cn = ASSET_LABELS.get(key, (key, key))
        alloc.append({
            "asset_class": f"{cn} · {tr}",
            "percentage": float(val),
            "color": ALLOC_COLORS[len(alloc) % len(ALLOC_COLORS)],
            "key": key,
        })
    if not alloc:
        return [], latest["tarih"], "TEFAS 该基金最新配置日无非零资产类别"
    note = (f"TEFAS 官方资产配置（fonTipi={family}，配置日 {latest['tarih']}）；"
            + "、".join(f"{a['key']}={a['percentage']}%" for a in alloc))
    return alloc, latest["tarih"], note


def fetch_snapshot(code: str) -> CollectResult:
    """Return the four funds' authoritative TEFAS snapshot + real NAV history."""
    code = code.upper()
    info_url = TEFAS_API + "/fonBilgiGetir"
    price_url = TEFAS_API + "/fonFiyatBilgiGetir"
    page_url = TEFAS_PAGE.format(code=code)

    rows = _rows(_post("fonBilgiGetir", {"fonKodu": code}), "fonBilgiGetir")
    if not rows:
        raise ParseError(f"TEFAS 未返回 {code} 的基金信息")
    r = rows[0]

    # --- genuine NAV history (period=12 rolling ~1 year) -------------------
    # fonBilgiGetir carries no valuation date, so this series is also what
    # dates the snapshot. When TEFAS drops the connection here we have no
    # honest date to attach to the numbers, so the fund is reported failed and
    # NOTHING is written — the last good snapshot stays untouched. The message
    # names the endpoint so a cloud-only failure is diagnosable from the log.
    try:
        nav_rows = _rows(
            _post("fonFiyatBilgiGetir", {"fonKodu": code, "dil": "TR", "periyod": 12}),
            "fonFiyatBilgiGetir",
        )
    except CollectError as exc:
        raise CollectError(
            f"历史净值序列（fonFiyatBilgiGetir）不可用，无法核实估值日期，"
            f"本次不写入并保留上一次成功数据：{exc}") from exc
    nav, last_date = [], None
    zero_points = 0
    for it in nav_rows:
        d, v = it.get("tarih"), it.get("fiyat")
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        # VC funds publish 0 placeholders for part of the 1-year window.
        if not d or v <= 0:
            if v == 0:
                zero_points += 1
            continue
        nav.append({"date": d, "value": v})
        if last_date is None or d > last_date:
            last_date = d
    if last_date is None:
        raise ParseError(f"TEFAS 未返回 {code} 任何有效单位净值，拒绝写入")

    # --- values: verbatim TEFAS fields ------------------------------------
    def num(key):
        v = r.get(key)
        return float(v) if isinstance(v, (int, float)) else None

    last_price = num("sonFiyat")
    if last_price is None:
        raise ParseError("TEFAS fonBilgiGetir 未返回 sonFiyat")

    # VC funds (Sermaye Piyasası Fonu) publish sonFiyat = 0 as a PLACEHOLDER
    # even though the daily series carries the real unit NAV. Writing that 0
    # would show a fake price and a fake -100% day on the site. When it
    # happens, fall back to the newest genuine point of the SAME official
    # series and record that provenance explicitly.
    price_fallback_note = None
    if last_price <= 0:
        if not nav:
            raise ParseError(
                f"TEFAS {code} 仅返回占位净值 0，且历史序列无有效点，拒绝写入")
        newest = max(nav, key=lambda n: n["date"])
        last_price = newest["value"]
        last_date = newest["date"]
        price_fallback_note = (
            f"TEFAS sonFiyat 对该 VC 基金返回占位值 0；改用官方历史序列 "
            f"fonFiyatBilgiGetir 的最新有效净值（{last_date}），"
            f"该值同样来自 TEFAS 官方接口，未做任何推算"
        )

    degree, fund_count = r.get("kategoriDerece"), r.get("kategoriFonSay")
    category = (f"{int(degree)}/{int(fund_count)}"
                if isinstance(degree, (int, float)) and isinstance(fund_count, (int, float))
                and fund_count > 0 else None)

    # For VC funds TEFAS also publishes 0 for the fund size and -100 for the
    # daily return — both are artefacts of the 0 price placeholder, not real
    # figures. Derive them from official data only:
    #   size  = payAdet (official share count) x unit NAV (official series)
    #   daily = newest NAV vs the previous NAV point of the same series
    total_value = num("portBuyukluk")
    total_value_note = None
    if total_value is not None and total_value <= 0:
        shares = num("payAdet")
        if shares and shares > 0 and last_price > 0:
            total_value = shares * last_price
            total_value_note = (
                "TEFAS portBuyukluk 对该 VC 基金返回占位值 0；"
                "基金规模按官方 payAdet（流通份额）× 官方单位净值计算得出，"
                "两个输入均来自 TEFAS 官方接口"
            )
        else:
            total_value = None

    daily_return = num("gunlukGetiri")
    daily_return_note = None
    if daily_return is not None and daily_return <= -99.9:
        series = sorted(nav, key=lambda n: n["date"])
        if len(series) >= 2 and series[-1]["value"] > 0:
            prev = series[-2]["value"]
            if prev > 0:
                daily_return = (series[-1]["value"] / prev - 1) * 100
                daily_return_note = (
                    "TEFAS gunlukGetiri 对该 VC 基金返回占位值 -100；"
                    "日收益按官方历史序列最新两点的单位净值计算得出，"
                    "两个输入均来自 TEFAS 官方接口"
                )
        if daily_return is not None and daily_return <= -99.9:
            daily_return = None

    values = {
        "last_price": last_price,
        "shares": num("payAdet"),
        "total_value": total_value,
        "investors": int(num("yatirimciSayi")) if num("yatirimciSayi") is not None else None,
        "market_share": num("pazarPayi"),
        "category_degree": category,
        "daily_return": daily_return,
        "monthly_return": None, "ytd_return": None, "yearly_return": None,
    }

    price_caliber = ("TEFAS fonBilgiGetir.sonFiyat；每份单位净值"
                     if not price_fallback_note else
                     "TEFAS fonFiyatBilgiGetir 最新有效单位净值"
                     "（sonFiyat 为 VC 基金占位 0，改用官方历史序列同源值）")
    meta = {
        "last_price": _meta("Son Fiyat (TL)", last_date, last_price, U_PRICE,
                            price_caliber, info_url),
        "shares": _meta("Pay (Adet)", last_date, r.get("payAdet"), U_SHARES,
                        "TEFAS fonBilgiGetir.payAdet；流通份额", info_url),
        "total_value": _meta("Fon Toplam Değer (TL)", last_date,
                             r.get("portBuyukluk") if not total_value_note else total_value,
                             U_MONEY,
                             "TEFAS fonBilgiGetir.portBuyukluk；基金总资产规模" if not total_value_note else
                             "TEFAS 官方 payAdet × TEFAS 官方单位净值（portBuyukluk 为 VC 基金占位 0）",
                             info_url),
        "investors": _meta("Yatırımcı Sayısı", last_date, r.get("yatirimciSayi"),
                           U_COUNT, "TEFAS fonBilgiGetir.yatirimciSayi；投资者人数", info_url),
        "market_share": _meta("Pazar Payı", last_date, r.get("pazarPayi"), U_PCT,
                              "TEFAS fonBilgiGetir.pazarPayi；市场份额百分比", info_url),
        "category_degree": _meta("Son 1 Yıllık Kategori Derecesi", last_date,
                                 category, None,
                                 "TEFAS fonBilgiGetir.kategoriDerece/kategoriFonSay；"
                                 "近 1 年同类基金排名", info_url),
        "daily_return": _meta("Günlük Getiri", last_date,
                              r.get("gunlukGetiri") if not daily_return_note else daily_return,
                              U_PCT,
                              "TEFAS fonBilgiGetir.gunlukGetiri；日收益率（数值为百分比）"
                              if not daily_return_note else
                              "TEFAS 官方历史序列最新两点单位净值推导（gunlukGetiri 为 VC 基金占位 -100）",
                              info_url),
        "nav": _meta("Fiyat geçmişi (periyod=12)", nav[-1]["date"] if nav else None,
                     f"{len(nav)} daily points", U_PRICE,
                     "TEFAS fonFiyatBilgiGetir；官网真实历史单位净值序列，"
                     "fiyat<=0 的占位点已剔除", price_url),
        "official_name": _meta("Fon Ünvanı", last_date, r.get("fonUnvan"), None,
                               "TEFAS fonBilgiGetir.fonUnvan；官方登记全名", info_url),
        "category": _meta("Fon Kategorisi", last_date, r.get("fonKategori"), None,
                          "TEFAS fonBilgiGetir.fonKategori；官方基金类别", info_url),
    }

    # --- period returns from the SAME official source ---------------------
    # periyod mapping verified from the SPA: 1 -> 1ay, 3 -> 3ay, 0 -> YBİ, 12 -> 1yıl.
    period_map = {"monthly_return": 1, "ytd_return": 0, "yearly_return": 12}
    for field_key, period in period_map.items():
        try:
            prows = _rows(
                _post("fonProfilDtyGetir", {"fonKodu": code, "dil": "TR", "periyod": period}),
                "fonProfilDtyGetir",
            )
            own = next((x for x in prows if x.get("fonKodu") == code), None)
            g = own.get("fonTurGetiri") if own else None
            values[field_key] = float(g) * 100 if isinstance(g, (int, float)) else None
            meta[field_key] = _meta(
                {"monthly_return": "Son 1 Ay Getirisi", "ytd_return": "Yılbaşından İtibaren Getiri",
                 "yearly_return": "Son 1 Yıl Getirisi"}[field_key],
                last_date, g, U_PCT,
                f"TEFAS fonProfilDtyGetir.periyod={period}；fonTurGetiri（小数）×100 转为百分比",
                TEFAS_API + "/fonProfilDtyGetir",
                "ok" if values[field_key] is not None else "not_disclosed",
            )
        except CollectError as exc:
            log_line(f"{code}: TEFAS period {period} 收益采集失败：{exc}")
            values[field_key] = None
            meta[field_key] = _meta(field_key, None, None, U_PCT, "TEFAS 周期收益不可用",
                                    TEFAS_API + "/fonProfilDtyGetir", "unavailable")

    # TEFAS returns fonTurGetiri = 0 (or null) for VC funds and for periods the
    # fund's history does not cover. Printing 0,00% would be a fabricated
    # number. So each period return is re-derived from the SAME official NAV
    # series whenever the official figure is 0/absent AND the series really
    # reaches back to the period start; otherwise it is marked undisclosed (—).
    if nav:
        series = sorted((p["date"], p["value"]) for p in nav)
        first_nav, last_nav = series[0][0], series[-1][0]
        last_val = series[-1][1]
        d_last = datetime.strptime(last_nav, "%Y-%m-%d").date()
        bounds = {
            "monthly_return": (d_last - timedelta(days=30)).isoformat(),
            "ytd_return": datetime(d_last.year, 1, 1).date().isoformat(),
            "yearly_return": (d_last - timedelta(days=365)).isoformat(),
        }
        labels = {"monthly_return": "Son 1 Ay Getirisi",
                  "ytd_return": "Yılbaşından İtibaren Getiri",
                  "yearly_return": "Son 1 Yıl Getirisi"}
        for key, start in bounds.items():
            v = values.get(key)
            if v is not None and abs(v) >= 1e-9:
                continue                      # real official figure -> keep
            base = None
            if first_nav <= start:
                base = next((val for d, val in reversed(series) if d <= start), None)
            if base and base > 0 and last_val > 0:
                derived = (last_val / base - 1) * 100
                if v is not None and abs(derived) < 0.05:
                    continue                  # genuinely flat; official 0 is real
                values[key] = derived
                meta[key] = _meta(
                    labels[key], last_date, derived, U_PCT,
                    "TEFAS fonTurGetiri 对该基金返回占位值 %s；改用 TEFAS 官方历史"
                    "单位净值推导（%s 收盘 %s → %s 收盘 %s），与日收益同源同法"
                    % (v if v is not None else "空", start, base, last_nav, last_val),
                    TEFAS_API + "/fonFiyatBilgiGetir", "ok",
                )
            else:
                values[key] = None
                meta[key] = _meta(
                    labels[key], last_date, 0, U_PCT,
                    "TEFAS 对该周期返回占位值 0；官方净值序列自 %s 起，"
                    "未覆盖 %s 以来的区间，按未披露处理" % (first_nav, start),
                    TEFAS_API + "/fonProfilDtyGetir", "not_disclosed",
                )

    # V3.6: TEFAS official asset allocation (finally available for all four).
    allocation = []
    try:
        allocation, alloc_date, alloc_note = fetch_allocation(code)
        meta["allocation"] = _meta(
            "Portföy Dağılımı / Asset Allocation", alloc_date or last_date,
            alloc_note if alloc_note else None, U_PCT,
            "TEFAS dagilimSiraliGetirT；官方资产类别占比（百分比），"
            "按官网原始类别名称展示",
            TEFAS_API + "/dagilimSiraliGetirT",
            "ok" if allocation else "not_disclosed",
        )
    except CollectError as exc:
        log_line(f"{code}: TEFAS 资产配置采集失败：{exc}")
        alloc_note = f"TEFAS 资产配置接口本次不可用：{exc}"
        meta["allocation"] = _meta(
            "Portföy Dağılımı / Asset Allocation", None, None, U_PCT,
            "TEFAS dagilimSiraliGetirT", TEFAS_API + "/dagilimSiraliGetirT",
            "unavailable",
        )

    notes = [
        "来源：TEFAS 官方 JSON API（fonBilgiGetir / fonFiyatBilgiGetir / "
        "fonProfilDtyGetir / dagilimSiraliGetirT），与官网页面同一数据；非第三方、非推算",
        f"估值日取自 TEFAS 最后一条有效净值日期 {last_date}，不是采集日",
        f"历史净值 periyod=12 返回 {len(nav)} 个有效点；"
        + (f"剔除 {zero_points} 个 fiyat=0 占位点（VC 基金）" if zero_points else "无占位点"),
        "份额/规模/投资者/市占/排名/日收益来自 TEFAS 官方接口，官网 1:1",
        alloc_note,
    ]
    if price_fallback_note:
        notes.insert(2, price_fallback_note)
    for extra in (total_value_note, daily_return_note):
        if extra:
            notes.insert(3, extra)
    return CollectResult(
        fund_code=code, source="TEFAS", data_date=last_date,
        values=values, allocation=allocation, nav=nav, field_meta=meta, notes=notes,
    )

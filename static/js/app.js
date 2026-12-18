/* Turkey Fund Monitor V3.3 — monitoring dashboard.
   ALL values come from the Python backend over real HTTP (/api/*), and the
   backend reads SQLite. There is NO embedded data, NO fetch shim and NO
   offline snapshot anywhere: if the server is down the page shows an explicit
   connection error instead of silently rendering old numbers. */
(function () {
  "use strict";

  var overviewCache = null;
  var navPeriod = "1y";
  var $ = function (id) { return document.getElementById(id); };

  /* Display-only metadata. Fund codes and short labels are presentation
     names; every value shown on screen still comes from the live API. */
  /* The nine monitored funds, in the confirmed three-group order. */
  var FUND_ORDER = ["RAA", "NGC", "BRE", "SSR", "GF2", "YG7", "NH2", "FT1", "NUZ"];
  /* Display-only management house names, normalized to ONE consistent form:
     the official manager name from config.MANAGER_URLS, always keeping
     "Portföy". Previously these mixed Chinese nicknames (MG 港湾 / 帕莎),
     bare initials (ROTA) and a "(VC)" suffix (STAG（VC）). Nothing here is a
     legal entity we invented — every entry mirrors the official manager. */
  var FUND_SHORT = {
    RAA: "Rota Portföy", NGC: "Anatolia Portföy", BRE: "Atlas Portföy",
    SSR: "Astra Portföy", GF2: "One Portföy", YG7: "24 Portföy",
    NH2: "Neo Portföy", FT1: "FT Portföy", NUZ: "FT Portföy"
  };
  /* Official fund category — READ-ONLY presentation grouping.
     Verified against TEFAS official fonBilgiGetir `fonKategori` (2026-12-10):
       Gayrimenkul Yatırım Fonları      -> RAA NGC GF2 YG7 NH2 FT1 NUZ
       Proje Gayrimenkul Yatırım Fonu   -> BRE (Atlas Portföy Polat Birinci Proje GYF)
       Girişim Sermayesi Yatırım Fonu   -> SSR
     The group label also matches each fund's official name / SPK registration
     in config.MANAGER_URLS: BRE's registered name contains "PROJE ... GAYRİMENKUL
     YATIRIM FONU", so it is shown as PGYF. This map is display metadata only:
     every number on screen still comes from /api/overview; no fund value is
     derived from it. */
  var FUND_CATEGORY = {
    RAA: "GYF", NGC: "GYF", BRE: "PGYF", GF2: "GYF", YG7: "GYF",
    NH2: "GYF", FT1: "GYF", NUZ: "GYF", SSR: "GSYF"
  };
  function orderedFunds(list) {
    return (list || []).slice().sort(function (a, b) {
      var ia = FUND_ORDER.indexOf(a.code), ib = FUND_ORDER.indexOf(b.code);
      if (ia < 0) ia = 99;
      if (ib < 0) ib = 99;
      return ia - ib;
    });
  }
  /* Warm botanical mapping for the asset-allocation palette. Only the
     display colour changes; percentages and class names are untouched. */
  var WARM_ALLOC = ["#6E7C5E", "#A98C55", "#8C9A7B", "#B7A98A", "#5C6B52", "#C0B9A5"];
  function warmAllocColor(c, i) {
    return WARM_ALLOC[i % WARM_ALLOC.length];
  }

  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  async function api(url) {
    var r = await fetch(url, { cache: "no-store" });
    var j = await r.json();
    if (!j.ok) throw new Error(j.error || ("HTTP " + r.status));
    return j;
  }

  /* ---------------------------------------------------------- formatting */
  /* International number format everywhere: comma thousands separator,
     period decimal separator (e.g. 36.983197 / 1,230.218263). All formatting
     goes through this formatter — raw values are never string-replaced. */
  function fmtNum(v, digits) {
    if (v === null || v === undefined || v === "") return "—";
    var n = Number(v);
    if (!isFinite(n)) return "—";
    return n.toLocaleString("en-US", {
      minimumFractionDigits: digits, maximumFractionDigits: digits
    });
  }
  function priceDigits(v) {
    var s = String(v), i = s.indexOf(".");
    return i < 0 ? 2 : Math.min(8, Math.max(2, s.length - i - 1));
  }
  function fmtPrice(v) { return fmtNum(v, priceDigits(v)); }
  function fmtRet(v) {
    if (v === null || v === undefined || v === "") {
      return { text: "—", cls: "na", sub: "数据未披露" };
    }
    var n = Number(v);
    var body = Math.abs(n).toFixed(4);
    var sign = n > 0 ? "+" : (n < 0 ? "-" : "");
    var cls = n > 0 ? "pos" : (n < 0 ? "neg" : "flat");
    var sub = n > 0 ? "正收益 / Positive" : (n < 0 ? "负收益 / Negative" : "持平 / Flat");
    return { text: sign + body + "%", cls: cls, sub: sub };
  }
  function retSpan(v) {
    var r = fmtRet(v);
    return '<span class="' + r.cls + ' num">' + r.text + "</span>";
  }
  function fmtDate(s) {
    if (!s) return "—";
    var p = String(s).slice(0, 10).split("-");
    return p.length === 3 ? p[0] + "." + p[1] + "." + p[2] : s;
  }
  function fmtPct2(v) { return v === null || v === undefined ? "—" : fmtNum(v, 2) + "%"; }

  /* Beijing time (UTC+8) — the ONLY date/time surface on the entire site.
     Computed in the browser, ticking once per second. */
  var WD = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
  function beijingParts() {
    try {
      var parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
        weekday: "short"
      }).formatToParts(new Date());
      var g = {};
      parts.forEach(function (p) { g[p.type] = p.value; });
      return {
        date: g.year + "." + g.month + "." + g.day,
        weekday: WD[["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(g.weekday)] || "",
        time: (g.hour || "00") + ":" + (g.minute || "00") + ":" + (g.second || "00")
      };
    } catch (e) {
      var d = new Date();
      var p2 = function (n) { return String(n).padStart(2, "0"); };
      return {
        date: d.getFullYear() + "." + p2(d.getMonth() + 1) + "." + p2(d.getDate()),
        weekday: WD[d.getDay()],
        time: p2(d.getHours()) + ":" + p2(d.getMinutes()) + ":" + p2(d.getSeconds())
      };
    }
  }
  function tickClock() {
    var p = beijingParts();
    var dEl = $("gcDate"), wEl = $("gcWeekday"), tEl = $("gcTime");
    if (dEl) dEl.textContent = p.date;
    if (wEl) wEl.textContent = p.weekday;
    if (tEl) tEl.innerHTML = p.time;
  }

  /* ------------------------------------------- backend connection guard */
  // V3.3: never fall back to local/cached data. No server -> explicit error.
  function connectionError(err) {
    $("viewDetail").classList.add("hidden");
    var el = $("viewOverview");
    el.classList.remove("hidden");
    el.innerHTML =
      '<section class="conn-error"><div class="ce-k">BACKEND CONNECTION FAILED</div>' +
      '<div class="ce-title">无法连接 Python 后端，页面未显示任何基金数据</div>' +
      '<div class="ce-body">本系统没有离线数据快照。所有净值、收益率与历史净值' +
      '必须由本地服务从 SQLite 数据库实时读取。<br>' +
      '请在项目目录执行 <code>python run.py</code>（或双击「启动基金监控系统.command」），' +
      '然后访问 <a href="http://127.0.0.1:8000/">http://127.0.0.1:8000/</a>。</div>' +
      '<div class="ce-note">错误：' + esc(err && err.message ? err.message : String(err)) +
      '　·　系统时间：北京时间 UTC+8</div></section>';
    document.title = "后端未连接 | Turkey Fund Monitor";
  }

  /* ------------------------------------------------------------- header */
  // V3.7: the header clock is driven by tickClock() only; no per-page dates.
  function paintHeader(status) { tickClock(); }

  /* ------------------------------------------------------------ overview */
  function moneyShort(v) {
    if (v === null || v === undefined) return "—";
    var n = Number(v);
    if (!isFinite(n)) return "—";
    if (Math.abs(n) >= 1e9) return fmtNum(n / 1e9, 3) + " bn";
    if (Math.abs(n) >= 1e6) return fmtNum(n / 1e6, 1) + " mn";
    return fmtNum(n, 0);
  }
  function pctPlain(v, digits) {
    if (v === null || v === undefined) return { text: "—", cls: "na" };
    var n = Number(v);
    var body = Math.abs(n).toFixed(digits === undefined ? 2 : digits);
    return { text: (n > 0 ? "+" : n < 0 ? "-" : "") + body + "%",
             cls: n > 0 ? "pos" : n < 0 ? "neg" : "flat" };
  }

  /* The one leaf used everywhere on the brand surface — tree, settled
     blessing, cursor and this small mark are all the same SVG path. */
  var LEAF_PATH = "M20 53.4C11.6 45.7 7.3 34.4 9.3 23 10.7 14.2 14.7 6.3 20 2.3c5 4.7 9.1 12.3 10.5 21.2 1.9 11.1-2.7 22.2-10.5 29.9Z";
  function leafMark(cls) {
    return '<svg class="' + cls + '" viewBox="0 0 40 56" aria-hidden="true" focusable="false">' +
      '<path d="' + LEAF_PATH + '" fill="#8E9D84" stroke="#74836A" stroke-width=".9" stroke-linejoin="round"/>' +
      '<path d="M20 51.4C19.6 39.3 19.7 26.1 20 4.7" fill="none" stroke="#6F7E66" stroke-width="1.05" stroke-linecap="round" opacity=".72"/>' +
      '<g fill="none" stroke="#6F7E66" stroke-width=".7" stroke-linecap="round" opacity=".42">' +
      '<path d="M19.9 43.4C16.7 40.1 14.1 36.1 12.8 31.5"/><path d="M19.9 43.4C22.9 39.8 25.4 35.5 26.6 30.7"/>' +
      '<path d="M19.9 33.5C17.3 30.6 15.2 26.8 14.4 22.5"/><path d="M19.9 33.5C22.5 30.5 24.5 26.5 25.3 22"/>' +
      '<path d="M20 24C18.1 21.6 16.7 18.7 16.2 15.7"/><path d="M20 24C21.7 21.6 23.1 18.5 23.5 15.4"/></g></svg>';
  }

  /* An original, hand-drawn little crown that sits tilted on the RAA letters.
     Warm brass / champagne-gold, slightly irregular strokes, no gemstones,
     no emoji, no heavy frame. Pure presentation art — no data. */
  function raaCrown() {
    /* A small hand-drawn crown in pen-line style: three points of unequal
       height, two soft valleys, one straight band, and a lightly shaded base.
       Low-saturation champagne gold, uneven strokes, no gems, no emoji,
       no badge, no background. It reads as a crown at 32px wide. */
    return '<svg class="raa-crown" viewBox="0 0 42 27" aria-hidden="true" focusable="false">' +
      /* crown silhouette: 3 peaks + band */
      '<path d="M5.1 22.2C5.3 20.1 5.7 18.3 6 17.1L9.4 4.6 15.2 12.9 21 2.4 26.7 12.8 32.6 4.7 35.9 17C36.2 18.3 36.6 20.1 36.8 22.2Z" ' +
        'fill="#E2CFA8" fill-opacity=".38" stroke="#A5834A" stroke-width="1.75" ' +
        'stroke-linejoin="round" stroke-linecap="round"/>' +
      /* the band that separates the points from the base */
      '<path d="M6.2 17.2C17.2 18.1 32.6 18 35.7 17.1" fill="none" ' +
        'stroke="#A5834A" stroke-width="1.3" stroke-linecap="round" opacity=".85"/>' +
      /* base, very lightly filled so it reads as one solid crown */
      '<path d="M6.1 17.3C17.2 18.2 32.6 18.1 35.8 17.2L36.8 22.2C33 22.9 17.2 22.9 5.1 22.2Z" ' +
        'fill="#D9C295" fill-opacity=".42" stroke="#A5834A" stroke-width="1.35" stroke-linejoin="round"/>' +
      '</svg>';
  }

  /* One compact card, identical size for all nine funds. Layout this round:
       - top:    fund code (RAA wears a small tilted hand-drawn crown on its
                 right) + GYF/GSYF tag; latest NAV is the other hero value.
       - line:   manager (one uniform official "Portföy" name).
       - row:    Fund Size | Investors, side by side, equal weight.
       - 2×2:    Daily | Monthly / YTD | 1-Year returns.
     No date / as-of / update time is rendered anywhere on the card (backend
     keeps every timestamp). Missing values are an em dash, never a zero. */
  function fundCardHTML(f) {
    var mgr = FUND_SHORT[f.code] || f.name || "";
    var fam = FUND_CATEGORY[f.code] || "—";
    var isRaa = f.code === "RAA";
    // Crown perched on the RIGHT of the letters, tilted, not covering them.
    var crown = isRaa ? '<span class="raa-crown-wrap">' + raaCrown() + '</span>' : "";
    var cls = "fund-card fc-compact" + (isRaa ? " fund-card--raa" : "") +
      (fam === "GSYF" ? " fund-card--gsyf" : "");
    var empty = !!f.empty;
    var navVal = empty ? "—" : fmtPrice(f.last_price);
    var sizeVal = empty ? "—" : moneyShort(f.total_value);
    var investVal = (f.investors === null || f.investors === undefined)
      ? "—" : esc(f.investors);

    // One metric cell: quiet label on top, value underneath, both flush left
    // so the pairing is unambiguous. Never absolutely positioned — the cell
    // is a plain flex column that cannot collapse or clip its own number.
    function cell(label, text, cls) {
      return '<div class="fc-cell">' +
        '<span class="fc-k">' + label + '</span>' +
        '<span class="fc-v num' + (cls ? " " + cls : "") + '">' + text + '</span>' +
      '</div>';
    }
    function retCell(label, value) {
      var p = empty ? { text: "—", cls: "na" } : pctPlain(value, 2);
      return cell(label, p.text, p.cls);
    }

    /* Five fixed layers, identical in all nine cards:
         1 identity   code + manager | GYF / GSYF
         2 latest NAV label | value
         3 Fund Size | Investors
         4 Daily Return | Monthly Return
         5 YTD Return | 1-Year Return
       No footer, no absolute data positioning: every value owns a normal
       flow slot, so nothing can be pushed out of the card and clipped. */
    return '<a class="' + cls + '" href="#/' + esc(f.code) + '" aria-label="查看 ' +
      esc(f.code) + ' 详情" title="' + esc(f.name || f.code) + '">' +
      '<div class="fc-head">' +
        '<div class="fc-ident">' +
          '<span class="fc-code">' + esc(f.code) + crown + '</span>' +
          '<span class="fc-mgr">' + esc(mgr) + '</span>' +
        '</div>' +
        '<span class="fc-type">' + esc(fam) + '</span>' +
      '</div>' +
      '<div class="fc-navrow">' +
        '<span class="fc-k">Latest NAV · TL</span>' +
        '<span class="fc-navv num' + (empty ? " na" : "") + '">' + navVal + '</span>' +
      '</div>' +
      '<div class="fc-data">' +
        '<div class="fc-duo">' +
          cell("Fund Size", sizeVal) +
          cell("Investors", investVal) +
        '</div>' +
        '<div class="fc-duo">' +
          retCell("Daily Return", f.daily_return) +
          retCell("Monthly Return", f.monthly_return) +
        '</div>' +
        '<div class="fc-duo">' +
          retCell("YTD Return", f.ytd_return) +
          retCell("1-Year Return", f.yearly_return) +
        '</div>' +
      '</div>' +
      '</a>';
  }

  function fundCardsHTML(data) {
    return orderedFunds(data.funds).map(fundCardHTML).join("");
  }

  /* A handful of faint hand-drawn leaves resting on the paper margins.
     They live in the page's outer gutters — the only place on this layout
     where no card can sit on top of them — so the special ones are really
     clickable instead of being buried under the grid. Three of the six
     respond with a small hand-drawn firework and 「祝你有美好的一天」;
     the rest are pure decoration and never intercept a click. The layer is
     pointer-events:none except on a special leaf, so it can never disturb a
     card click or the leaf cursor. */
  function bgLeavesHTML() {
    var leaf =
      '<path d="' + LEAF_PATH + '" fill="#BCC4B2" fill-opacity=".55" ' +
      'stroke="#9CA891" stroke-width=".9" stroke-linejoin="round"/>';
    /* edge: which gutter, offset in px, vertical position in % of viewport */
    var items = [
      { side: "left",  off: 9,  top: 16, r: -26, egg: true  },
      { side: "left",  off: 14, top: 47, r: 16,  egg: false },
      { side: "left",  off: 8,  top: 78, r: 34,  egg: true  },
      { side: "right", off: 9,  top: 27, r: 24,  egg: false },
      { side: "right", off: 13, top: 55, r: -18, egg: true  },
      { side: "right", off: 8,  top: 80, r: 30,  egg: false }
    ];
    return '<div class="bg-leaves" aria-hidden="true">' +
      items.map(function (it) {
        var pos = it.side === "left" ? "left:" + it.off + "px" : "right:" + it.off + "px";
        return '<svg class="bg-leaf' + (it.egg ? ' bg-leaf--egg' : '') + '" ' +
          (it.egg ? 'data-egg="1" role="button" tabindex="-1" ' : '') +
          'viewBox="0 0 40 56" ' +
          'style="' + pos + ';top:' + it.top + '%;' +
          'transform:rotate(' + it.r + 'deg)">' + leaf + '</svg>';
      }).join("") +
      '<div class="egg-wish" id="eggWish" aria-live="polite"></div>' +
      '</div>';
  }

  /* The landing surface after the paper tear. The nine funds ARE the page —
     no brand banner, no FUND UNIVERSE entry, no full-width FX/brief band.
     FX and the weekly brief survive intact inside two sticky notes that are
     revealed by the little metal clip in the top-right corner. */
  function fundFamilyHTML(funds, code, title, cn) {
    var list = funds.filter(function (f) { return FUND_CATEGORY[f.code] === code; });
    if (!list.length) return "";
    return '<section class="fam fam--' + code.toLowerCase() + '">' +
      '<div class="fam-head">' +
        '<span class="fam-code">' + esc(code) + '</span>' +
        '<span class="fam-name">' + esc(title) + '</span>' +
        '<span class="fam-cn">' + esc(cn) + '</span>' +
        '<span class="fam-count num">' + list.length + '</span>' +
      '</div>' +
      '<div class="fund-grid fund-grid-home">' + list.map(fundCardHTML).join("") + '</div>' +
      '</section>';
  }

  /* Layout V4 — DEFAULT STATE IS THE NINE CARDS ONLY.
     The 3×3 grid fills the page; two quiet text entries sit in the top-right
     gutter (汇率 / 市场快讯). Clicking one opens a floating paper panel over
     the page (the grid dims but never moves or resizes); closing it returns to
     the complete nine-card layout. Nothing permanently occupies the right
     side, and the grid is never squeezed. */
  function infoEntriesHTML() {
    return '<nav class="info-entries" aria-label="市场信息">' +
      '<button type="button" class="info-entry" data-panel="fx" aria-expanded="false">' +
        '汇率</button>' +
      '<span class="info-entry-sep" aria-hidden="true">·</span>' +
      '<button type="button" class="info-entry" data-panel="brief" aria-expanded="false">' +
        '市场快讯</button>' +
      '</nav>';
  }

  /* Two floating paper panels, only one visible at a time. Field IDs are
     unchanged so renderFx()/loadBrief() keep working. No collection-state
     text is rendered here — readers see rate + official link, and headline +
     source + real publication date only. */
  function infoPanelsHTML() {
    return '<div class="info-panels" id="infoPanels" aria-hidden="true">' +
      '<div class="info-panel-backdrop" data-close></div>' +
      '<section class="info-panel" data-panel-body="fx" role="dialog" aria-label="今日汇率">' +
        '<button type="button" class="info-close" data-close aria-label="关闭">×</button>' +
        '<div class="ov-eyebrow">MARKET · FX</div>' +
        '<h2 class="fx-title">TODAY\'S FX</h2>' +
        '<div class="fx-sub">USD / TRY · 美元兑土耳其里拉</div>' +
        '<div class="fx-rate-row"><span class="fx-eq">1 USD =</span>' +
          '<span class="fx-rate num" id="fxRate">—</span>' +
          '<span class="fx-ccy">TRY</span></div>' +
        '<div class="fx-chg-row"><span class="fx-chg num" id="fxChg">—</span>' +
          '<span class="fx-chg-k">当日涨跌</span></div>' +
        '<div class="fx-stats" id="fxStats"></div>' +
        '<div class="fx-meta" id="fxMeta">—</div>' +
      '</section>' +
      '<section class="info-panel" data-panel-body="brief" role="dialog" aria-label="市场快讯">' +
        '<button type="button" class="info-close" data-close aria-label="关闭">×</button>' +
        '<div class="ov-eyebrow">MARKET NOTES</div>' +
        '<h2 class="ob-title">DAILY BRIEF</h2>' +
        '<ul class="ob-list" id="briefList">' +
          '<li class="ob-item ob-item--empty">正在读取快讯…</li></ul>' +
      '</section>' +
    '</div>';
  }

  function overviewHTML(data) {
    var funds = orderedFunds(data.funds);
    /* Default view: the nine funds ARE the page (full-width 3×3). The two
       entries and the floating panels are siblings out of flow, so the grid
       keeps its complete geometry at all times. */
    return '<div class="fund-home">' +
      bgLeavesHTML() +
      '<header class="fh-head">' + infoEntriesHTML() + '</header>' +
      '<div class="fund-grid fund-grid-home">' + funds.map(fundCardHTML).join("") + '</div>' +
      infoPanelsHTML() +
      '</div>';
  }

  /* /funds stays as a compatible alias — it now shows the same fund home. */
  function universeHTML(data) { return overviewHTML(data); }

  /* --------------------------------------------------------- FX (CBRT) */
  // The Overview keeps the live CBRT rate block only. The historical FX curve
  // and its 1M/3M/1Y selector were intentionally dropped from this page; the
  // /api/fx endpoint and the stored series are untouched.
  function fxSourceLink(url) {
    // User-facing link must open the official human-readable CBRT query page,
    // never the raw XML endpoint used by the backend collector.
    var srcUrl = url || "https://www.tcmb.gov.tr/kurlar/kurlar_tr.html";
    return '<a class="fx-src-link" href="' + esc(srcUrl) + '" ' +
      'target="_blank" rel="noopener noreferrer" ' +
      'title="打开土耳其央行官方汇率查询页面">' +
      'CBRT 外汇买入价（Döviz Alış） · ForexBuying ↗</a>';
  }

  function renderFx(fx) {
    var rateEl = $("fxRate");
    if (!rateEl) return;
    if (!fx || !fx.available || !fx.latest) {
      rateEl.textContent = "—";
      $("fxChg").textContent = "—";
      $("fxMeta").innerHTML = fxSourceLink();
      $("fxStats").innerHTML = "";
      return;
    }
    var L = fx.latest;
    $("fxRate").textContent = Number(L.rate).toFixed(4);
    var c = pctPlain(L.change_pct, 2);
    var chg = $("fxChg");
    chg.textContent = (L.change_pct === null || L.change_pct === undefined) ? "—" : c.text;
    chg.className = "fx-chg num " + c.cls;
    // Show the real CBRT bulletin date so a weekend/holiday rate is never
    // mistaken for today's. No fetch/update timestamp is displayed.
    var dateTxt = L.date ? "汇率日期 " + fmtDate(L.date) : "";
    $("fxMeta").innerHTML = (dateTxt ? '<span class="fx-date">' + esc(dateTxt) + '</span> · ' : '') +
      fxSourceLink(L.source_url);

    var st = fx.stats || {};
    var statRows = [
      ["前一日", (L.prev_rate === null || L.prev_rate === undefined) ? "—"
        : Number(L.prev_rate).toFixed(4)],
      ["近 30 日", (st.chg_30d === null || st.chg_30d === undefined) ? "—"
        : pctPlain(st.chg_30d, 2).text],
      ["近 1 年", (st.chg_1y === null || st.chg_1y === undefined) ? "—"
        : pctPlain(st.chg_1y, 2).text]
    ].map(function (r) {
      return '<div class="fx-stat"><span class="fs-k">' + r[0] + '</span>' +
        '<span class="fs-v num">' + esc(r[1]) + "</span></div>";
    }).join("");
    $("fxStats").innerHTML = statRows;

  }

  async function loadFx() {
    try {
      var j = await api("/api/fx?period=1m");
      renderFx(j.fx);
    } catch (e) {
      renderFx(null);
    }
  }

  /* --------------------------------------------------------- daily brief */
  // Up to four real, recently-collected market headlines. Every item keeps
  // its full title, publication date, source and original link. No "view all"
  // or test-page entry: the sticky note itself is the reading surface, and
  // nothing is invented to fill the four slots.
  async function loadBrief() {
    var list = $("briefList"), foot = $("briefFoot");
    if (!list) return;
    var j;
    try {
      j = await api("/api/news/brief?limit=4");
    } catch (e) {
      list.innerHTML = '<li class="ob-item ob-item--empty">快讯暂不可用</li>';
      return;
    }
    // Reader-facing surface only: headline + source + actual publication
    // date. Collection state / timestamps / source counts stay in the API,
    // database and collector logs for monitoring — never shown here.
    var items = j.items || [];
    if (!items.length) {
      list.innerHTML = '<li class="ob-item ob-item--empty">今日暂无快讯</li>';
      return;
    }
    list.innerHTML = items.map(function (it) {
      var src = (it.source || "").replace(/\s*(经济|Ekonomi)$/i, "");
      var date = (it.date || "").slice(0, 10);
      return '<li class="ob-item">' +
        '<a class="ob-link" href="' + esc(it.link) + '" target="_blank" rel="noopener noreferrer">' +
          '<span class="ob-t">' + esc(it.title) + "</span>" +
          '<span class="ob-meta">' +
            '<span class="ob-src">' + esc(src) + "</span>" +
            (date ? '<span class="ob-dot">·</span><span class="ob-date">' + esc(date) + "</span>" : "") +
          "</span>" +
        "</a></li>";
    }).join("");
  }

  async function loadOverviewData() {
    // Never render a cached snapshot: every view reads the live SQLite state.
    try {
      overviewCache = await api("/api/overview");
    } catch (e) {
      overviewCache = null;
      connectionError(e);
      return false;
    }
    return true;
  }

  function showView(html, title) {
    $("viewOverview").innerHTML = html;
    $("viewOverview").classList.remove("hidden");
    $("viewDetail").classList.add("hidden");
    document.title = title;
  }

  /* Two entries each open one floating paper panel. Clicking the active entry,
     the backdrop / close button, or pressing Escape closes it and returns to
     the complete nine-card layout. Document-level listeners use an
     AbortController torn down before the next bind so they never pile up. */
  var infoAbort = null;

  function bindInfoPanels() {
    var wrap = $("infoPanels");
    var entries = document.querySelectorAll(".info-entry");
    if (!wrap || !entries.length) return;
    if (infoAbort) { try { infoAbort.abort(); } catch (e) {} infoAbort = null; }
    var ac = new AbortController();
    infoAbort = ac;
    var home = document.querySelector(".fund-home");

    function close() {
      wrap.classList.remove("open");
      wrap.removeAttribute("data-active");
      wrap.setAttribute("aria-hidden", "true");
      Array.prototype.forEach.call(entries, function (b) {
        b.setAttribute("aria-expanded", "false");
      });
      if (home) home.classList.remove("info-open");
    }
    function open(name) {
      wrap.setAttribute("data-active", name);
      wrap.classList.add("open");
      wrap.setAttribute("aria-hidden", "false");
      Array.prototype.forEach.call(entries, function (b) {
        b.setAttribute("aria-expanded", b.getAttribute("data-panel") === name ? "true" : "false");
      });
      if (home) home.classList.add("info-open");
    }

    Array.prototype.forEach.call(entries, function (btn) {
      btn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var name = btn.getAttribute("data-panel");
        if (wrap.classList.contains("open") && wrap.getAttribute("data-active") === name) {
          close();
        } else {
          open(name);
        }
      }, { signal: ac.signal });
    });
    wrap.addEventListener("click", function (ev) {
      if (ev.target.hasAttribute && ev.target.hasAttribute("data-close")) close();
    }, { signal: ac.signal });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && wrap.classList.contains("open")) close();
    }, { signal: ac.signal });
  }

  /* Hidden leaf easter egg. Only leaves marked data-egg respond. A tap draws
     a tiny hand-drawn firework (irregular, muted olive / champagne / clay)
     plus the wish 「祝你有美好的一天」; both fade and clean up. Each leaf has
     an 8s cooldown so it can't be spammed. Nothing here bubbles to the cards
     and there is no circular ripple / halo. */
  function bindEasterEggs() {
    var layer = document.querySelector(".bg-leaves");
    if (!layer) return;
    var wish = $("eggWish");
    var last = new WeakMap();
    var COLORS = ["#A98C55", "#8E9D84", "#C08A78", "#B39A6A", "#9FAB98"];
    Array.prototype.forEach.call(layer.querySelectorAll(".bg-leaf--egg"), function (leaf) {
      leaf.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var now = Date.now();
        if (now - (last.get(leaf) || 0) < 8000) return;
        last.set(leaf, now);
        var host = leaf.parentNode;
        var box = leaf.getBoundingClientRect();
        var parentBox = host.getBoundingClientRect();
        var cx = box.left - parentBox.left + box.width / 2;
        var cy = box.top - parentBox.top + box.height / 2;

        // Hand-drawn burst: uneven rays + a few loose dots, no perfect circle.
        var rays = "", dots = "";
        for (var i = 0; i < 9; i++) {
          var a = (Math.PI * 2 * i / 9) + (Math.random() * .18 - .09);
          var r0 = 8 + Math.random() * 3, r1 = 22 + Math.random() * 10;
          var x0 = (cx + Math.cos(a) * r0).toFixed(1);
          var y0 = (cy + Math.sin(a) * r0).toFixed(1);
          var x1 = (cx + Math.cos(a) * r1).toFixed(1);
          var y1 = (cy + Math.sin(a) * r1).toFixed(1);
          var mx = ((cx + Math.cos(a) * (r0 + r1) / 2) + (Math.random() * 5 - 2.5)).toFixed(1);
          var my = ((cy + Math.sin(a) * (r0 + r1) / 2) + (Math.random() * 5 - 2.5)).toFixed(1);
          rays += '<path d="M' + x0 + ' ' + y0 + 'Q' + mx + ' ' + my + ' ' + x1 + ' ' + y1 + '" ' +
            'stroke="' + COLORS[i % COLORS.length] + '" fill="none" ' +
            'stroke-width="1.6" stroke-linecap="round"/>';
        }
        for (var j = 0; j < 6; j++) {
          var da = Math.random() * Math.PI * 2, dr = 26 + Math.random() * 14;
          dots += '<circle cx="' + (cx + Math.cos(da) * dr).toFixed(1) + '" cy="' +
            (cy + Math.sin(da) * dr).toFixed(1) + '" r="' + (1 + Math.random() * 1.3).toFixed(1) +
            '" fill="' + COLORS[(j + 2) % COLORS.length] + '"/>';
        }
        var burst = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        burst.setAttribute("class", "egg-burst");
        burst.setAttribute("viewBox", "0 0 " + parentBox.width + " " + parentBox.height);
        burst.setAttribute("preserveAspectRatio", "none");
        burst.innerHTML = rays + dots;
        host.appendChild(burst);

        if (wish) { wish.textContent = "祝你有美好的一天"; wish.classList.add("show"); }
        setTimeout(function () { if (wish) wish.classList.remove("show"); }, 1900);
        setTimeout(function () { if (burst.parentNode) burst.parentNode.removeChild(burst); }, 2200);
      });
    });
  }

  async function showOverview() {
    if (!await loadOverviewData()) return;
    document.body.classList.add("page-monitor");
    showView(overviewHTML(overviewCache), "Fund Overview | Turkey Fund Monitor");
    bindInfoPanels();
    bindEasterEggs();
    loadFx();
    loadBrief();
  }

  async function showUniverse() {
    if (!await loadOverviewData()) return;
    document.body.classList.add("page-monitor");
    showView(universeHTML(overviewCache), "Fund Overview | Turkey Fund Monitor");
    bindInfoPanels();
    bindEasterEggs();
    loadFx();
    loadBrief();
  }

  /* --------------------------------------------------------- donut chart */
  function donutSVG(rows, code) {
    var size = 214, cx = 107, cy = 107, r = 78, sw = 27;
    var C = 2 * Math.PI * r, offset = 0, parts = "";
    rows.forEach(function (a) {
      var color = a.color || "#8C9A7B";
      var len = C * (Number(a.percentage) / 100);
      var gap = Math.min(1.6, len * 0.22);
      var dash = Math.max(0.1, len - gap), rest = C - dash;
      if (rows.length === 1 || a.percentage >= 99.99) {
        parts += '<circle cx="' + cx + '" cy="' + cy + '" r="' + r +
          '" fill="none" stroke="' + color + '" stroke-width="' + sw + '"/>';
      } else {
        parts += '<circle cx="' + cx + '" cy="' + cy + '" r="' + r +
          '" fill="none" stroke="' + color + '" stroke-width="' + sw +
          '" stroke-dasharray="' + dash.toFixed(3) + " " + rest.toFixed(3) +
          '" stroke-dashoffset="' + (-offset).toFixed(3) +
          '" transform="rotate(-90 ' + cx + " " + cy + ')"/>';
      }
      offset += len;
    });
    return '<svg viewBox="0 0 ' + size + " " + size + '" role="img" aria-label="基金资产配置环形图">' +
      '<circle cx="' + cx + '" cy="' + cy + '" r="' + r +
      '" fill="none" stroke="#E7E4D9" stroke-width="' + sw + '"/>' + parts +
      '<text x="' + cx + '" y="' + (cy - 4) + '" text-anchor="middle" fill="#333E30" ' +
      'font-size="21" font-weight="600" style="letter-spacing:-0.02em">' + esc(code) + '</text>' +
      '<text x="' + cx + '" y="' + (cy + 18) + '" text-anchor="middle" fill="#727D6B" ' +
      'font-size="9">资产配置</text>' +
      '</svg>';
  }

  /* -------------------------------------------------------------- detail */
  var INFO_FIELDS = [
    ["last_price", "Last Price (TL)", "最新单位净值", "price"],
    ["shares", "Shares", "基金份额", "int"],
    ["total_value", "Fund Total Value (TL)", "基金总规模", "money"],
    ["category_degree", "Last 1 Year Category Degree", "近一年类别排名", "text"],
    ["investors", "Number of Investors", "投资者人数", "int"],
    ["market_share", "Market Share", "市场份额", "share"]
  ];
  function infoValue(key, v, kind) {
    if (v === null || v === undefined || v === "") return "—";
    if (kind === "price") return fmtPrice(v);
    if (kind === "int") return fmtNum(v, 0);
    if (kind === "money") return fmtNum(v, 2);
    if (kind === "share") return fmtNum(v, 2) + "%";
    return esc(v);
  }
  var RET_FIELDS = [
    ["daily_return", "Daily Return", "每日收益"],
    ["monthly_return", "Monthly Return", "月收益"],
    ["ytd_return", "YTD Return", "年初至今收益"],
    ["yearly_return", "Last 1 Year Return", "近一年收益"]
  ];

  var STATUS_CN = {
    ok: "官网已披露", not_disclosed: "官网未披露", unavailable: "官网无可用数据",
    carried_forward: "沿用上一次已核实值", unverified: "待复核",
    manual: "人工录入", import: "文件导入"
  };
  var CARRIED_STATUS = { carried_forward: 1, unverified: 1 };

  /* Per-field provenance is exposed on hover only — no extra page copy. */
  function provAttrs(meta, key) {
    var m = (meta || {})[key];
    if (!m) return { title: "", marker: "" };
    var bits = [];
    if (m.source) bits.push("来源 " + m.source);
    if (m.source_label) bits.push("官网标签 " + m.source_label);
    // V3.7: date/time provenance is not shown on any surface; the global clock
    // is the single date/time display. Raw timestamps remain in the database.
    if (m.status) bits.push("状态 " + (STATUS_CN[m.status] || m.status));
    if (m.note) bits.push(m.note);
    return {
      title: bits.join(" · "),
      marker: CARRIED_STATUS[m.status] ? '<sup class="mk">†</sup>' : ""
    };
  }

  function officialSourcesHTML(d) {
    // V4.0: three consistent official-source groups. Every group exposes the
    // same two labels: "官网" (the institution's own site) and "基金详情"
    // (that institution's page for this specific fund). The group heading
    // carries the institution name; all three groups use identical wording.
    var L = d.links || {};
    var groups = [
      { label: "基金公司", en: "Company", url: L.manager, mainLabel: "官网",
        title: (d.management_company || "") + " · 官网",
        extra: L.fund, extraLabel: "基金详情",
        extraTitle: (d.management_company || "") + " · 基金详情" },
      { label: "TEFAS", en: "TEFAS", url: L.tefas_home, mainLabel: "官网",
        title: "TEFAS · 官网",
        extra: L.tefas, extraLabel: "基金详情",
        extraTitle: "TEFAS · 基金详情" },
      { label: "KAP", en: "KAP", url: L.kap_home, mainLabel: "官网",
        title: "KAP · 官网",
        extra: L.kap, extraLabel: "基金详情",
        extraTitle: "KAP · 基金详情" }
    ];
    var items = groups.map(function (g) {
      var link = g.url
        ? '<a href="' + esc(g.url) + '" target="_blank" rel="noopener noreferrer"' +
          (g.title ? ' title="' + esc(g.title) + '"' : '') + '>' +
          esc(g.mainLabel) + ' <span class="ob-arrow">↗</span></a>'
        : '<span class="na">—</span>';
      var extra = g.extra
        ? '<a class="ob-sub" href="' + esc(g.extra) + '" target="_blank" rel="noopener noreferrer"' +
          (g.extraTitle ? ' title="' + esc(g.extraTitle) + '"' : '') + '>' +
          esc(g.extraLabel) + ' ↗</a>'
        : "";
      return '<div class="ob-item"><div class="ob-k">' + esc(g.label) +
        ' <span class="ob-en">' + esc(g.en) + '</span></div>' +
        '<div class="ob-v">' + link + extra + "</div></div>";
    }).join("");
    // V3.2: no source explanation / footnote on the page. Provenance stays in
    // the database and is available on hover; the links are plain text entries.
    return '<section class="official-bar" id="officialSources">' +
      '<div class="ob-head"><span class="ob-title">Official Sources</span>' +
      '<span class="ob-cn">官方数据入口</span></div>' +
      '<div class="ob-grid">' + items + "</div></section>";
  }

  function detailHTML(d) {
    var meta = d.field_meta || {};
    // The unit NAV is promoted out of the six-row table into the key-figure
    // band below the masthead; the remaining five fields stay in Fund
    // Information. No field is dropped — only re-ranked.
    var info = INFO_FIELDS.filter(function (f) { return f[0] !== "last_price"; }).map(function (f) {
      var p = provAttrs(meta, f[0]);
      return '<div class="info-row" title="' + esc(p.title) + '"><div><div class="ir-en">' + f[1] +
        '</div><div class="ir-cn">' + f[2] + '</div></div><div class="ir-val num">' +
        infoValue(f[0], d.info[f[0]], f[3]) + p.marker + "</div></div>";
    }).join("");

    var alloc = (d.allocation || []).map(function (a, i) {
      var b = {};
      for (var k in a) {
        if (Object.prototype.hasOwnProperty.call(a, k)) b[k] = a[k];
      }
      b.color = warmAllocColor(a.color, i);   // display colour only
      return b;
    });
    var legend = alloc.map(function (a) {
      var pct = Number(a.percentage);
      return '<div class="legend-item"><div class="li-top">' +
        '<span class="li-swatch" style="background:' + esc(a.color) + '"></span>' +
        '<div class="li-names"><div class="li-en">' + esc(a.asset_class) + '</div></div>' +
        '<div class="li-pct num">' + fmtPct2(pct) + '</div></div>' +
        '<div class="li-track"><span class="li-fill" style="width:' +
        Math.max(1.2, pct).toFixed(2) + '%;background:' + esc(a.color) + '"></span></div></div>';
    }).join("");
    if (!alloc.length) {
      legend = '<div class="legend-empty">官网未披露资产配置 · NO DISCLOSED ALLOCATION</div>';
    }
    var sumBad = (d.qc_flags || []).some(function (x) { return x.type === "allocation_sum"; });
    var total = d.allocation_total;
    var allocProv = provAttrs(meta, "allocation");

    // The four return figures sit in one quiet row under the NAV, separated by
    // hairlines — typographic, not four boxed widgets.
    var navProv = provAttrs(meta, "last_price");
    var retChips = RET_FIELDS.map(function (f) {
      var r = fmtRet(d.returns[f[0]]);
      var p = provAttrs(meta, f[0]);
      return '<div class="kf-ret" title="' + esc(p.title) + '">' +
        '<div class="kfr-k">' + f[2] + '<span class="kfr-en">' + f[1] + '</span></div>' +
        '<div class="kfr-v ' + r.cls + ' num">' + r.text + p.marker + "</div>" +
        '<div class="kfr-s">' + esc(r.sub) + "</div></div>";
    }).join("");

    // Compact dropdown switcher. Short labels are presentation metadata;
    // any additional fund returned by the API is still offered as a fallback.
    var pickerFunds = FUND_ORDER.map(function (code) {
      return { code: code, name: FUND_SHORT[code] || code };
    });
    (overviewCache ? overviewCache.funds : []).forEach(function (f) {
      if (FUND_ORDER.indexOf(f.code) < 0) {
        pickerFunds.push({ code: f.code, name: f.name || f.code });
      }
    });
    var options = pickerFunds.map(function (f) {
      return '<button type="button" class="code-option" role="option" data-code="' + esc(f.code) +
        '" aria-selected="' + (f.code === d.code ? "true" : "false") + '">' +
        '<span class="co-code">' + esc(f.code) + "</span>" +
        '<span class="co-name">' + esc(f.name) + "</span></button>";
    }).join("");

    // Reading order borrowed from a research note: masthead, key figures, the
    // NAV series (the one large data surface), then the supporting blocks.
    // V3.2: no duplicated date / system update / source lines on this panel.
    return '<div class="detail-topbar">' +
      '<a class="back-overview" href="/monitor">← Fund Universe</a>' +
      "</div>" +

      '<header class="detail-hero">' +
        '<div class="dh-title">' +
          '<span class="code-picker" id="codePicker">' +
            '<button type="button" class="code-picker-trigger" id="codeTrigger" ' +
              'aria-haspopup="listbox" aria-expanded="false" aria-label="切换基金">' +
              '<span class="dh-code">' + esc(d.code) + "</span>" +
              '<span class="code-caret" aria-hidden="true"></span>' +
            "</button>" +
            '<div class="code-menu" id="codeMenu" role="listbox" hidden>' + options + "</div>" +
          "</span>" +
          '<span class="dh-name">' + esc(FUND_SHORT[d.code] || d.name) + "</span>" +
        "</div>" +
        (d.official_name ? '<div class="dh-official">' + esc(d.official_name) + "</div>" : "") +
        (d.management_company ? '<div class="dh-mgmt">' + esc(d.management_company) + "</div>" : "") +
      "</header>" +

      '<section class="kf-band">' +
        '<div class="kf-nav"' + (navProv.title ? ' title="' + esc(navProv.title) + '"' : "") + ">" +
          '<div class="kfn-k">最新单位净值<span class="kfn-en">NAV per unit</span></div>' +
          '<div class="kfn-v num">' + infoValue("last_price", d.info.last_price, "price") +
            navProv.marker + '<span class="kfn-unit">TL</span></div>' +
        "</div>" +
        '<div class="kf-rets">' + retChips + "</div>" +
      "</section>" +

      '<section class="nav-panel"><div class="nav-head"><div>' +
        '<div class="ph-title">NAV Trend</div>' +
        '<div class="ph-cn">历史单位净值走势</div>' +
        '<div class="nav-meta" id="navMeta"></div></div>' +
        '<div class="period-tabs">' +
          ["1m", "3m", "1y"].map(function (p) {
            var label = { "1m": "近 1 个月", "3m": "近 3 个月", "1y": "近 1 年" }[p];
            return '<button class="period-btn' + (p === navPeriod ? " active" : "") +
              '" data-period="' + p + '">' + label + "</button>";
          }).join("") +
        '</div></div><div id="navBody"></div></section>' +

      '<div class="detail-lower">' +
        '<section class="panel panel-info"><div class="panel-head"><div>' +
          '<div class="ph-title">Fund Information</div>' +
          '<div class="ph-cn">基金基本信息</div></div></div>' +
          '<div class="info-rows">' + info + "</div></section>" +

        '<section class="panel panel-asset"><div class="panel-head"><div>' +
          '<div class="ph-title">基金资产配置</div>' +
          '<div class="ph-cn">Fund Asset Allocation</div></div></div>' +
          (alloc.length
            ? '<div class="asset-body"' + (allocProv.title ? ' title="' + esc(allocProv.title) + '"' : "") +
              '><div class="donut-wrap">' + donutSVG(alloc, d.code) + "</div>" +
              '<div class="legend"><div class="legend-head"><span>Asset Type / 资产类别</span>' +
              '<span>Percentage (%)</span></div>' + legend + "</div></div>"
            : '<div class="asset-empty"><div class="ae-title">官网未披露资产配置</div>' +
              '<div class="ae-sub">该基金管理公司当前页面未公开资产类别与占比，系统不使用估算数据。</div></div>') +
          '<div class="asset-foot"><div class="af-total">合计 Total<strong class="num' +
          (sumBad ? " neg" : "") + '">' + (alloc.length ? fmtPct2(total) : "—") + "</strong></div>" +
          '<div class="af-total">' + (sumBad ? "占比合计异常 · 待复核" : "") + "</div></div></section>" +
      "</div>" +

      officialSourcesHTML(d);
  }

  /* ---------------------------------------------------------- NAV chart */
  function renderNav(nav) {
    var box = $("navBody");
    if (!box) return;
    if (!nav || !nav.available || !nav.points.length) {
      $("navMeta").textContent = "";
      var reason = (nav && nav.empty_reason) || "官网未提供可验证的历史单位净值数据";
      box.innerHTML = '<div class="nav-empty"><div class="ne-title">暂无可验证的历史净值数据</div>' +
        '<div class="ne-sub">NO VERIFIED NAV HISTORY · 未使用模拟数据</div>' +
        '<div class="ne-reason">' + esc(reason) + "</div></div>";
      return;
    }
    // V3.7: no "Latest <date>" — the global clock is the only date/time surface.
    $("navMeta").textContent = nav.count + " 个真实净值日" +
      (nav.source ? " · 来源 " + nav.source : "");

    var W = 1000, H = 260, L = 76, R = 18, T = 18, B = 30;
    var pts = nav.points;
    var vals = pts.map(function (p) { return p.value; });
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    var pad = (hi - lo || 1) * 0.12;
    lo -= pad; hi += pad;
    var t0 = Date.parse(pts[0].date), t1 = Date.parse(pts[pts.length - 1].date);
    var X = function (d) { return L + (t1 === t0 ? 0 : (Date.parse(d) - t0) / (t1 - t0)) * (W - L - R); };
    var Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); };
    var line = pts.map(function (p, i) {
      return (i ? "L" : "M") + X(p.date).toFixed(1) + " " + Y(p.value).toFixed(1);
    }).join(" ");
    var grid = "", ticks = "";
    for (var i = 0; i <= 4; i++) {
      var v = lo + (hi - lo) * i / 4, y = Y(v);
      grid += '<line x1="' + L + '" y1="' + y.toFixed(1) + '" x2="' + (W - R) +
        '" y2="' + y.toFixed(1) + '" stroke="#E7E4D9" stroke-width="1"/>';
      ticks += '<text x="' + (L - 10) + '" y="' + (y + 3.5).toFixed(1) +
        '" text-anchor="end" fill="#9AA191" font-size="10">' + fmtNum(v, 2) + "</text>";
    }
    var xlabels = "";
    [0, 0.25, 0.5, 0.75, 1].forEach(function (q) {
      var idx = Math.round(q * (pts.length - 1)), p = pts[idx];
      xlabels += '<text x="' + X(p.date).toFixed(1) + '" y="' + (H - 8) +
        '" text-anchor="middle" fill="#9AA191" font-size="10">' +
        esc(p.date.slice(5).replace("-", ".")) + "</text>";
    });
    box.innerHTML = '<div class="chart-wrap" id="chartWrap">' +
      '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" id="navSvg">' +
      grid + ticks + xlabels +
      '<path d="' + line + '" fill="none" stroke="#5B6854" stroke-width="2" ' +
      'vector-effect="non-scaling-stroke" stroke-linejoin="round"/>' +
      '<line id="navCursor" x1="0" y1="' + T + '" x2="0" y2="' + (H - B) +
      '" stroke="#9AA191" stroke-width="1" stroke-dasharray="3 3" style="display:none"/>' +
      '<circle id="navDot" r="4" fill="#5B6854" stroke="#FCFAF5" stroke-width="2" style="display:none"/>' +
      "</svg><div class='nav-tooltip' id='navTip' style='display:none'></div></div>" +
      '<div class="nav-axis"><span>单位净值 (TL)</span><span>历史净值 / NAV</span></div>';

    var svg = $("navSvg"), tip = $("navTip"), cursor = $("navCursor"), dot = $("navDot");
    svg.addEventListener("mousemove", function (ev) {
      var rect = svg.getBoundingClientRect();
      var vx = (ev.clientX - rect.left) / rect.width * W;
      var nearest = null, dist = Infinity;
      pts.forEach(function (p) {
        var d = Math.abs(X(p.date) - vx);
        if (d < dist) { dist = d; nearest = p; }
      });
      if (!nearest) return;
      var x = X(nearest.date), y = Y(nearest.value);
      cursor.setAttribute("x1", x); cursor.setAttribute("x2", x); cursor.style.display = "";
      dot.setAttribute("cx", x); dot.setAttribute("cy", y); dot.style.display = "";
      tip.innerHTML = '<div class="nt-date">' + esc(fmtDate(nearest.date)) + '</div>' +
        '<b class="num">' + fmtPrice(nearest.value) + " TL</b>" +
        '<div class="nt-src">来源 ' + esc(nearest.source || "—") +
        (nearest.origin ? " · " + esc(nearest.origin) : "") + "</div>";
      tip.style.display = "";
      var wrap = $("chartWrap");
      var px = x / W * wrap.clientWidth;
      tip.style.left = Math.min(wrap.clientWidth - 150, Math.max(0, px + 12)) + "px";
      tip.style.top = Math.max(0, y / H * wrap.clientHeight - 54) + "px";
    });
    svg.addEventListener("mouseleave", function () {
      tip.style.display = "none"; cursor.style.display = "none"; dot.style.display = "none";
    });
  }

  async function loadNav(code) {
    try {
      var j = await api("/api/nav/" + encodeURIComponent(code) + "?period=" + navPeriod);
      renderNav(j.nav);
    } catch (e) {
      renderNav({ available: false });
    }
  }

  /* -------------------------------------------------------------- router */
  async function showDetail(code) {
    var j;
    try { j = await api("/api/funds/" + encodeURIComponent(code)); }
    catch (e) { connectionError(e); return; }
    var d = j.fund;
    paintHeader(d.status || (overviewCache && overviewCache.status) || {});
    document.body.classList.remove("page-monitor");
    $("viewOverview").classList.add("hidden");
    var el = $("viewDetail");
    el.classList.remove("hidden");
    if (d.empty) {
      el.innerHTML = '<div class="detail-topbar">' +
        '<a class="back-overview" href="/monitor">← Fund Universe</a></div>' +
        '<div class="nav-empty"><div class="ne-title">暂无数据</div></div>';
      return;
    }
    el.innerHTML = detailHTML(d);
    document.title = d.code + " | Turkey Fund Monitor";
    var codePicker = $("codePicker"), codeTrigger = $("codeTrigger"), codeMenu = $("codeMenu");
    if (codeTrigger && codePicker && codeMenu) {
      codeTrigger.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var open = codePicker.classList.toggle("open");
        codeTrigger.setAttribute("aria-expanded", open ? "true" : "false");
        codeMenu.hidden = !open;
      });
      codeMenu.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var opt = ev.target.closest(".code-option");
        if (!opt) return;
        codeMenu.hidden = true;
        codePicker.classList.remove("open");
        codeTrigger.setAttribute("aria-expanded", "false");
        if (opt.dataset.code && opt.dataset.code !== d.code) {
          location.hash = "#/" + encodeURIComponent(opt.dataset.code);
        }
      });
    }
    el.querySelectorAll(".period-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        navPeriod = btn.dataset.period;
        el.querySelectorAll(".period-btn").forEach(function (b) {
          b.classList.toggle("active", b === btn);
        });
        loadNav(d.code);
      });
    });
    loadNav(d.code);
  }

  function route() {
    var m = location.hash.match(/^#\/([A-Za-z0-9]+)/);
    if (m) {
      showDetail(m[1].toUpperCase());
    } else if (location.pathname.replace(/\/$/, "") === "/funds") {
      showUniverse();
    } else {
      showOverview();
    }
    window.scrollTo(0, 0);
  }

  async function boot() {
    // /?period=1m#/RAA (or 3m / 1y) opens the fund with that NAV window selected.
    var p = new URLSearchParams(location.search).get("period");
    if (["1m", "3m", "1y"].indexOf(p) >= 0) navPeriod = p;
    paintHeader({});
    tickClock();
    if (window.__clockTimer) clearInterval(window.__clockTimer);
    window.__clockTimer = setInterval(tickClock, 1000);   // live seconds, single global clock
    window.addEventListener("hashchange", route);
    document.addEventListener("click", function () {
      document.querySelectorAll(".code-picker.open").forEach(function (p) {
        p.classList.remove("open");
        var t = p.querySelector(".code-picker-trigger");
        var m = p.querySelector(".code-menu");
        if (t) t.setAttribute("aria-expanded", "false");
        if (m) m.hidden = true;
      });
    });
    route();                        // route() itself fetches /api/overview
  }
  boot();
})();

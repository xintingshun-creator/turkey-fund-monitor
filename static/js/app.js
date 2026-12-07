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
  function trNum(v, digits) {
    if (v === null || v === undefined || v === "") return "—";
    var n = Number(v);
    if (!isFinite(n)) return "—";
    return n.toLocaleString("tr-TR", {
      minimumFractionDigits: digits, maximumFractionDigits: digits
    });
  }
  function priceDigits(v) {
    var s = String(v), i = s.indexOf(".");
    return i < 0 ? 2 : Math.min(8, Math.max(2, s.length - i - 1));
  }
  function fmtPrice(v) { return trNum(v, priceDigits(v)); }
  function fmtRet(v) {
    if (v === null || v === undefined || v === "") {
      return { text: "—", cls: "na", sub: "数据未披露" };
    }
    var n = Number(v);
    var body = Math.abs(n).toFixed(4).replace(".", ",");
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
  function fmtPct2(v) { return v === null || v === undefined ? "—" : trNum(v, 2) + "%"; }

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
      '均由后端从数据库实时读取。<br>' +
      '请稍后刷新重试；若持续无法连接，请检查后端服务是否正常运行。</div>' +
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
    if (Math.abs(n) >= 1e9) return trNum(n / 1e9, 3) + " bn";
    if (Math.abs(n) >= 1e6) return trNum(n / 1e6, 1) + " mn";
    return trNum(n, 0);
  }
  function pctPlain(v, digits) {
    if (v === null || v === undefined) return { text: "—", cls: "na" };
    var n = Number(v);
    var body = Math.abs(n).toFixed(digits === undefined ? 2 : digits).replace(".", ",");
    return { text: (n > 0 ? "+" : n < 0 ? "-" : "") + body + "%",
             cls: n > 0 ? "pos" : n < 0 ? "neg" : "flat" };
  }

  function overviewHTML(data) {
    var cards = data.funds.map(function (f) {
      if (f.empty) {
        return '<a class="fund-card" href="#/' + esc(f.code) + '"><div class="fc-top">' +
          '<div class="fc-code">' + esc(f.code) + '</div></div>' +
          '<div class="fc-name">' + esc(f.name) + '</div>' +
          '<div class="fc-list"><div class="fc-row"><span class="fc-rk">最新单位净值</span>' +
          '<span class="fc-rv na">—</span></div></div></a>';
      }
      var rows = [
        ["基金总规模 (TL)", trNum(f.total_value, 2), "num"],
        ["日收益率", pctPlain(f.daily_return, 2)],
        ["月收益率", pctPlain(f.monthly_return, 2)],
        ["YTD", pctPlain(f.ytd_return, 2)],
        ["近一年收益率", pctPlain(f.yearly_return, 2)]
      ].map(function (r) {
        var val = r[2] === "num"
          ? '<span class="num">' + r[1] + "</span>"
          : '<span class="num ' + r[1].cls + '">' + r[1].text + "</span>";
        return '<div class="fc-row"><span class="fc-rk">' + r[0] +
          '</span><span class="fc-rv">' + val + "</span></div>";
      }).join("");
      return '<a class="fund-card" href="#/' + esc(f.code) + '" aria-label="查看 ' + esc(f.code) + ' 详情">' +
        '<div class="fc-top"><div class="fc-code">' + esc(f.code) + '</div></div>' +
        '<div class="fc-name">' + esc(f.name) + '</div>' +
        '<div class="fc-rule"></div>' +
        '<div class="fc-primary-k">最新单位净值 · TL</div>' +
        '<div class="fc-price num">' + fmtPrice(f.last_price) + '</div>' +
        '<div class="fc-list">' + rows + '</div>' +
        '<div class="fc-foot"><span class="fc-cta">View Fund Detail</span><span class="fc-arrow">&rarr;</span></div>' +
        '</a>';
    }).join("");
    return '<div class="fund-grid fund-grid-overview">' + cards + "</div>" +
      '<section class="fx-panel" id="fxPanel">' +
        '<div class="fx-left">' +
          '<div class="fx-title">USD / TRY<span>美元兑土耳其里拉</span></div>' +
          '<div class="fx-rate-row"><span class="fx-eq">1 USD =</span>' +
            '<span class="fx-rate num" id="fxRate">—</span><span class="fx-ccy">TRY</span></div>' +
          '<div class="fx-chg-row"><span class="fx-chg" id="fxChg">—</span>' +
            '<span class="fx-chg-k">当日涨跌</span></div>' +
          '<div class="fx-stats" id="fxStats"></div>' +
          '<div class="fx-meta" id="fxMeta">—</div>' +
        '</div>' +
        '<div class="fx-right">' +
          '<div class="fx-right-head"><div class="fx-right-title">历史汇率</div>' +
            '<div class="period-tabs" id="fxTabs">' +
              ["1m", "3m", "1y"].map(function (p) {
                var label = { "1m": "1个月", "3m": "3个月", "1y": "1年" }[p];
                return '<button class="period-btn' + (p === fxPeriod ? " active" : "") +
                  '" data-fx="' + p + '">' + label + "</button>";
              }).join("") +
            '</div></div>' +
          '<div id="fxBody" class="fx-body"></div>' +
        '</div>' +
      "</section>";
  }

  /* --------------------------------------------------------- FX (CBRT) */
  var fxPeriod = "1m";

  function renderFx(fx) {
    var body = $("fxBody");
    if (!body) return;
    if (!fx || !fx.available || !fx.latest) {
      $("fxRate").textContent = "—";
      $("fxChg").textContent = "—";
      $("fxMeta").textContent = (fx && fx.empty_reason) || "CBRT 官方汇率尚未采集";
      body.innerHTML = '<div class="fx-empty">暂无 CBRT 官方汇率数据</div>';
      return;
    }
    var L = fx.latest;
    $("fxRate").textContent = Number(L.rate).toFixed(4).replace(".", ",");
    var c = pctPlain(L.change_pct, 2);
    var chg = $("fxChg");
    chg.textContent = (L.change_pct === null || L.change_pct === undefined) ? "—" : c.text;
    chg.className = "fx-chg num " + c.cls;
    // V3.7: no data date / bulletin date here — the global clock is the only
    // date/time surface. Provenance stays stored in the backend.
    $("fxMeta").textContent = "CBRT 外汇卖出价（Döviz Satış） · ForexSelling";

    var st = fx.stats || {};
    var statRows = [
      ["前一日", (L.prev_rate === null || L.prev_rate === undefined) ? "—"
        : Number(L.prev_rate).toFixed(4).replace(".", ",")],
      ["近 30 日", (st.chg_30d === null || st.chg_30d === undefined) ? "—"
        : pctPlain(st.chg_30d, 2).text],
      ["近 1 年", (st.chg_1y === null || st.chg_1y === undefined) ? "—"
        : pctPlain(st.chg_1y, 2).text]
    ].map(function (r) {
      return '<div class="fx-stat"><span class="fs-k">' + r[0] + '</span>' +
        '<span class="fs-v num">' + esc(r[1]) + "</span></div>";
    }).join("");
    $("fxStats").innerHTML = statRows;

    var pts = fx.points || [];
    if (pts.length < 2) {
      body.innerHTML = '<div class="fx-empty">该周期暂无足够官方汇率数据</div>';
      return;
    }
    var W = 900, H = 250, L0 = 62, R0 = 16, T0 = 14, B0 = 26;
    var vals = pts.map(function (p) { return p.rate; });
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    var pad = (hi - lo || 1) * 0.15;
    lo -= pad; hi += pad;
    var t0 = Date.parse(pts[0].date), t1 = Date.parse(pts[pts.length - 1].date);
    var X = function (d) { return L0 + (t1 === t0 ? 0 : (Date.parse(d) - t0) / (t1 - t0)) * (W - L0 - R0); };
    var Y = function (v) { return T0 + (hi - v) / (hi - lo) * (H - T0 - B0); };
    var line = pts.map(function (p, i) {
      return (i ? "L" : "M") + X(p.date).toFixed(1) + " " + Y(p.rate).toFixed(1);
    }).join(" ");
    var grid = "", ticks = "";
    for (var i = 0; i <= 4; i++) {
      var v = lo + (hi - lo) * i / 4, y = Y(v);
      grid += '<line x1="' + L0 + '" y1="' + y.toFixed(1) + '" x2="' + (W - R0) +
        '" y2="' + y.toFixed(1) + '" stroke="#e6edf5" stroke-width="1"/>';
      ticks += '<text x="' + (L0 - 10) + '" y="' + (y + 3.5).toFixed(1) +
        '" text-anchor="end" fill="#93a2b5" font-size="10">' +
        trNum(v, 4) + "</text>";
    }
    var xlabels = "";
    [0, 0.25, 0.5, 0.75, 1].forEach(function (q) {
      var idx = Math.round(q * (pts.length - 1)), p = pts[idx];
      xlabels += '<text x="' + X(p.date).toFixed(1) + '" y="' + (H - 6) +
        '" text-anchor="middle" fill="#93a2b5" font-size="10">' +
        esc(p.date.slice(5).replace("-", ".")) + "</text>";
    });
    body.innerHTML = '<div class="chart-wrap" id="fxChartWrap">' +
      '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" id="fxSvg">' +
      grid + ticks + xlabels +
      '<path d="' + line + '" fill="none" stroke="#12305b" stroke-width="1.8" ' +
      'vector-effect="non-scaling-stroke" stroke-linejoin="round"/>' +
      '<line id="fxCursor" x1="0" y1="' + T0 + '" x2="0" y2="' + (H - B0) +
      '" stroke="#93a2b5" stroke-width="1" stroke-dasharray="3 3" style="display:none"/>' +
      '<circle id="fxDot" r="3.5" fill="#12305b" stroke="#ffffff" stroke-width="2" style="display:none"/>' +
      "</svg><div class='nav-tooltip' id='fxTip' style='display:none'></div></div>" +
      '<div class="nav-axis"><span>1 USD 兑 TRY</span><span>' + pts.length +
      ' 个官方交易日</span></div>';

    var svg = $("fxSvg"), tip = $("fxTip"), cursor = $("fxCursor"), dot = $("fxDot");
    svg.addEventListener("mousemove", function (ev) {
      var rect = svg.getBoundingClientRect();
      var vx = (ev.clientX - rect.left) / rect.width * W;
      var nearest = null, dist = Infinity;
      pts.forEach(function (p) {
        var d = Math.abs(X(p.date) - vx);
        if (d < dist) { dist = d; nearest = p; }
      });
      if (!nearest) return;
      var x = X(nearest.date), y = Y(nearest.rate);
      cursor.setAttribute("x1", x); cursor.setAttribute("x2", x); cursor.style.display = "";
      dot.setAttribute("cx", x); dot.setAttribute("cy", y); dot.style.display = "";
      tip.innerHTML = '<div>' + esc(fmtDate(nearest.date)) + '</div>' +
        '<b class="num">1 USD = ' + Number(nearest.rate).toFixed(4).replace(".", ",") + " TRY</b>" +
        '<div class="nt-src">来源 CBRT · 外汇卖出价</div>';
      tip.style.display = "";
      var wrap = $("fxChartWrap");
      var px = x / W * wrap.clientWidth;
      tip.style.left = Math.min(wrap.clientWidth - 190, Math.max(0, px + 12)) + "px";
      tip.style.top = Math.max(0, y / H * wrap.clientHeight - 54) + "px";
    });
    svg.addEventListener("mouseleave", function () {
      tip.style.display = "none"; cursor.style.display = "none"; dot.style.display = "none";
    });
  }

  async function loadFx() {
    try {
      var j = await api("/api/fx?period=" + fxPeriod);
      renderFx(j.fx);
    } catch (e) {
      renderFx(null);
    }
  }

  async function showOverview() {
    // V3.2: never render a cached snapshot. After a real update the page must
    // show the values currently in SQLite, not the ones fetched at boot().
    try {
      overviewCache = await api("/api/overview");
    } catch (e) {
      overviewCache = null;        // no cached/local fallback of any kind
      connectionError(e);
      return;
    }
    paintHeader(overviewCache.status);
    $("viewOverview").innerHTML = overviewHTML(overviewCache);
    $("viewOverview").classList.remove("hidden");
    $("viewDetail").classList.add("hidden");
    document.title = "Turkey Fund Monitor | 土耳其重点基金监测";
    var tabs = $("fxTabs");
    if (tabs) {
      tabs.addEventListener("click", function (ev) {
        var btn = ev.target.closest("button[data-fx]");
        if (!btn) return;
        fxPeriod = btn.dataset.fx;
        tabs.querySelectorAll("button").forEach(function (b) {
          b.classList.toggle("active", b === btn);
        });
        loadFx();
      });
    }
    loadFx();
  }

  /* --------------------------------------------------------- donut chart */
  function donutSVG(rows, code) {
    var size = 214, cx = 107, cy = 107, r = 78, sw = 27;
    var C = 2 * Math.PI * r, offset = 0, parts = "";
    rows.forEach(function (a) {
      var color = a.color || "#93a9c0";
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
      '" fill="none" stroke="#e6edf5" stroke-width="' + sw + '"/>' + parts +
      '<text x="' + cx + '" y="' + (cy - 4) + '" text-anchor="middle" fill="#0d234a" ' +
      'font-size="21" font-weight="600" style="letter-spacing:-0.02em">' + esc(code) + '</text>' +
      '<text x="' + cx + '" y="' + (cy + 18) + '" text-anchor="middle" fill="#64758c" ' +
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
    if (kind === "int") return trNum(v, 0);
    if (kind === "money") return trNum(v, 2);
    if (kind === "share") return trNum(v, 2) + "%";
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
    var groups = [
      { label: "基金管理公司官网", en: "Management Company", url: d.links.manager,
        name: d.management_company, extra: d.links.fund },
      { label: "TEFAS 基金详情页", en: "TEFAS", url: d.links.tefas, name: "TEFAS" },
      { label: "KAP 公共披露平台", en: "KAP", url: d.links.kap, name: "KAP" }
    ];
    var items = groups.map(function (g) {
      var link = g.url
        ? '<a href="' + esc(g.url) + '" target="_blank" rel="noopener noreferrer">' +
          esc(g.name || g.label) + ' <span class="ob-arrow">↗</span></a>'
        : '<span class="na">—</span>';
      var extra = g.extra
        ? '<a class="ob-sub" href="' + esc(g.extra) + '" target="_blank" rel="noopener noreferrer">基金页面 ↗</a>'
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
    var info = INFO_FIELDS.map(function (f) {
      var p = provAttrs(meta, f[0]);
      return '<div class="info-row" title="' + esc(p.title) + '"><div><div class="ir-en">' + f[1] +
        '</div><div class="ir-cn">' + f[2] + '</div></div><div class="ir-val num">' +
        infoValue(f[0], d.info[f[0]], f[3]) + p.marker + "</div></div>";
    }).join("");

    var alloc = d.allocation || [];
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

    var rets = RET_FIELDS.map(function (f) {
      var r = fmtRet(d.returns[f[0]]);
      var p = provAttrs(meta, f[0]);
      return '<div class="ret-card" title="' + esc(p.title) + '"><div class="rt-en">' + f[1] + '</div>' +
        '<div class="rt-cn">' + f[2] + '</div>' +
        '<div class="rt-val ' + r.cls + ' num">' + r.text + p.marker + '</div>' +
        '<div class="rt-sub">' + r.sub + "</div></div>";
    }).join("");

    var tabs = (overviewCache ? overviewCache.funds : []).map(function (f) {
      return '<a class="fs-tab' + (f.code === d.code ? " active" : "") + '" href="#/' + esc(f.code) + '">' +
        '<span class="fs-code">' + esc(f.code) + '</span><span class="fs-name">' + esc(f.name) +
        "</span></a>";
    }).join("");

    // V3.2: no duplicated 基金数据日期 / 系统更新时间 / 来源 lines. The header
    // alone carries the Beijing calendar date; all three backend timestamps
    // remain stored separately in the database for traceability.
    return '<div class="crumbs"><a href="#/">Overview 总览</a><span class="sep">/</span>' +
      '<span class="cur">' + esc(d.code) + " · " + esc(d.name) + "</span></div>" +
      '<nav class="fund-switch">' + tabs +
      '<span class="fs-spacer"></span><a class="fs-back" href="#/">&larr; 返回总览</a></nav>' +
      '<div class="detail-hero"><div><div class="dh-title"><span class="dh-code">' + esc(d.code) + '</span>' +
      '<span class="dh-name">' + esc(d.name) + "</span></div>" +
      (d.official_name ? '<div class="dh-official">' + esc(d.official_name) + "</div>" : "") +
      "</div></div>" +

      '<div class="detail-grid">' +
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

        '<section class="panel panel-return"><div class="panel-head"><div>' +
          '<div class="ph-title">Return Information</div>' +
          '<div class="ph-cn">收益表现</div></div></div>' +
          '<div class="return-grid">' + rets + "</div></section>" +
      "</div>" +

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
        '" y2="' + y.toFixed(1) + '" stroke="#e6edf5" stroke-width="1"/>';
      ticks += '<text x="' + (L - 10) + '" y="' + (y + 3.5).toFixed(1) +
        '" text-anchor="end" fill="#93a2b5" font-size="10">' + trNum(v, 2) + "</text>";
    }
    var xlabels = "";
    [0, 0.25, 0.5, 0.75, 1].forEach(function (q) {
      var idx = Math.round(q * (pts.length - 1)), p = pts[idx];
      xlabels += '<text x="' + X(p.date).toFixed(1) + '" y="' + (H - 8) +
        '" text-anchor="middle" fill="#93a2b5" font-size="10">' +
        esc(p.date.slice(5).replace("-", ".")) + "</text>";
    });
    box.innerHTML = '<div class="chart-wrap" id="chartWrap">' +
      '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" id="navSvg">' +
      grid + ticks + xlabels +
      '<path d="' + line + '" fill="none" stroke="#12305b" stroke-width="2" ' +
      'vector-effect="non-scaling-stroke" stroke-linejoin="round"/>' +
      '<line id="navCursor" x1="0" y1="' + T + '" x2="0" y2="' + (H - B) +
      '" stroke="#93a2b5" stroke-width="1" stroke-dasharray="3 3" style="display:none"/>' +
      '<circle id="navDot" r="4" fill="#12305b" stroke="#ffffff" stroke-width="2" style="display:none"/>' +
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
    $("viewOverview").classList.add("hidden");
    var el = $("viewDetail");
    el.classList.remove("hidden");
    if (d.empty) {
      el.innerHTML = '<div class="crumbs"><a href="#/">Overview 总览</a></div>' +
        '<div class="nav-empty"><div class="ne-title">暂无数据</div></div>';
      return;
    }
    el.innerHTML = detailHTML(d);
    document.title = d.code + " | Turkey Fund Monitor";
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
    if (m) showDetail(m[1].toUpperCase()); else showOverview();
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
    route();                        // route() itself fetches /api/overview
  }
  boot();
})();

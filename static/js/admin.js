/* Turkey Fund Monitor V4.4 — Data Management page.
   All edits go through the API into SQLite. Identity columns (code / official
   name / management company / display alias / official links) are kept
   separate from the collected numeric fields.
   V4.4: history tab is redesigned as one clean workspace in two stacked
   sections — (1) query + results, (2) export. Manual import UI is removed
   (backend import API is kept for the automated pipeline). Export still
   contains only the six business fund datasets. */
(function () {
  "use strict";

  var state = null, currentCode = null, activeTab = "edit";
  var $ = function (id) { return document.getElementById(id); };

  /* History query state (multi-fund, business data type, date range). */
  var histFilter = {
    codes: [], data_type: "snapshots", date_from: "", date_to: "",
    sort_order: "date_desc", page: 1, page_size: 50, touched: false
  };
  /* Export state: default = current fund + all six business datasets. */
  var exportSel = {
    codes: [], initialized: false, touched: false,
    datasets: { current: true, snapshots: true, nav: true, size: true,
                returns: true, investors: true },
    date_from: "", date_to: ""
  };

  var DATASET_LABELS = {
    current: "当前基金数据 Current",
    snapshots: "完整历史快照 Snapshots",
    nav: "历史净值 NAV History",
    size: "历史规模 Size History",
    returns: "历史收益率 Returns History",
    investors: "历史投资者人数 Investors History"
  };
  var DATASET_ORDER = ["current", "snapshots", "nav", "size", "returns", "investors"];
  var TYPE_LABELS = {
    snapshots: "每日基金数据快照 Snapshots",
    nav: "历史净值 NAV History",
    size: "历史规模 Size History",
    returns: "历史收益率 Returns History",
    investors: "历史投资者人数 Investors History"
  };

  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  async function api(url, opts) {
    var r = await fetch(url, Object.assign({ cache: "no-store" }, opts || {}));
    var j = await r.json();
    if (!j.ok) throw new Error(j.error || ("HTTP " + r.status));
    return j;
  }
  function put(url, body) {
    return api(url, { method: "PUT", headers: { "Content-Type": "application/json" },
                       body: JSON.stringify(body) });
  }
  function msg(text, kind) {
    $("msgBox").innerHTML = '<div class="msg ' + (kind || "") + '">' + esc(text) + "</div>";
    if (kind !== "err") setTimeout(function () { $("msgBox").innerHTML = ""; }, 4500);
  }
  function val(v) { return v === null || v === undefined ? "" : v; }
  /* International display format: comma thousands, period decimal. Inputs
     keep the raw numeric value; only the read-only display cells format. */
  function numFmt(v, maxDigits) {
    if (v === null || v === undefined || v === "") return "—";
    var n = Number(v);
    if (!isFinite(n)) return String(v);
    return n.toLocaleString("en-US", {
      maximumFractionDigits: maxDigits === undefined ? 6 : maxDigits
    });
  }

  /* V3.1: all system-facing times are Beijing time (UTC+8). */
  function cnTime(s) {
    if (!s) return "—";
    try {
      return new Intl.DateTimeFormat("zh-CN", {
        timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit",
        day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false
      }).format(new Date(s)).replace(/\//g, ".") + " CST";
    } catch (e) { return String(s); }
  }
  function cur() {
    return state.funds.filter(function (f) { return f.code === currentCode; })[0];
  }

  /* V3.7: the global clock is the only date/time surface on every page. */
  var WD = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
  function tickClock() {
    try {
      var parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, weekday: "short"
      }).formatToParts(new Date());
      var g = {}; parts.forEach(function (p) { g[p.type] = p.value; });
      var d = $("gcDate"), w = $("gcWeekday"), t = $("gcTime");
      if (d) d.textContent = g.year + "." + g.month + "." + g.day;
      if (w) w.textContent = WD[["Sun","Mon","Tue","Wed","Thu","Fri","Sat"].indexOf(g.weekday)] || "";
      if (t) t.textContent = (g.hour || "00") + ":" + (g.minute || "00") + ":" + (g.second || "00");
    } catch (e) {}
  }
  function paintHeader() {
    var s = state.status;
    var c = $("hdStatus");
    if (c) {
      c.textContent = s.status_label || "—";
      c.className = "status-chip s-" + (s.status || "none");
    }
    tickClock();
  }

  function fundList() {
    $("fundList").innerHTML = state.funds.map(function (f) {
      return '<div class="as-item' + (f.code === currentCode ? " active" : "") +
        '" data-code="' + esc(f.code) + '"><span class="as-code">' + esc(f.code) +
        '</span><span>' + esc(f.display_name || f.name) + '</span><span class="as-order num">' +
        f.display_order + "</span></div>";
    }).join("");
    $("fundList").querySelectorAll(".as-item").forEach(function (el) {
      el.addEventListener("click", function () {
        currentCode = el.dataset.code;
        histFilter.codes = [el.dataset.code];
        histFilter.page = 1;
        if (!exportSel.touched) exportSel.codes = [el.dataset.code];
        fundList(); renderEdit();
        if (activeTab === "history") renderHistory();
      });
    });
  }

  /* ------------------------------------------------------------- edit tab */
  var DATA_FIELDS = [
    ["last_price", "last_price"], ["shares", "shares"], ["total_value", "total_value"],
    ["investors", "investors"], ["market_share", "market_share"],
    ["category_degree", "category_degree"], ["daily_return", "daily_return"],
    ["monthly_return", "monthly_return"], ["ytd_return", "ytd_return"],
    ["yearly_return", "yearly_return"], ["data_date", "data_date"]
  ];
  var IDENTITY_FIELDS = [
    ["code", "基金代码 / Fund Code"],
    ["display_name", "展示简称 / Display Name"],
    ["official_name", "正式登记名称 / Official Name"],
    ["management_company", "管理公司 / Management Company"],
    ["display_order", "展示顺序 / Display Order"],
    ["manager_url", "公司官网 URL"],
    ["fund_url", "基金官方页面 URL"],
    ["tefas_url", "TEFAS 详情页 URL"],
    ["kap_url", "KAP 披露页 URL"],
    ["tefas_status", "TEFAS 状态说明"]
  ];
  var STATUS_CN = {
    ok: "官网已披露", not_disclosed: "官网未披露", unavailable: "官网无可用数据",
    carried_forward: "沿用上次已核实值", unverified: "待复核",
    manual: "人工录入", import: "文件导入"
  };

  function provenanceHTML(f) {
    var meta = f.field_meta || {};
    var keys = Object.keys(meta).sort();
    var rows = keys.map(function (k) {
      var m = meta[k];
      var date = m.data_date ? String(m.data_date).slice(0, 10) : "—";
      var when = m.retrieved_at ? cnTime(m.retrieved_at) : "—";
      var st = STATUS_CN[m.status] || m.status || "—";
      return "<tr><td>" + esc(state.field_labels[k] || k) + "</td><td>" +
        esc(m.source || "—") + "</td><td>" + esc(m.source_label || "—") +
        "</td><td class='val num'>" + esc(date) + "</td><td>" + esc(when) +
        "</td><td>" + esc(st) + "</td><td>" + esc(m.note || "") + "</td></tr>";
    }).join("");
    return '<section class="hd-panel hd-panel-last"><div class="hd-panel-head">' +
      '<h2>Field Provenance <span>/ 字段来源 · ' + esc(f.code) + '</span></h2>' +
      '<p>逐字段记录来源、官网原始标签、数据日期、采集时间与状态 — 只读，供核对。</p></div>' +
      '<div class="hd-tablewrap"><table class="hd-table"><thead><tr><th>字段</th><th>来源</th>' +
      '<th>官网原始标签</th><th>数据日期</th><th>采集时间</th><th>状态</th><th>说明</th>' +
      '</tr></thead><tbody>' + (rows || '<tr><td colspan="7">暂无记录</td></tr>') +
      '</tbody></table></div></section>';
  }

  function renderEdit() {
    var f = cur();
    if (!f) { $("tabEdit").innerHTML = ""; return; }
    var labels = state.field_labels || {};
    var rows = DATA_FIELDS.map(function (pair) {
      var k = pair[0], locked = f.locks.indexOf(k) >= 0;
      var raw = val(f.data[k]);
      var type = k === "data_date" ? "date" : (k === "category_degree" ? "text" : "number");
      var shown = (type === "number" && raw !== "") ? numFmt(raw) : (raw === "" ? "—" : raw);
      return '<tr class="we-row' + (locked ? " locked" : "") + '">' +
        '<td class="we-fname">' + esc(labels[k] || k) + "</td>" +
        '<td class="we-current num">' + esc(shown) + "</td>" +
        '<td class="we-new"><input class="hd-input we-input" data-field="' + k +
          '" data-original="' + esc(raw) + '" type="' + type + '"' +
          (type === "number" ? ' step="any"' : "") + ' value="' + esc(raw) + '"></td>' +
        '<td class="we-state"><button class="we-lock' + (locked ? " on" : "") +
          '" data-lock="' + k + '" data-locked="' + (locked ? "1" : "0") +
          '" title="' + (locked ? "点击解锁，恢复自动采集" : "点击锁定，保留手动值") + '">' +
          (locked ? "已锁定" : "自动") + "</button></td></tr>";
    }).join("");

    var identity = IDENTITY_FIELDS.map(function (pair) {
      var k = pair[0];
      return '<div class="hd-field"><label class="hd-lbl" for="id_' + k + '">' +
        esc(pair[1]) + '</label><input class="hd-input" id="id_' + k +
        '" data-identity="' + k + '" data-original="' +
        esc(val(f[k])) + '" value="' + esc(val(f[k])) + '"></div>';
    }).join("");

    var allocRows = f.allocation.map(function (a, i) {
      return '<div class="alloc-row" data-alloc="' + i + '">' +
        '<input class="hd-input" data-a="asset_class" value="' + esc(a.asset_class) + '">' +
        '<input class="hd-input" data-a="percentage" type="number" step="any" value="' + esc(a.percentage) + '">' +
        '<input class="hd-input" data-a="color" value="' + esc(a.color) + '">' +
        '<button class="we-del" data-del="' + i + '" aria-label="删除">×</button></div>';
    }).join("");

    /* Compact fund switcher — same pill language as the history workbench. */
    var fundChips = state.funds.map(function (x) {
      return '<button type="button" class="hd-fund' + (x.code === currentCode ? " on" : "") +
        '" data-ed-fund="' + esc(x.code) + '"><span class="hd-fund-code">' +
        esc(x.code) + '</span><span class="hd-fund-name">' +
        esc(x.display_name || x.name) + "</span></button>";
    }).join("");

    var dataDate = f.data && f.data.data_date ? String(f.data.data_date).slice(0, 10) : "—";
    var changeCount = 0;

    $("tabEdit").innerHTML =
      '<section class="hd-panel">' +
      '<div class="hd-panel-head"><h2>Data Editor <span>/ 数据编辑</span></h2>' +
      '<p>当前工作台 · <b>' + esc(f.display_name || f.name) + "</b> (" + esc(f.code) +
      ") · 数据日期 " + esc(dataDate) +
      "。修改后保存即锁定该字段，自动采集不再覆盖；解锁可恢复采集值。</p></div>" +
      '<div class="hd-field hd-field-wide"><label class="hd-lbl">切换基金 <em>Fund · 点击切换工作台</em></label>' +
      '<div class="hd-funds" id="edFunds">' + fundChips + "</div></div>" +
      '<div class="hd-divider"></div>' +
      '<div class="we-subhead"><span class="we-subtitle">数据字段</span>' +
      '<em>Data Fields</em><span class="we-subnote">浅色为采集值；修改后高亮，保存生效</span></div>' +
      '<div class="hd-tablewrap"><table class="hd-table we-table"><thead><tr>' +
      '<th>字段 Field</th><th>当前值（采集）</th><th>手动新值 New Value</th><th>状态</th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<div class="hd-actions"><button class="hd-btn primary" id="saveFields">保存修改并锁定</button>' +
      '<button class="hd-btn ghost" id="resetFields">撤销改动</button>' +
      '<span class="we-change" id="weChange"></span></div>' +
      "</section>" +

      '<section class="hd-panel"><div class="hd-panel-head">' +
      '<h2>Identity & Official Links <span>/ 身份与官方入口</span></h2>' +
      '<p>展示简称不会覆盖正式登记名称；官方链接仅作披露，不影响数值采集。</p></div>' +
      '<div class="hd-fields">' + identity + "</div>" +
      '<div class="hd-actions"><button class="hd-btn primary" id="saveIdentity">保存身份与链接</button></div>' +
      "</section>" +

      '<section class="hd-panel"><div class="hd-panel-head">' +
      '<h2>Asset Allocation <span>/ 资产配置</span></h2>' +
      '<p>分类名称按官网原文填写，不为凑满 100% 而调整数据。</p></div>' +
      '<div class="we-alloc-head"><span>资产类别</span><span>占比 %</span><span>颜色</span><span></span></div>' +
      '<div id="allocList">' + allocRows + "</div>" +
      '<div class="hd-actions"><button class="hd-btn" id="addAlloc">＋ 新增一行</button>' +
      '<button class="hd-btn primary" id="saveAlloc">保存资产配置</button></div>' +
      "</section>" +

      provenanceHTML(f);

    bindEdit();
  }

  function bindEdit() {
    /* Fund switcher */
    $("edFunds").querySelectorAll("[data-ed-fund]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        currentCode = btn.dataset.edFund;
        histFilter.codes = [currentCode];
        histFilter.page = 1;
        if (!exportSel.touched) exportSel.codes = [currentCode];
        fundList();
        renderEdit();
        if (activeTab === "history") renderHistory();
      });
    });

    /* Live edit state: mark changed rows and keep a running count. */
    function syncChanges() {
      var inputs = $("tabEdit").querySelectorAll("[data-field]");
      var n = 0;
      inputs.forEach(function (el) {
        var changed = String(el.value) !== String(el.dataset.original);
        el.classList.toggle("changed", changed);
        el.closest(".we-row").classList.toggle("changed", changed);
        if (changed) n++;
      });
      var badge = $("weChange");
      if (badge) badge.textContent = n ? (n + " 处未保存") : "";
    }
    $("tabEdit").querySelectorAll("[data-field]").forEach(function (el) {
      el.addEventListener("input", syncChanges);
      el.addEventListener("change", syncChanges);
    });
    syncChanges();

    /* Undo all unsaved data-field edits back to their collected values. */
    $("resetFields").addEventListener("click", function () {
      $("tabEdit").querySelectorAll("[data-field]").forEach(function (el) {
        el.value = el.dataset.original;
      });
      syncChanges();
      msg("已撤销未保存的字段改动", "ok");
    });

    $("saveIdentity").addEventListener("click", async function () {
      var f = cur(), target = currentCode;
      try {
        var inputs = $("tabEdit").querySelectorAll("[data-identity]");
        // The code may change; apply it first so later calls address the right row.
        var codeEl = $("tabEdit").querySelector('[data-identity="code"]');
        var newCode = codeEl.value.trim().toUpperCase();
        if (newCode !== target) {
          await put("/api/admin/fields", { code: target, field: "code",
                                           value: newCode, lock: false });
          currentCode = newCode;
        }
        var official = "";
        var n = 0;
        for (var i = 0; i < inputs.length; i++) {
          var el = inputs[i], key = el.dataset.identity;
          if (key === "code") continue;
          if (String(el.value) === String(el.dataset.original)) {
            if (key === "official_name") official = el.value;
            continue;
          }
          await put("/api/admin/fields", { code: currentCode, field: key,
                                           value: el.value, lock: false });
          if (key === "official_name") official = el.value;
          n++;
        }
        // `name` mirrors the registered name; the short alias never touches it.
        if (official) {
          await put("/api/admin/fields", { code: currentCode, field: "name",
                                           value: official, lock: false });
        }
        await refresh();
        msg(n ? ("已保存 " + n + " 个身份字段") : "没有需要保存的修改", "ok");
      } catch (e) { msg(e.message, "err"); }
    });

    $("saveFields").addEventListener("click", async function () {
      var inputs = $("tabEdit").querySelectorAll("[data-field]");
      try {
        var n = 0;
        for (var i = 0; i < inputs.length; i++) {
          var el = inputs[i];
          if (String(el.value) === String(el.dataset.original)) continue;
          await put("/api/admin/fields", {
            code: currentCode, field: el.dataset.field,
            value: el.value, lock: true
          });
          n++;
        }
        await refresh();
        msg(n ? ("已保存 " + n + " 个字段并锁定") : "没有需要保存的修改", "ok");
      } catch (e) { msg(e.message, "err"); }
    });

    $("tabEdit").querySelectorAll("[data-lock]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        try {
          await put("/api/admin/locks", {
            code: currentCode, field: btn.dataset.lock,
            locked: btn.dataset.locked !== "1"
          });
          await refresh();
          msg("锁定状态已更新", "ok");
        } catch (e) { msg(e.message, "err"); }
      });
    });

    $("addAlloc").addEventListener("click", function () {
      var div = document.createElement("div");
      div.className = "alloc-row";
      div.innerHTML = '<input class="cell" data-a="asset_class" value="">' +
        '<input class="cell" data-a="percentage" type="number" step="any" value="0">' +
        '<input class="cell" data-a="color" value="#6e8b8b"><button class="btn" data-del="new">×</button>';
      $("allocList").appendChild(div);
      bindAllocDelete();
    });
    bindAllocDelete();

    $("saveAlloc").addEventListener("click", async function () {
      var rows = [];
      $("allocList").querySelectorAll(".alloc-row").forEach(function (row) {
        var get = function (k) { var el = row.querySelector('[data-a="' + k + '"]'); return el ? el.value : ""; };
        if (!get("asset_class").trim()) return;
        rows.push({ asset_class: get("asset_class").trim(),
                    percentage: Number(get("percentage") || 0), color: get("color").trim() });
      });
      try {
        await put("/api/admin/allocation", { code: currentCode, rows: rows, lock: true });
        await refresh();
        msg("资产配置已保存并锁定", "ok");
      } catch (e) { msg(e.message, "err"); }
    });
  }

  function bindAllocDelete() {
    $("allocList").querySelectorAll("[data-del]").forEach(function (btn) {
      btn.onclick = function () { btn.closest(".alloc-row").remove(); };
    });
  }

  /* ---------------------------------------------------------- history tab */
  function shortText(s, n) {
    if (s === null || s === undefined) return "—";
    s = String(s);
    return s.length > n ? s.slice(0, n) + "…" : s;
  }

  /* Compact fund selector: a tight row of pill chips. The code is the primary
     identifier; the friendly name is secondary meta. Selection is a hidden
     checkbox so the existing readChecks()/export logic keeps working. */
  function fundChecksHTML(prefix, selected) {
    var items = state.funds.map(function (f) {
      var on = selected.indexOf(f.code) >= 0;
      return '<label class="hd-fund' + (on ? " on" : "") + '">' +
        '<input type="checkbox" value="' + esc(f.code) + '"' + (on ? " checked" : "") + '>' +
        '<span class="hd-fund-code">' + esc(f.code) + '</span>' +
        '<span class="hd-fund-name">' + esc(f.display_name || f.name) + "</span></label>";
    }).join("");
    return '<div class="hd-funds" id="' + prefix + '">' + items + "</div>";
  }

  /* Tiny inline tools (全选 / 清空) that sit on the label line, not as bulky
     buttons. data-target points at the matching .hd-funds container. */
  function fundToolsHTML(target) {
    return '<div class="hd-minitools">' +
      '<button type="button" data-fund-act="all" data-target="' + target + '">全选</button>' +
      '<span class="hd-dot">·</span>' +
      '<button type="button" data-fund-act="none" data-target="' + target + '">清空</button>' +
      "</div>";
  }
  function readChecks(prefix) {
    var out = [];
    var box = $(prefix);
    if (!box) return out;
    box.querySelectorAll("input[type=checkbox]:checked").forEach(function (el) {
      out.push(el.value);
    });
    return out;
  }
  function bindFundTools() {
    $("tabHistory").querySelectorAll("[data-fund-act]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var box = $(btn.dataset.target);
        if (!box) return;
        var on = btn.dataset.fundAct === "all";
        box.querySelectorAll(".hd-fund").forEach(function (chip) {
          var input = chip.querySelector("input[type=checkbox]");
          if (input) input.checked = on;
          chip.classList.toggle("on", on);
        });
        if (btn.dataset.target === "exFunds") {
          exportSel.codes = readChecks("exFunds");
          exportSel.touched = true;
        } else if (btn.dataset.target === "hfFunds") {
          histFilter.codes = readChecks("hfFunds");
        }
      });
    });
    /* Keep the pill's visual state in sync when a single checkbox toggles. */
    $("tabHistory").querySelectorAll(".hd-fund input[type=checkbox]").forEach(function (input) {
      input.addEventListener("change", function () {
        input.closest(".hd-fund").classList.toggle("on", input.checked);
      });
    });
  }

  function histRecordsUrl() {
    var p = ["data_type=" + encodeURIComponent(histFilter.data_type)];
    if (histFilter.codes.length) {
      p.push("codes=" + encodeURIComponent(histFilter.codes.join(",")));
    }
    if (histFilter.date_from) p.push("date_from=" + encodeURIComponent(histFilter.date_from));
    if (histFilter.date_to) p.push("date_to=" + encodeURIComponent(histFilter.date_to));
    var parts = String(histFilter.sort_order || "date_desc").split("_");
    p.push("sort=" + encodeURIComponent(parts[0] || "date"));
    p.push("order=" + encodeURIComponent(parts[1] || "desc"));
    p.push("page=" + histFilter.page);
    p.push("page_size=" + histFilter.page_size);
    return "/api/admin/history/records?" + p.join("&");
  }

  function exportUrl(fmt, dataset) {
    var p = ["format=" + encodeURIComponent(fmt)];
    if (dataset) p.push("dataset=" + encodeURIComponent(dataset));
    if (!dataset) {
      var keys = DATASET_ORDER.filter(function (k) { return exportSel.datasets[k]; });
      if (!keys.length) return null;
      p.push("datasets=" + encodeURIComponent(keys.join(",")));
    }
    if (exportSel.codes.length) p.push("codes=" + encodeURIComponent(exportSel.codes.join(",")));
    if (exportSel.date_from) p.push("date_from=" + encodeURIComponent(exportSel.date_from));
    if (exportSel.date_to) p.push("date_to=" + encodeURIComponent(exportSel.date_to));
    return "/api/admin/export?" + p.join("&");
  }

  function fmtCell(v, type, key) {
    if (v === null || v === undefined || v === "") return "—";
    if (type === "num") {
      if (key === "investors" || key === "total_value" || key === "shares") {
        return numFmt(v, 0);
      }
      if (key === "last_price" || key === "nav_value") return numFmt(v, 6);
      return numFmt(v, 4);
    }
    if (type === "pct") {
      var n = Number(v);
      if (!isFinite(n)) return esc(v);
      return (n > 0 ? "+" : "") + numFmt(n, 4) + "%";
    }
    if (type === "time") return cnTime(v);
    if (type === "date") return esc(String(v).slice(0, 10));
    return esc(shortText(v, 80));
  }

  async function renderHistory() {
    if (!$("tabHistory") || !state) return;
    if (!histFilter.touched && currentCode && !histFilter.codes.length) {
      histFilter.codes = [currentCode];
    }
    if (!exportSel.initialized && currentCode) {
      exportSel.codes = [currentCode];
      exportSel.initialized = true;
    }
    var data;
    try {
      var j = await api(histRecordsUrl());
      data = j.records;
    } catch (e) { msg(e.message, "err"); return; }

    var typeOpts = Object.keys(TYPE_LABELS).map(function (k) {
      return '<option value="' + k + '"' + (k === histFilter.data_type ? " selected" : "") +
        ">" + esc(TYPE_LABELS[k]) + "</option>";
    }).join("");
    var sortOpts = [
      ["date_desc", "数据日期：最新在前"], ["date_asc", "数据日期：最早在前"],
      ["fund_asc", "基金代码：A→Z"], ["fund_desc", "基金代码：Z→A"]
    ].map(function (o) {
      return '<option value="' + o[0] + '"' +
        (o[0] === histFilter.sort_order ? " selected" : "") + ">" + o[1] + "</option>";
    }).join("");
    var sizeOpts = [50, 100, 200, 0].map(function (v) {
      return '<option value="' + v + '"' +
        (Number(histFilter.page_size) === v ? " selected" : "") + ">" +
        (v === 0 ? "全部" : v + " 条/页") + "</option>";
    }).join("");

    /* ---- results table (built first; embedded into the query panel) ---- */
    var codesLabel = data.codes && data.codes.length
      ? data.codes.join("、") : "全部九只基金";
    var dateLabel = (data.date_from || data.date_to)
      ? ((data.date_from || "最早") + " 至 " + (data.date_to || "最新")) : "全部日期";
    var headCells = (data.columns || []).map(function (c) {
      return "<th>" + esc(c.label) + "</th>";
    }).join("");
    var colCount = (data.columns || []).length || 1;
    var bodyRows = (data.rows || []).map(function (row) {
      return "<tr>" + (data.columns || []).map(function (c) {
        var cls = (c.type === "num" || c.type === "pct" || c.type === "date" || c.type === "time")
          ? ' class="val num"' : "";
        return "<td" + cls + ">" + fmtCell(row[c.key], c.type, c.key) + "</td>";
      }).join("") + "</tr>";
    }).join("");
    var pager;
    if (data.page_size > 0) {
      pager = '<button class="hd-pagebtn" id="hpPrev"' + (data.page <= 1 ? " disabled" : "") +
        ' aria-label="上一页">‹</button><span class="hd-pagestat">第 ' +
        data.page + " / " + data.pages + " 页 · 共 " + data.total + " 条</span>" +
        '<button class="hd-pagebtn" id="hpNext"' + (data.page >= data.pages ? " disabled" : "") +
        ' aria-label="下一页">›</button>';
    } else {
      pager = '<span class="hd-pagestat">显示全部 ' + data.total + " 条（未分页）</span>";
    }
    var emptyRow = '<tr><td colspan="' + colCount +
      '"><div class="hd-empty"><span class="hd-empty-mark">∅</span>' +
      "当前筛选条件下暂无历史数据</div></td></tr>";
    var resultsHtml =
      '<div class="hd-results-meta">' +
      '<span class="hd-type-tag">' + esc(TYPE_LABELS[data.data_type] || data.data_type) + "</span>" +
      '<span class="hd-meta-txt">基金 ' + esc(codesLabel) + " · " + esc(dateLabel) +
      " · " + esc(data.total) + " 条" +
      (data.unknown_codes && data.unknown_codes.length
        ? " · 未找到 " + esc(data.unknown_codes.join("、")) : "") +
      (data.truncated ? " · 已触及单次返回上限" : "") + "</span></div>" +
      '<div class="hd-tablewrap"><table class="hd-table"><thead><tr>' +
      headCells + "</tr></thead><tbody>" +
      (bodyRows || emptyRow) + "</tbody></table></div>" +
      '<div class="hd-pager">' + pager + "</div>";

    /* ---- upper panel: query + results, one continuous workspace ---- */
    var queryHtml =
      '<section class="hd-panel">' +
      '<div class="hd-panel-head"><h2>Historical Data <span>/ 历史数据</span></h2>' +
      '<p>直接查询保存在数据库中的历史记录 — 选择基金与条件后，结果即刻显示在下方。</p></div>' +
      '<div class="hd-fields">' +
      '<div class="hd-field hd-field-wide"><label class="hd-lbl">基金 <em>Fund · 可多选</em></label>' +
      '<div class="hd-fundline">' + fundChecksHTML("hfFunds", histFilter.codes) +
      fundToolsHTML("hfFunds") + "</div></div>" +
      '<div class="hd-field"><label class="hd-lbl" for="hfType">数据类型 <em>Type</em></label>' +
      '<select class="hd-input" id="hfType">' + typeOpts + "</select></div>" +
      '<div class="hd-field"><label class="hd-lbl" for="hfFrom">开始日期 <em>From</em></label>' +
      '<input class="hd-input" type="date" id="hfFrom" value="' + esc(histFilter.date_from) + '"></div>' +
      '<div class="hd-field"><label class="hd-lbl" for="hfTo">结束日期 <em>To</em></label>' +
      '<input class="hd-input" type="date" id="hfTo" value="' + esc(histFilter.date_to) + '"></div>' +
      '<div class="hd-field"><label class="hd-lbl" for="hfSort">排序 <em>Sort</em></label>' +
      '<select class="hd-input" id="hfSort">' + sortOpts + "</select></div>" +
      '<div class="hd-field"><label class="hd-lbl" for="hfSize">每页 <em>Rows</em></label>' +
      '<select class="hd-input" id="hfSize">' + sizeOpts + "</select></div>" +
      "</div>" +
      '<div class="hd-actions"><button class="hd-btn primary" id="hfApply">查询</button>' +
      '<button class="hd-btn ghost" id="hfReset">重置</button></div>' +
      '<div class="hd-divider"></div>' + resultsHtml +
      "</section>";

    /* ---- lower panel: export ---- */
    var dsChecks = DATASET_ORDER.map(function (k) {
      return '<label class="hd-dset' + (exportSel.datasets[k] ? " on" : "") + '">' +
        '<input type="checkbox" value="' + k + '"' +
        (exportSel.datasets[k] ? " checked" : "") + '>' + esc(DATASET_LABELS[k]) + "</label>";
    }).join("");
    var exportHtml =
      '<section class="hd-panel hd-panel-export">' +
      '<div class="hd-panel-head"><h2>Export <span>/ 数据导出</span></h2>' +
      '<p>按勾选的基金、数据类型与日期范围导出 — 仅包含基金业务数据。</p></div>' +
      '<div class="hd-fields">' +
      '<div class="hd-field hd-field-wide"><label class="hd-lbl">导出基金 <em>Fund · 可多选</em></label>' +
      '<div class="hd-fundline">' + fundChecksHTML("exFunds", exportSel.codes) +
      fundToolsHTML("exFunds") + "</div></div>" +
      '<div class="hd-field hd-field-wide"><label class="hd-lbl">数据类型 <em>Data Types · 可多选</em></label>' +
      '<div class="hd-datasets" id="exTypes">' + dsChecks + "</div>" +
      '<div class="hd-minitools" style="margin-top:9px">' +
      '<button type="button" id="exTypesAll">全选</button><span class="hd-dot">·</span>' +
      '<button type="button" id="exTypesNone">清空</button>' +
      '<span class="hd-tip">CSV 仅支持单个类型；Excel / ZIP 可多选</span></div></div>' +
      '<div class="hd-field"><label class="hd-lbl" for="exFrom">开始日期 <em>From</em></label>' +
      '<input class="hd-input" type="date" id="exFrom" value="' + esc(exportSel.date_from) + '"></div>' +
      '<div class="hd-field"><label class="hd-lbl" for="exTo">结束日期 <em>To</em></label>' +
      '<input class="hd-input" type="date" id="exTo" value="' + esc(exportSel.date_to) + '"></div>' +
      "</div>" +
      '<div class="hd-actions hd-actions-export">' +
      '<button class="hd-btn primary" id="exXlsx">Excel</button>' +
      '<button class="hd-btn" id="exZip">ZIP</button>' +
      '<button class="hd-btn" id="exCsv">CSV</button>' +
      '<span class="hd-act-sep"></span>' +
      '<button class="hd-btn subtle" id="exFx">CBRT 汇率 CSV ↗</button>' +
      "</div>" +
      '<p class="hd-footnote">导出严格按勾选结果执行：仅选 RAA 不含其他基金；只选 RAA + NGC 则仅含两只。' +
      "CBRT 汇率为独立辅助下载，不与基金数据混在一起。</p>" +
      "</section>";

    $("tabHistory").innerHTML = queryHtml + exportHtml;

    /* ---- bind query ---- */
    bindFundTools();
    $("hfApply").addEventListener("click", function () {
      histFilter.codes = readChecks("hfFunds");
      histFilter.data_type = $("hfType").value;
      histFilter.date_from = $("hfFrom").value;
      histFilter.date_to = $("hfTo").value;
      histFilter.sort_order = $("hfSort").value;
      histFilter.page_size = Number($("hfSize").value);
      histFilter.page = 1;
      histFilter.touched = true;
      renderHistory();
    });
    $("hfReset").addEventListener("click", function () {
      histFilter = {
        codes: currentCode ? [currentCode] : [], data_type: "snapshots",
        date_from: "", date_to: "", sort_order: "date_desc", page: 1,
        page_size: 50, touched: false
      };
      renderHistory();
    });
    var prevBtn = $("hpPrev"), nextBtn = $("hpNext");
    if (prevBtn) prevBtn.addEventListener("click", function () {
      if (histFilter.page > 1) { histFilter.page--; renderHistory(); }
    });
    if (nextBtn) nextBtn.addEventListener("click", function () {
      histFilter.page++; renderHistory();
    });

    /* ---- bind export ---- */
    $("exFunds").querySelectorAll("input[type=checkbox]").forEach(function (el) {
      el.addEventListener("change", function () {
        exportSel.codes = readChecks("exFunds");
        exportSel.touched = true;
      });
    });
    $("exTypes").querySelectorAll("input[type=checkbox]").forEach(function (el) {
      el.addEventListener("change", function () {
        exportSel.datasets[el.value] = el.checked;
        el.closest(".hd-dset").classList.toggle("on", el.checked);
      });
    });
    $("exTypesAll").addEventListener("click", function () {
      $("exTypes").querySelectorAll(".hd-dset").forEach(function (chip) {
        var el = chip.querySelector("input");
        el.checked = true; chip.classList.add("on"); exportSel.datasets[el.value] = true;
      });
    });
    $("exTypesNone").addEventListener("click", function () {
      $("exTypes").querySelectorAll(".hd-dset").forEach(function (chip) {
        var el = chip.querySelector("input");
        el.checked = false; chip.classList.remove("on"); exportSel.datasets[el.value] = false;
      });
    });
    $("exFrom").addEventListener("change", function () { exportSel.date_from = this.value; });
    $("exTo").addEventListener("change", function () { exportSel.date_to = this.value; });

    function ensureFundsForExport() {
      exportSel.codes = readChecks("exFunds");
      if (!exportSel.codes.length) {
        msg("请至少勾选一只基金（可点击全选）", "err");
        return false;
      }
      return true;
    }
    $("exCsv").addEventListener("click", function () {
      if (!ensureFundsForExport()) return;
      var keys = DATASET_ORDER.filter(function (k) { return exportSel.datasets[k]; });
      if (keys.length !== 1) {
        msg("CSV 下载请只勾选一个数据类型；多类型请使用 Excel 或 ZIP", "err");
        return;
      }
      var url = exportUrl("csv", keys[0]);
      if (url) window.location = url;
    });
    $("exXlsx").addEventListener("click", function () {
      if (!ensureFundsForExport()) return;
      var keys = DATASET_ORDER.filter(function (k) { return exportSel.datasets[k]; });
      if (!keys.length) { msg("请至少勾选一个数据类型", "err"); return; }
      var url = exportUrl("xlsx");
      if (url) window.location = url;
    });
    $("exZip").addEventListener("click", function () {
      if (!ensureFundsForExport()) return;
      var keys = DATASET_ORDER.filter(function (k) { return exportSel.datasets[k]; });
      if (!keys.length) { msg("请至少勾选一个数据类型", "err"); return; }
      var url = exportUrl("zip");
      if (url) window.location = url;
    });
    $("exFx").addEventListener("click", function () {
      window.location = exportUrl("csv", "fx");
    });
  }

  /* ------------------------------------------------------------- runs tab */
  function runDetail(details) {
    try {
      var d = JSON.parse(details || "[]");
      var list = Array.isArray(d) ? d : (d.results || []);
      // V3.2: distinguish a real database write from a mere successful read.
      var mark = { updated: " +", unchanged: " =", not_published: " ○", failed: " ✗" };
      return list.map(function (x) {
        return x.code + (mark[x.status] || (x.ok ? " ✓" : " ✗"));
      }).join(" · ");
    } catch (e) { return ""; }
  }

  async function renderRuns() {
    if (!$("tabRuns")) return;
    try {
      var j = await api("/api/admin/runs?limit=30");
      // /api/admin/runs only returns the status KEY; the full status object
      // (with per-fund collection) is already loaded into global `state.status`.
      var st = (state && state.status) || {};
      var coll = st.collection || [];

      /* Status label -> friendly tone and glyph. */
      var statusInfo = {
        success: ["新数据已写入", "good", "＋"],
        partial: ["部分成功", "warn", "◐"],
        unchanged: ["采集成功 · 官方未变化", "calm", "＝"],
        no_data: ["官方尚未发布新数据", "calm", "○"],
        failed: ["采集失败", "bad", "✗"],
        running: ["正在更新", "warn", "◌"],
        none: ["尚未更新", "calm", "—"],
        seed: ["初始化数据", "calm", "·"]
      };
      function info(key) { return statusInfo[key] || [key || "—", "calm", "·"]; }

      /* ---- top: overview ---- */
      var overall = info(st.status);
      var okCount = coll.filter(function (c) {
        return c.last_attempt_status === "updated" || c.last_attempt_status === "success" ||
               c.last_attempt_status === "unchanged" || c.last_attempt_status === "no_data";
      }).length;
      var failCount = coll.filter(function (c) { return c.last_attempt_status === "failed"; }).length;
      var newestDate = coll.reduce(function (m, c) {
        return c.last_data_date && (!m || c.last_data_date > m) ? c.last_data_date : m;
      }, "");
      var headline =
        '<section class="hd-panel"><div class="hd-panel-head">' +
        '<h2>Update Status <span>/ 更新状态概览</span></h2>' +
        '<p>所有时间均为北京时间 UTC+8；数据由云端定时任务自动采集，本页只读展示。</p></div>' +
        '<div class="ru-overview">' +
        '<div class="ru-ov-item"><span class="ru-ov-label">最近写入时间</span>' +
        '<span class="ru-ov-value">' + esc(st.last_update || "—") + "</span></div>" +
        '<div class="ru-ov-item"><span class="ru-ov-label">运行状态</span>' +
        '<span class="ru-ov-value ru-' + overall[1] + '">' + esc(overall[0]) + "</span></div>" +
        '<div class="ru-ov-item"><span class="ru-ov-label">数据覆盖</span>' +
        '<span class="ru-ov-value">' + okCount + " / " + (coll.length || 9) + " 只正常</span></div>" +
        '<div class="ru-ov-item"><span class="ru-ov-label">最新数据日期</span>' +
        '<span class="ru-ov-value">' + esc(newestDate || "—") + "</span></div>" +
        "</div>" +
        (failCount ? '<p class="ru-alert">⚠ 有 ' + failCount +
          " 只基金最近一次采集失败，详见下方明细。</p>" : "") +
        '<p class="hd-footnote">采集成功但官网未变化（＝）、官方尚未发布（○）均不改写旧数据，也不推进更新时间；' +
        "只有真实写入（＋）才推进「最近写入时间」。</p></section>";

      /* ---- middle: per-fund status, a tight list (not cards) ---- */
      var fundRows = coll.map(function (c) {
        var si = info(c.last_attempt_status);
        var err = c.last_error ? '<span class="ru-err" title="' + esc(c.last_error) + '">!</span>' : "";
        return '<div class="ru-fund"><span class="ru-code">' + esc(c.code) + "</span>" +
          '<span class="ru-name">' + esc(c.display_name || c.name || "") + "</span>" +
          '<span class="ru-glyph ru-' + si[1] + '">' + si[2] + "</span>" +
          '<span class="ru-fdate">' + esc(c.last_data_date || "—") + "</span>" +
          '<span class="ru-ftime">' + esc(cnTime(c.last_attempt_at)) + "</span>" + err + "</div>";
      }).join("");
      var middle =
        '<section class="hd-panel"><div class="hd-panel-head">' +
        '<h2>Fund Coverage <span>/ 基金更新情况</span></h2>' +
        '<p>九只基金最近一次采集结果、数据日期与采集时间 — 一目了然。</p></div>' +
        '<div class="ru-fund-head"><span>代码</span><span>名称</span><span>结果</span>' +
        '<span>数据日期</span><span>采集时间</span><span></span></div>' +
        '<div class="ru-funds">' + (fundRows || '<div class="hd-empty">暂无采集记录</div>') +
        "</div></section>";

      /* ---- bottom: run history ---- */
      var rows = j.runs.map(function (r) {
        var si = info(r.status);
        return '<tr><td class="val num">' + esc(cnTime(r.started_at)) + "</td>" +
          '<td>' + esc(r.trigger || "") + "</td>" +
          '<td><span class="ru-tag ru-' + si[1] + '">' + esc(si[0]) + "</span></td>" +
          '<td class="val num">' + r.funds_ok + " / " + r.funds_failed + "</td>" +
          '<td>' + esc(runDetail(r.details)) + "</td>" +
          '<td>' + esc(shortText(r.message || "", 120)) + "</td></tr>";
      }).join("");
      var bottom =
        '<section class="hd-panel hd-panel-last"><div class="hd-panel-head">' +
        '<h2>Update History <span>/ 历史更新记录</span></h2>' +
        '<p>按时间倒序的真实采集记录，含逐基金结果与说明 — 历史日志完整保留。</p></div>' +
        '<div class="hd-tablewrap"><table class="hd-table"><thead><tr>' +
        '<th>开始时间</th><th>触发</th><th>状态</th><th>成功 / 失败</th>' +
        '<th>逐基金结果</th><th>说明</th></tr></thead><tbody>' +
        (rows || '<tr><td colspan="6"><div class="hd-empty">暂无更新记录</div></td></tr>') +
        "</tbody></table></div></section>";

      $("tabRuns").innerHTML = headline + middle + bottom;
    } catch (e) { msg(e.message, "err"); }
  }

  /* --------------------------------------------------------------- shell */
  function switchTab(name) {
    activeTab = name;
    document.querySelectorAll(".at-tab").forEach(function (b) {
      b.classList.toggle("active", b.dataset.tab === name);
    });
    ["edit", "history", "runs"].forEach(function (t) {
      $("tab" + t.charAt(0).toUpperCase() + t.slice(1)).classList.toggle("hidden", t !== name);
    });
    if (name === "history") renderHistory();
    if (name === "runs") renderRuns();
  }

  async function refresh() {
    var j = await api("/api/admin/state");
    state = j.state;
    if (!state.funds.some(function (f) { return f.code === currentCode; })) {
      currentCode = state.funds.length ? state.funds[0].code : null;
    }
    if (!histFilter.codes.length && currentCode && !histFilter.touched) {
      histFilter.codes = [currentCode];
    }
    if (!exportSel.codes.length && currentCode && !exportSel.touched) {
      exportSel.codes = [currentCode];
    }
    paintHeader();
    fundList();
    renderEdit();
    if (activeTab === "history") renderHistory();
    if (activeTab === "runs") renderRuns();
  }

  async function boot() {
    tickClock();
    if (window.__clockTimer) clearInterval(window.__clockTimer);
    window.__clockTimer = setInterval(tickClock, 1000);   // single global clock
    document.querySelectorAll(".at-tab").forEach(function (b) {
      b.addEventListener("click", function () { switchTab(b.dataset.tab); });
    });
    // /admin?tab=history or ?tab=runs deep-links straight to a management tab.
    var wanted = new URLSearchParams(location.search).get("tab");
    if (["edit", "history", "runs"].indexOf(wanted) >= 0 && wanted !== "edit") {
      switchTab(wanted);
    }
    try { await refresh(); }
    catch (e) { msg("无法连接后端：" + e.message, "err"); }
  }
  boot();
})();

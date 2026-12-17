/* Turkey Fund Monitor V3.1 — Data Management page.
   All edits go through the API into SQLite. Identity columns (code / official
   name / management company / display alias / official links) are kept
   separate from the collected numeric fields. */
(function () {
  "use strict";

  var state = null, currentCode = null, activeTab = "edit";
  var $ = function (id) { return document.getElementById(id); };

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
  function cnToday() {
    try {
      var p = new Intl.DateTimeFormat("en-US", {
        timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit"
      }).formatToParts(new Date());
      var g = {}; p.forEach(function (x) { g[x.type] = x.value; });
      return g.year + "." + g.month + "." + g.day;
    } catch (e) { return "—"; }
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
        histFilter.code = el.dataset.code;
        histFilter.page = 1;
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
    return '<div class="admin-section"><div class="asec-head">' +
      '<div class="asec-title">字段来源 / Field Provenance &nbsp;·&nbsp; ' + esc(f.code) + '</div>' +
      '<div class="asec-note">逐字段记录来源、官网原始标签、数据日期、采集时间与状态</div></div>' +
      '<div class="scroll-x"><table class="grid"><thead><tr><th>字段</th><th>来源</th>' +
      '<th>官网原始标签</th><th>数据日期</th><th>采集时间</th><th>状态</th><th>说明</th>' +
      '</tr></thead><tbody>' + (rows || '<tr><td colspan="7">暂无记录</td></tr>') +
      '</tbody></table></div></div>';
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
      return '<tr><td>' + esc(labels[k] || k) + "</td>" +
        '<td class="val num">' + esc(shown) + "</td>" +
        '<td><input class="cell" data-field="' + k + '" data-original="' + esc(raw) +
          '" type="' + type + '"' + (type === "number" ? ' step="any"' : "") +
          ' value="' + esc(raw) + '"></td>' +
        '<td><button class="lock-badge' + (locked ? " on" : "") + '" data-lock="' + k +
          '" data-locked="' + (locked ? "1" : "0") + '">' + (locked ? "已锁定" : "未锁定") +
          "</button></td></tr>";
    }).join("");

    var identity = IDENTITY_FIELDS.map(function (pair) {
      var k = pair[0];
      return '<div class="fld"><label>' + esc(pair[1]) + '</label>' +
        '<input class="txt" data-identity="' + k + '" data-original="' +
        esc(val(f[k])) + '" value="' + esc(val(f[k])) + '"></div>';
    }).join("");

    var allocRows = f.allocation.map(function (a, i) {
      return '<div class="alloc-row" data-alloc="' + i + '">' +
        '<input class="cell" data-a="asset_class" value="' + esc(a.asset_class) + '">' +
        '<input class="cell" data-a="percentage" type="number" step="any" value="' + esc(a.percentage) + '">' +
        '<input class="cell" data-a="color" value="' + esc(a.color) + '">' +
        '<button class="btn" data-del="' + i + '">×</button></div>';
    }).join("");

    $("tabEdit").innerHTML =
      '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">基金身份与官方入口 / Fund Identity & Official Links</div>' +
        '<div class="asec-note">展示简称不会覆盖正式登记名称</div></div>' +
      '<div class="inline-form">' + identity + '</div>' +
      '<div class="btn-row" style="margin-top:12px"><button class="btn primary" id="saveIdentity">保存基金身份与链接</button></div></div>' +

      '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">数据字段 / Data Fields &nbsp;·&nbsp; ' + esc(f.code) + '</div>' +
        '<div class="asec-note">保存后自动锁定；解锁将恢复自动采集值</div></div>' +
      '<div class="scroll-x"><table class="grid"><thead><tr><th>字段 Field</th><th>当前值</th>' +
      '<th style="width:30%">新值 New Value</th><th>手动锁定</th></tr></thead><tbody>' + rows +
      '</tbody></table></div><div class="btn-row" style="margin-top:12px">' +
      '<button class="btn primary" id="saveFields">保存修改并锁定</button></div></div>' +

      '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">资产配置 / Asset Allocation</div>' +
        '<div class="asec-note">分类名称按来源官网原文填写，不为凑满 100% 调整数据</div></div>' +
      '<div class="alloc-row" style="font-size:10px;color:var(--faint)"><span>资产类别</span>' +
        '<span>占比 %</span><span>颜色</span><span></span></div>' +
      '<div id="allocList">' + allocRows + '</div>' +
      '<div class="btn-row" style="margin-top:10px"><button class="btn" id="addAlloc">＋ 新增一行</button>' +
      '<button class="btn primary" id="saveAlloc">保存资产配置</button></div></div>' +

      provenanceHTML(f) +

      '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">导入 / 导出 Import · Export</div></div>' +
      '<div class="btn-row" style="align-items:center">' +
        '<input class="file-input" type="file" id="importFile" accept=".csv,.xlsx,.xlsm">' +
        '<select class="cell" id="importDataset" style="width:210px">' +
          '<option value="current">当前数据 Current</option>' +
          '<option value="nav">历史净值 NAV</option>' +
          '<option value="fields">字段来源 Field Provenance</option></select>' +
        '<button class="btn" id="doImport">导入</button>' +
        '<button class="btn" id="dlTemplate">下载 CSV 模板</button>' +
      '</div>' +
      '<div class="btn-row" style="align-items:center;margin-top:10px">' +
        '<select class="cell" id="exportDataset" style="width:250px">' +
          '<option value="current">当前数据 Current</option>' +
          '<option value="snapshots">完整历史快照 Snapshots</option>' +
          '<option value="nav">历史净值 NAV History</option>' +
          '<option value="size">历史规模 Size History</option>' +
          '<option value="returns">收益率历史 Returns History</option>' +
          '<option value="investors">投资者人数 Investors History</option>' +
          '<option value="archive">字段历史档案 Field Archive</option>' +
          '<option value="fields">字段来源记录 Field Provenance</option>' +
          '<option value="events">采集事件 Collection Events</option>' +
          '<option value="runs">更新运行 Update Runs</option>' +
          '<option value="update_records">数据更新记录 Update Records</option>' +
        '</select>' +
        '<button class="btn" id="dlCsv">导出该数据集 CSV</button>' +
        '<button class="btn primary" id="dlXlsx">导出完整 Excel（8 个工作表）</button>' +
        '<button class="btn" id="dlZip">导出完整 ZIP（全部 CSV）</button>' +
      '</div><div class="hint" style="margin-top:8px">' +
      'Excel 含 8 个工作表：1 基金当前数据 · 2 历史净值 · 3 历史规模 · 4 收益率历史 · 5 投资者人数 · ' +
      '6 完整历史快照 · 7 字段来源记录 · 8 数据更新记录。默认导出全部历史，不设时间限制、不截断；' +
      '可在「历史数据」页按基金、指标、日期、来源筛选后导出。' +
      '导入「当前数据」必须填写 data_date（基金估值日期），不得用导入日期代替。</div></div>';

    bindEdit();
  }

  function bindEdit() {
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

    $("doImport").addEventListener("click", async function () {
      var file = $("importFile").files[0];
      if (!file) { msg("请先选择文件", "err"); return; }
      var fd = new FormData();
      fd.append("file", file);
      fd.append("dataset", $("importDataset").value);
      try {
        var r = await fetch("/api/admin/import", { method: "POST", body: fd });
        var j = await r.json();
        if (!j.ok) throw new Error(j.error);
        var res = j.result;
        msg("导入完成：成功 " + res.imported + " 行，跳过 " + res.skipped + " 行" +
            (res.errors.length ? " · " + res.errors[0] : ""), res.errors.length ? "err" : "ok");
        await refresh();
      } catch (e) { msg(e.message, "err"); }
    });

    $("dlTemplate").addEventListener("click", function () {
      window.location = "/api/admin/template";
    });
    $("dlCsv").addEventListener("click", function () {
      window.location = "/api/admin/export?format=csv&dataset=" +
        encodeURIComponent($("exportDataset").value);
    });
    $("dlXlsx").addEventListener("click", function () {
      window.location = "/api/admin/export?format=xlsx";
    });
    $("dlZip").addEventListener("click", function () {
      window.location = "/api/admin/export?format=zip";
    });
  }

  function bindAllocDelete() {
    $("allocList").querySelectorAll("[data-del]").forEach(function (btn) {
      btn.onclick = function () { btn.closest(".alloc-row").remove(); };
    });
  }

  /* ---------------------------------------------------------- history tab */
  var FIELD_KEYS = ["last_price", "shares", "total_value", "investors",
    "market_share", "category_degree", "daily_return", "monthly_return",
    "ytd_return", "yearly_return", "allocation", "data_date", "nav"];
  var RECORD_TYPE_CN = { original: "原始", correction: "修正", recheck: "复检（未变化）" };
  var RECORD_STATUS_CN = { effective: "有效", superseded: "已替代", confirmed: "已确认" };
  var EVENT_STATUS_CN = {
    updated: "已写入新数据", unchanged: "采集成功·未变化",
    not_published: "官方尚未发布", failed: "采集失败", ok: "成功",
    partial: "部分成功", no_content: "无新内容"
  };

  function fieldLabel(k) {
    if (k === "nav") return "单位净值 NAV / 历史净值";
    return (state && state.field_labels && state.field_labels[k]) || k;
  }
  function shortText(s, n) {
    if (s === null || s === undefined) return "—";
    s = String(s);
    return s.length > n ? s.slice(0, n) + "…" : s;
  }
  function histQuery(extra) {
    var p = [];
    ["code", "field", "date_from", "date_to", "source", "record_type", "status"]
      .forEach(function (k) {
        if (histFilter[k]) p.push(k + "=" + encodeURIComponent(histFilter[k]));
      });
    p.push("order=" + histFilter.order);
    p.push("page_size=" + histFilter.page_size);
    p.push("page=" + histFilter.page);
    if (extra) p.push(extra);
    return p.join("&");
  }
  function histExport(fmt, dataset) {
    var p = ["format=" + encodeURIComponent(fmt)];
    if (dataset) p.push("dataset=" + encodeURIComponent(dataset));
    ["code", "field", "date_from", "date_to", "source", "record_type", "status"]
      .forEach(function (k) {
        if (histFilter[k]) p.push(k + "=" + encodeURIComponent(histFilter[k]));
      });
    window.location = "/api/admin/export?" + p.join("&");
  }
  function numOrText(r) {
    if (r.normalized_value !== null && r.normalized_value !== undefined) {
      return numFmt(r.normalized_value);
    }
    if (r.text_value === null || r.text_value === undefined) return "—";
    return shortText(r.text_value, 90);
  }

  async function renderHistory() {
    if (!$("tabHistory")) return;
    if (!histFilter.touched && currentCode) histFilter.code = currentCode;
    try {
      var j = await api("/api/admin/history?" + histQuery());
      var h = j.history;
      var change = null;
      if (histFilter.code && histFilter.field) {
        try {
          var cj = await api("/api/admin/history?code=" +
            encodeURIComponent(histFilter.code) + "&field=" +
            encodeURIComponent(histFilter.field) +
            "&exclude_recheck=1&order=asc&all=1");
          change = cj.history;
        } catch (e) { change = null; }
      }
      var t = h.totals || {};

      var fundOpts = '<option value="">全部基金</option>' + state.funds.map(function (f) {
        return '<option value="' + esc(f.code) + '"' +
          (f.code === histFilter.code ? " selected" : "") + '>' +
          esc(f.code + " · " + (f.display_name || f.name)) + "</option>";
      }).join("");
      var fieldOpts = '<option value="">全部指标</option>' + FIELD_KEYS.map(function (k) {
        return '<option value="' + esc(k) + '"' +
          (k === histFilter.field ? " selected" : "") + '>' + esc(fieldLabel(k)) + "</option>";
      }).join("");
      var sources = (h.source_options || []).slice();
      if (histFilter.source && sources.indexOf(histFilter.source) < 0) {
        sources.push(histFilter.source);
      }
      var srcOpts = '<option value="">全部来源</option>' + sources.map(function (s) {
        return '<option value="' + esc(s) + '"' +
          (s === histFilter.source ? " selected" : "") + ">" + esc(s) + "</option>";
      }).join("");
      function sel(id, val, opts) {
        return '<select class="cell" id="' + id + '">' + opts + "</select>";
      }
      var typeOpts = '<option value="">全部类型</option>' +
        ["original", "correction", "recheck"].map(function (v) {
          return '<option value="' + v + '"' + (v === histFilter.record_type ? " selected" : "") +
            ">" + RECORD_TYPE_CN[v] + "</option>";
        }).join("");
      var statusOpts = '<option value="">全部状态</option>' +
        ["effective", "superseded", "confirmed"].map(function (v) {
          return '<option value="' + v + '"' + (v === histFilter.status ? " selected" : "") +
            ">" + RECORD_STATUS_CN[v] + "</option>";
        }).join("");
      var orderOpts = '<option value="desc"' + (histFilter.order === "desc" ? " selected" : "") +
        '>最新在前</option><option value="asc"' + (histFilter.order === "asc" ? " selected" : "") +
        ">按日期升序</option>";
      var sizeOpts = [50, 200, 1000, 0].map(function (v) {
        return '<option value="' + v + '"' + (Number(histFilter.page_size) === v ? " selected" : "") +
          ">" + (v === 0 ? "全部" : v) + "</option>";
      }).join("");

      var filterHtml =
        '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">历史档案筛选 / Archive Filters</div>' +
        '<div class="asec-note">默认查询全部历史；可按基金、指标、日期、来源、类型筛选，分页不截断</div></div>' +
        '<div class="inline-form">' +
        '<div class="fld"><label>基金 Fund</label>' + sel("hfCode", histFilter.code, fundOpts) + "</div>" +
        '<div class="fld"><label>指标 Field</label>' + sel("hfField", histFilter.field, fieldOpts) + "</div>" +
        '<div class="fld"><label>数据日期从 Date From</label><input class="cell" type="date" id="hfFrom" value="' +
        esc(histFilter.date_from || "") + '"></div>' +
        '<div class="fld"><label>数据日期到 Date To</label><input class="cell" type="date" id="hfTo" value="' +
        esc(histFilter.date_to || "") + '"></div>' +
        '<div class="fld"><label>来源 Source</label>' + sel("hfSource", histFilter.source, srcOpts) + "</div>" +
        '<div class="fld"><label>记录类型 Type</label>' + sel("hfType", histFilter.record_type, typeOpts) + "</div>" +
        '<div class="fld"><label>状态 Status</label>' + sel("hfStatus", histFilter.status, statusOpts) + "</div>" +
        '<div class="fld"><label>排序 Order</label>' + sel("hfOrder", histFilter.order, orderOpts) + "</div>" +
        '<div class="fld"><label>每页 Page Size</label>' + sel("hfSize", histFilter.page_size, sizeOpts) + "</div>" +
        "</div>" +
        '<div class="btn-row" style="margin-top:12px">' +
        '<button class="btn primary" id="hfApply">查询</button>' +
        '<button class="btn" id="hfReset">重置</button>' +
        '<button class="btn" id="hfExportXlsx">导出 Excel（8 个工作表）</button>' +
        '<button class="btn" id="hfExportZip">导出 ZIP（全部 CSV）</button>' +
        '<select class="cell" id="hfDataset" style="width:220px">' +
          '<option value="archive">字段历史档案 Field Archive</option>' +
          '<option value="current">当前数据 Current</option>' +
          '<option value="snapshots">完整历史快照 Snapshots</option>' +
          '<option value="nav">历史净值 NAV History</option>' +
          '<option value="size">历史规模 Size History</option>' +
          '<option value="returns">收益率历史 Returns History</option>' +
          '<option value="investors">投资者人数 Investors History</option>' +
          '<option value="fields">字段来源记录 Field Provenance</option>' +
          '<option value="events">采集事件 Collection Events</option>' +
          '<option value="runs">更新运行 Update Runs</option>' +
          '<option value="update_records">数据更新记录 Update Records</option>' +
        "</select>" +
        '<button class="btn" id="hfExportCsv">导出当前筛选 CSV</button>' +
        "</div>" +
        '<div class="hint" style="margin-top:8px">导出应用当前筛选条件；未设筛选时导出完整历史，不分页、不截断。' +
        "「复检（未变化）」表示采集成功但数值未变，保留为审计痕迹；同一天修正会新增「修正」版本并保留旧版本。</div></div>";

      var summary = '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">档案总览 / Archive Overview</div>' +
        '<div class="asec-note">字段档案 ' + (t.archive || 0) + " 条 · 快照 " +
        (t.snapshots || 0) + " 条 · 净值 " + (t.nav || 0) + " 条 · 来源记录 " +
        (t.provenance || 0) + " 条 · 采集事件 " + (t.events || 0) + " 条" +
        (h.truncated ? " · 单次返回已触及 50000 条上限，请缩小筛选或导出完整档案" : "") +
        "</div></div>";

      var ps = h.page_size;
      var maxTotal = Math.max(t.archive || 0, t.snapshots || 0, t.nav || 0,
        t.provenance || 0, t.events || 0);
      var pager;
      if (ps > 0) {
        var pages = Math.max(1, Math.ceil(maxTotal / ps));
        pager = '<button class="btn" id="hpPrev"' + (h.page <= 1 ? " disabled" : "") +
          '>上一页</button><span class="hint" style="margin:0 8px">第 ' + h.page + " / " +
          pages + " 页 · 最大数据集共 " + maxTotal + " 条</span>" +
          '<button class="btn" id="hpNext"' + (h.page >= pages ? " disabled" : "") +
          ">下一页</button>";
      } else {
        pager = '<span class="hint">当前显示全部记录（未分页）</span>';
      }
      summary += '<div class="btn-row" style="margin-top:10px">' + pager + "</div></div>";

      var archRows = h.archive.map(function (r) {
        var raw = r.raw_value === null || r.raw_value === undefined ? "—" : shortText(r.raw_value, 90);
        var cur = r.is_current === 1 ? "当前有效" : "历史";
        return "<tr" + (r.is_current === 1 ? "" : ' style="color:var(--faint)"') + "><td>" +
          esc(r.fund_code) + "</td><td>" + esc(r.data_date || "—") + "</td><td>" +
          esc(fieldLabel(r.field_key)) + '</td><td class="val num" title="' +
          esc(r.raw_value || "") + '">' + esc(raw) + '</td><td class="val num" title="' +
          esc(r.text_value || "") + '">' + esc(numOrText(r)) + "</td><td>" +
          esc(r.unit || "—") + "</td><td>" + esc(r.source || "—") + "</td><td>" +
          esc(r.source_label || "—") + "</td><td>" + esc(cnTime(r.retrieved_at)) +
          '</td><td class="val num">v' + esc(r.version) + "</td><td>" +
          esc(RECORD_TYPE_CN[r.record_type] || r.record_type) + "</td><td>" +
          esc(RECORD_STATUS_CN[r.status] || r.status) + "</td><td>" + esc(cur) +
          "</td><td>" + esc(r.note || "") + "</td></tr>";
      }).join("");
      var archiveHtml = '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">字段历史档案 / Field History Archive</div>' +
        '<div class="asec-note">每条记录含基金、字段、原始值、标准化值、数据日期、来源、官网标签、采集时间、版本与状态</div></div>' +
        '<div class="scroll-x"><table class="grid"><thead><tr>' +
        "<th>基金</th><th>数据日期</th><th>字段</th><th>原始数值</th><th>标准化数值</th>" +
        "<th>单位</th><th>来源</th><th>官网原始标签</th><th>采集时间（北京时间）</th>" +
        "<th>版本</th><th>类型</th><th>状态</th><th>当前</th><th>备注</th></tr></thead><tbody>" +
        (archRows || '<tr><td colspan="14">暂无记录</td></tr>') + "</tbody></table></div></div>";

      var changeHtml = "";
      if (change && change.archive && change.archive.length) {
        var crows = change.archive.map(function (r) {
          return "<tr><td>" + esc(r.data_date || "—") + '</td><td class="val num">v' +
            esc(r.version) + "</td><td>" + esc(RECORD_TYPE_CN[r.record_type] || r.record_type) +
            '</td><td class="val num">' + esc(r.raw_value === null || r.raw_value === undefined ? "—" : shortText(r.raw_value, 90)) +
            '</td><td class="val num">' + esc(numOrText(r)) + "</td><td>" +
            esc(r.source || "—") + "</td><td>" + esc(r.source_label || "—") + "</td><td>" +
            esc(cnTime(r.retrieved_at)) + "</td><td>" +
            (r.is_current === 1 ? "当前有效" : "历史") + "</td><td>" +
            esc(RECORD_STATUS_CN[r.status] || r.status) + "</td><td>" +
            esc(r.note || "") + "</td></tr>";
        }).join("");
        changeHtml = '<div class="admin-section"><div class="asec-head">' +
          '<div class="asec-title">指标历史变化 / Field Timeline · ' +
          esc(histFilter.code) + " · " + esc(fieldLabel(histFilter.field)) + "</div>" +
          '<div class="asec-note">按数据日期升序显示该指标的全部版本（不含未变化复检记录）</div></div>' +
          '<div class="scroll-x"><table class="grid"><thead><tr>' +
          "<th>数据日期</th><th>版本</th><th>类型</th><th>原始数值</th><th>标准化数值</th>" +
          "<th>来源</th><th>官网原始标签</th><th>采集时间</th><th>当前</th><th>状态</th><th>备注</th>" +
          "</tr></thead><tbody>" + crows + "</tbody></table></div></div>";
      } else if (histFilter.code && histFilter.field) {
        changeHtml = '<div class="admin-section"><div class="asec-title">指标历史变化 / Field Timeline</div>' +
          '<div class="hint" style="margin-top:8px">当前筛选条件下暂无该指标的变化记录。</div></div>';
      }

      var snapRows = h.snapshots.map(function (r) {
        return "<tr><td>" + esc(r.fund_code) + "</td><td>" + esc(r.data_date) +
          '</td><td class="val num">v' + esc(r.version) + "</td><td>" +
          esc(RECORD_TYPE_CN[r.record_type] || r.record_type) + "</td><td>" +
          esc(RECORD_STATUS_CN[r.status] || r.status) + '</td><td class="val num">' +
          esc(numFmt(r.last_price)) + '</td><td class="val num">' + esc(numFmt(r.total_value)) +
          '</td><td class="val num">' + esc(numFmt(r.shares)) + '</td><td class="val num">' +
          esc(numFmt(r.investors, 0)) + "</td><td>" + esc(r.source) + "</td><td>" +
          esc(r.origin) + "</td><td>" + esc(cnTime(r.retrieved_at)) + "</td></tr>";
      }).join("");
      var snapHtml = '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">历史快照 / Snapshots</div>' +
        '<div class="asec-note">共 ' + (t.snapshots || 0) + " 条；同一天多次快照保留为不同版本，旧版本标记已替代</div></div>" +
        '<div class="scroll-x"><table class="grid"><thead><tr>' +
        "<th>基金</th><th>基金数据日期</th><th>版本</th><th>类型</th><th>状态</th>" +
        "<th>单位净值</th><th>基金规模</th><th>基金份额</th><th>投资者人数</th>" +
        "<th>来源</th><th>类型</th><th>取得时间（北京时间）</th></tr></thead><tbody>" +
        (snapRows || '<tr><td colspan="12">暂无记录</td></tr>') + "</tbody></table></div></div>";

      var navRows = h.nav.map(function (r) {
        return "<tr><td>" + esc(r.fund_code) + "</td><td>" + esc(r.nav_date) +
          '</td><td class="val num">' + esc(numFmt(r.nav_value)) + "</td><td>" +
          esc(r.source) + "</td><td>" + esc(r.origin) + "</td><td>" +
          esc(r.caliber || "unit_nav") + "</td><td>" + esc(cnTime(r.retrieved_at)) +
          "</td></tr>";
      }).join("");
      var navHtml = '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">历史净值 / NAV History</div>' +
        '<div class="asec-note">共 ' + (t.nav || 0) + " 条；日期为该净值所属估值日，同一天修正保留旧值于字段历史档案</div></div>" +
        '<div class="scroll-x"><table class="grid"><thead><tr>' +
        "<th>基金</th><th>净值日期</th><th>单位净值</th><th>来源</th><th>类型</th>" +
        "<th>口径</th><th>采集时间（北京时间）</th></tr></thead><tbody>" +
        (navRows || '<tr><td colspan="7">暂无记录</td></tr>') + "</tbody></table></div></div>";

      var provRows = h.provenance.map(function (r) {
        return "<tr><td>" + esc(r.fund_code) + "</td><td>" +
          esc(fieldLabel(r.field_key)) + "</td><td>" + esc(r.source || "—") +
          "</td><td>" + esc(r.source_label || "—") + "</td><td>" +
          esc(r.data_date || "—") + "</td><td>" + esc(cnTime(r.retrieved_at)) +
          "</td><td>" + esc(r.status || "—") + "</td><td>" +
          esc(shortText(r.raw_value, 60)) + "</td><td>" +
          esc(r.prev_source || "—") + "</td><td>" +
          esc(shortText(r.prev_raw_value, 60)) + "</td><td>" +
          (r.changed === 1 ? "是" : "否") + "</td><td>" +
          esc(cnTime(r.recorded_at)) + "</td></tr>";
      }).join("");
      var provHistHtml = '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">字段来源记录 / Field Provenance History</div>' +
        '<div class="asec-note">共 ' + (t.provenance || 0) + " 条；记录来源、官网标签、原始值及每次变更前后对照</div></div>" +
        '<div class="scroll-x"><table class="grid"><thead><tr>' +
        "<th>基金</th><th>字段</th><th>来源</th><th>官网原始标签</th><th>数据日期</th>" +
        "<th>采集时间</th><th>状态</th><th>原始值</th><th>变更前来源</th>" +
        "<th>变更前原始值</th><th>是否变更</th><th>记录时间</th></tr></thead><tbody>" +
        (provRows || '<tr><td colspan="12">暂无记录</td></tr>') + "</tbody></table></div></div>";

      var evRows = h.events.map(function (r) {
        return "<tr><td>" + esc(cnTime(r.attempt_at)) + "</td><td>" +
          esc(r.module) + "</td><td>" + esc(r.fund_code || "—") + "</td><td>" +
          esc(EVENT_STATUS_CN[r.status] || r.status) + "</td><td>" +
          esc(r.data_date || "—") + "</td><td>" + esc(r.source || "—") +
          '</td><td class="val num">' + (r.fields_collected || 0) +
          '</td><td class="val num">' + (r.fields_changed || 0) +
          '</td><td class="val num">' + (r.nav_points_added || 0) +
          "</td><td>" + esc(r.error || "") + "</td><td>" +
          esc(r.message || "") + "</td></tr>";
      }).join("");
      var evHtml = '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">数据更新记录 / Collection Events</div>' +
        '<div class="asec-note">共 ' + (t.events || 0) + " 条；每次采集（含数值未变与失败）均留痕，失败不生成虚假数据</div></div>" +
        '<div class="scroll-x"><table class="grid"><thead><tr>' +
        "<th>采集时间（北京时间）</th><th>模块</th><th>基金</th><th>状态</th>" +
        "<th>数据日期</th><th>来源</th><th>采集字段数</th><th>变化字段数</th>" +
        "<th>新增净值</th><th>错误</th><th>说明</th></tr></thead><tbody>" +
        (evRows || '<tr><td colspan="11">暂无记录</td></tr>') + "</tbody></table></div></div>";

      var fcur = state.funds.filter(function (f) { return f.code === currentCode; })[0];
      $("tabHistory").innerHTML = filterHtml + summary + changeHtml + archiveHtml +
        snapHtml + navHtml + (fcur ? provenanceHTML(fcur) : "") + provHistHtml + evHtml;

      $("hfApply").addEventListener("click", function () {
        histFilter.code = $("hfCode").value;
        histFilter.field = $("hfField").value;
        histFilter.date_from = $("hfFrom").value;
        histFilter.date_to = $("hfTo").value;
        histFilter.source = $("hfSource").value;
        histFilter.record_type = $("hfType").value;
        histFilter.status = $("hfStatus").value;
        histFilter.order = $("hfOrder").value;
        histFilter.page_size = Number($("hfSize").value);
        histFilter.page = 1;
        histFilter.touched = true;
        renderHistory();
      });
      $("hfReset").addEventListener("click", function () {
        histFilter = {
          code: "", field: "", date_from: "", date_to: "", source: "",
          record_type: "", status: "", order: "desc", page: 1, page_size: 200,
          touched: true
        };
        renderHistory();
      });
      $("hfExportXlsx").addEventListener("click", function () { histExport("xlsx"); });
      $("hfExportZip").addEventListener("click", function () { histExport("zip"); });
      $("hfExportCsv").addEventListener("click", function () {
        histExport("csv", $("hfDataset").value);
      });
      var prevBtn = $("hpPrev"), nextBtn = $("hpNext");
      if (prevBtn) prevBtn.addEventListener("click", function () {
        if (histFilter.page > 1) { histFilter.page--; renderHistory(); }
      });
      if (nextBtn) nextBtn.addEventListener("click", function () {
        histFilter.page++; renderHistory();
      });
    } catch (e) { msg(e.message, "err"); }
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
      var j = await api("/api/admin/runs?limit=20");
      var rows = j.runs.map(function (r) {
        var st = { success: "新数据已写入", partial: "部分成功", failed: "采集失败",
                   unchanged: "采集成功 · 官方数据未变化", no_data: "官方尚未发布新数据",
                   running: "运行中", seed: "初始化" }[r.status] || r.status;
        return "<tr><td>" + esc(cnTime(r.started_at)) + "</td><td>" + esc(r.trigger) +
          "</td><td>" + esc(st) + "</td><td class='val num'>" + r.funds_ok +
          " / " + r.funds_failed + "</td><td>" + esc(runDetail(r.details)) + "</td><td>" +
          esc(r.message || "") + "</td></tr>";
      }).join("");
      $("tabRuns").innerHTML =
        '<div class="admin-section"><div class="asec-head">' +
        '<div class="asec-title">手动更新 / Manual Update</div>' +
        '<div class="run-status"><span class="status-chip s-' + esc(j.status) + '">' +
        (j.running ? "正在运行" : "空闲") + '</span>' +
        '<button class="btn primary" id="doUpdate">立即更新一次</button></div></div>' +
        '<div class="hint">所有系统时间均为北京时间 UTC+8。「系统最近更新」只在实际采集、校验并写入数据库后推进；' +
        '采集成功但官网数据未变化（＝）、官方尚未发布新数据（○）、采集失败（✗）均不改写旧数据，也不推进更新时间（＋ 表示真实写入）。</div></div>' +
        '<div class="admin-section"><div class="asec-title">运行日志 / Update Runs</div>' +
        '<div class="scroll-x" style="margin-top:10px"><table class="grid"><thead><tr>' +
        '<th>开始时间（北京时间）</th><th>触发方式</th><th>状态</th><th>成功 / 失败</th>' +
        '<th>逐基金结果</th><th>说明</th></tr></thead><tbody>' + rows +
        "</tbody></table></div></div>";
      $("doUpdate").addEventListener("click", async function () {
        var btn = this;
        btn.disabled = true; btn.textContent = "正在更新…";
        try {
          await api("/api/admin/update", { method: "POST" });
          var tries = 0;
          var timer = setInterval(async function () {
            tries++;
            try {
              var s = await api("/api/admin/runs?limit=1");
              if (!s.running || tries > 40) {
                clearInterval(timer);
                await refresh();
                msg("更新任务已结束，请查看日志", "ok");
              }
            } catch (e) { clearInterval(timer); }
          }, 1500);
        } catch (e) {
          btn.disabled = false; btn.textContent = "立即更新一次";
          msg(e.message, "err");
        }
      });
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

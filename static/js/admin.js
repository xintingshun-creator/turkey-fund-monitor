/* Turkey Fund Monitor V4.3 — Data Management page.
   All edits go through the API into SQLite. Identity columns (code / official
   name / management company / display alias / official links) are kept
   separate from the collected numeric fields.
   V4.3: history tab = query + table + export + import in one place; export
   only contains the six business fund datasets; import validates/dedupes. */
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
  var lastImportResult = null;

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

      provenanceHTML(f);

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

  function fundChecksHTML(prefix, selected) {
    var items = state.funds.map(function (f) {
      var on = selected.indexOf(f.code) >= 0;
      return '<label class="fc-item"><input type="checkbox" value="' + esc(f.code) + '"' +
        (on ? " checked" : "") + '><span class="fc-code">' + esc(f.code) +
        '</span><span class="fc-name">' + esc(f.display_name || f.name) + "</span></label>";
    }).join("");
    return '<div class="fund-checks" id="' + prefix + '">' + items + "</div>" +
      '<div class="fc-tools">' +
      '<button class="btn" type="button" data-fund-act="all" data-target="' + prefix + '">全选</button>' +
      '<button class="btn" type="button" data-fund-act="none" data-target="' + prefix + '">取消全选</button>' +
      '<span class="hint">未勾选任何基金时默认查询/导出全部九只</span></div>';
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
        box.querySelectorAll("input[type=checkbox]").forEach(function (el) {
          el.checked = on;
        });
        if (btn.dataset.target === "exFunds") {
          exportSel.codes = readChecks("exFunds");
          exportSel.touched = true;
        }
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

  function importResultHTML() {
    if (!lastImportResult) return "";
    var r = lastImportResult;
    var statusCn = { imported: "成功新增", updated: "已更新（保留旧版本）",
                     duplicate: "重复跳过", failed: "失败" };
    var details = (r.details || []).slice(0, 100).map(function (d) {
      return "<tr><td class='val num'>" + esc(d.row) + "</td><td>" +
        esc(d.fund_code || "—") + "</td><td class='val num'>" +
        esc(d.data_date || "—") + "</td><td>" +
        esc(statusCn[d.status] || d.status) + "</td><td>" + esc(d.message || "") + "</td></tr>";
    }).join("");
    var errs = (r.errors || []).length
      ? '<div class="import-errors"><strong>异常记录：</strong>' +
        (r.errors || []).map(function (e) { return "<div>" + esc(e) + "</div>"; }).join("") +
        "</div>"
      : "";
    return '<div class="import-result">' +
      '<div class="ir-cards">' +
      '<div class="ir-card"><span>总行数</span><b>' + esc(r.total || 0) + "</b></div>" +
      '<div class="ir-card ok"><span>成功新增</span><b>' + esc(r.imported || 0) + "</b></div>" +
      '<div class="ir-card"><span>更新修正</span><b>' + esc(r.updated || 0) + "</b></div>" +
      '<div class="ir-card"><span>重复跳过</span><b>' + esc(r.duplicates || 0) + "</b></div>" +
      '<div class="ir-card err"><span>失败</span><b>' + esc(r.failed || 0) + "</b></div>" +
      "</div>" +
      (r.dataset ? '<div class="hint" style="margin-top:8px">识别/指定数据类型：' +
        esc(r.dataset) + "</div>" : "") +
      errs +
      (details ? '<div class="scroll-x" style="margin-top:10px"><table class="grid">' +
        "<thead><tr><th>行号</th><th>基金代码</th><th>数据日期</th><th>结果</th><th>说明</th></tr></thead>" +
        "<tbody>" + details + "</tbody></table></div>" : "") +
      "</div>";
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

    var queryHtml =
      '<div class="admin-section"><div class="asec-head">' +
      '<div class="asec-title">一、历史数据查询 / Query</div>' +
      '<div class="asec-note">选择基金（可多选）、数据类型和日期区间，直接在下方表格查看数据库中的历史记录</div></div>' +
      '<div class="hf-block"><label class="hf-label">基金选择 Fund（可多选）</label>' +
      fundChecksHTML("hfFunds", histFilter.codes) + "</div>" +
      '<div class="inline-form" style="margin-top:12px">' +
      '<div class="fld"><label>数据类型 Data Type</label><select class="cell" id="hfType">' +
      typeOpts + "</select></div>" +
      '<div class="fld"><label>开始日期 Date From</label><input class="cell" type="date" id="hfFrom" value="' +
      esc(histFilter.date_from) + '"></div>' +
      '<div class="fld"><label>结束日期 Date To</label><input class="cell" type="date" id="hfTo" value="' +
      esc(histFilter.date_to) + '"></div>' +
      '<div class="fld"><label>排序 Sort</label><select class="cell" id="hfSort">' +
      sortOpts + "</select></div>" +
      '<div class="fld"><label>分页 Page Size</label><select class="cell" id="hfSize">' +
      sizeOpts + "</select></div></div>" +
      '<div class="btn-row" style="margin-top:12px">' +
      '<button class="btn primary" id="hfApply">查询</button>' +
      '<button class="btn" id="hfReset">重置</button></div></div>';

    /* ---- display ---- */
    var codesLabel = data.codes && data.codes.length
      ? data.codes.join("、") : "全部九只基金";
    var dateLabel = (data.date_from || data.date_to)
      ? ((data.date_from || "最早") + " 至 " + (data.date_to || "最新")) : "全部日期";
    var counts = data.counts || {};
    var countChips = Object.keys(TYPE_LABELS).map(function (k) {
      return '<span class="hc-chip' + (k === data.data_type ? " on" : "") + '">' +
        esc(TYPE_LABELS[k].split(" ")[0]) + " " + esc(counts[k] || 0) + "</span>";
    }).join("");
    var headCells = (data.columns || []).map(function (c) {
      return "<th>" + esc(c.label) + "</th>";
    }).join("");
    var bodyRows = (data.rows || []).map(function (row) {
      return "<tr>" + (data.columns || []).map(function (c) {
        var cls = (c.type === "num" || c.type === "pct" || c.type === "date" || c.type === "time")
          ? ' class="val num"' : "";
        return "<td" + cls + ">" + fmtCell(row[c.key], c.type, c.key) + "</td>";
      }).join("") + "</tr>";
    }).join("");
    var pager;
    if (data.page_size > 0) {
      pager = '<button class="btn" id="hpPrev"' + (data.page <= 1 ? " disabled" : "") +
        '>上一页</button><span class="hint" style="margin:0 8px">第 ' +
        data.page + " / " + data.pages + " 页 · 共 " + data.total + " 条</span>" +
        '<button class="btn" id="hpNext"' + (data.page >= data.pages ? " disabled" : "") +
        ">下一页</button>";
    } else {
      pager = '<span class="hint">当前显示全部 ' + data.total + " 条记录（未分页）</span>";
    }
    var displayHtml =
      '<div class="admin-section"><div class="asec-head">' +
      '<div class="asec-title">二、历史数据展示 / Results &nbsp;·&nbsp; ' +
      esc(TYPE_LABELS[data.data_type] || data.data_type) + "</div>" +
      '<div class="asec-note">基金：' + esc(codesLabel) + " · 日期：" + esc(dateLabel) +
      " · 共 " + esc(data.total) + " 条" +
      (data.unknown_codes && data.unknown_codes.length
        ? " · 未找到基金代码：" + esc(data.unknown_codes.join("、")) : "") +
      (data.truncated ? " · 已触及单次返回上限" : "") + "</div></div>" +
      '<div class="hc-chips">' + countChips + "</div>" +
      '<div class="scroll-x" style="margin-top:10px"><table class="grid"><thead><tr>' +
      headCells + "</tr></thead><tbody>" +
      (bodyRows || '<tr><td colspan="' + ((data.columns || []).length || 1) +
        '">当前筛选条件下暂无历史数据</td></tr>') +
      "</tbody></table></div>" +
      '<div class="btn-row" style="margin-top:10px">' + pager + "</div></div>";

    /* ---- export ---- */
    var dsChecks = DATASET_ORDER.map(function (k) {
      return '<label class="fc-item"><input type="checkbox" value="' + k + '"' +
        (exportSel.datasets[k] ? " checked" : "") + '><span class="fc-name">' +
        esc(DATASET_LABELS[k]) + "</span></label>";
    }).join("");
    var exportHtml =
      '<div class="admin-section"><div class="asec-head">' +
      '<div class="asec-title">三、数据导出 / Export</div>' +
      '<div class="asec-note">按勾选的基金和数据类型导出；普通下载仅包含基金业务数据，不含字段档案、来源记录、采集事件、更新日志等系统内部信息</div></div>' +
      '<div class="hf-block"><label class="hf-label">导出基金 Fund（可多选）</label>' +
      fundChecksHTML("exFunds", exportSel.codes) + "</div>" +
      '<div class="hf-block" style="margin-top:12px"><label class="hf-label">导出数据类型 Data Types（可多选）</label>' +
      '<div class="fund-checks" id="exTypes">' + dsChecks + "</div>" +
      '<div class="fc-tools">' +
      '<button class="btn" type="button" id="exTypesAll">全选</button>' +
      '<button class="btn" type="button" id="exTypesNone">取消全选</button>' +
      '<span class="hint">CSV 请只勾选一个数据类型；Excel / ZIP 可多选</span></div></div>' +
      '<div class="inline-form" style="margin-top:12px">' +
      '<div class="fld"><label>开始日期（可选）</label><input class="cell" type="date" id="exFrom" value="' +
      esc(exportSel.date_from) + '"></div>' +
      '<div class="fld"><label>结束日期（可选）</label><input class="cell" type="date" id="exTo" value="' +
      esc(exportSel.date_to) + '"></div></div>' +
      '<div class="btn-row" style="margin-top:12px">' +
      '<button class="btn" id="exCsv">下载 CSV（单个类型）</button>' +
      '<button class="btn primary" id="exXlsx">下载 Excel（选中工作表）</button>' +
      '<button class="btn" id="exZip">下载 ZIP（选中 CSV）</button>' +
      '<button class="btn" id="exFx">下载 CBRT 汇率历史 CSV（ForexBuying）</button>' +
      "</div>" +
      '<div class="hint" style="margin-top:8px">导出严格按勾选的基金代码执行：只勾选 RAA 时不会包含其他基金；' +
      "Excel 数值为真实数字单元格，日期与基金代码保持原始数据日期口径。</div></div>";

    /* ---- import ---- */
    var importHtml =
      '<div class="admin-section"><div class="asec-head">' +
      '<div class="asec-title">四、数据导入 / Import</div>' +
      '<div class="asec-note">支持 CSV / XLSX；自动识别基金代码、数据类型和数据日期；导入前校验，重复数据跳过，同日不同值作为修正版本保留旧记录，不影响其他日期与其他基金</div></div>' +
      '<div class="btn-row" style="align-items:center">' +
      '<input class="file-input" type="file" id="importFile" accept=".csv,.xlsx,.xlsm">' +
      '<select class="cell" id="importDataset" style="width:230px">' +
      '<option value="auto">自动识别数据类型 Auto</option>' +
      '<option value="current">当前/历史快照 Current · Snapshots</option>' +
      '<option value="nav">历史净值 NAV History</option>' +
      '<option value="size">历史规模 Size History</option>' +
      '<option value="returns">历史收益率 Returns History</option>' +
      '<option value="investors">历史投资者人数 Investors History</option>' +
      "</select>" +
      '<button class="btn primary" id="doImport">上传并导入</button>' +
      '<button class="btn" id="dlTemplate">下载 CSV 模板</button>' +
      "</div>" +
      '<div class="hint" style="margin-top:8px">CSV 至少需包含基金代码（fund_code）与数据日期（data_date / nav_date）及对应数据字段；' +
      "快照必须填写真实基金估值日期，不得用导入日期代替。</div>" +
      importResultHTML() + "</div>";

    $("tabHistory").innerHTML = queryHtml + displayHtml + exportHtml + importHtml;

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
      });
    });
    $("exTypesAll").addEventListener("click", function () {
      $("exTypes").querySelectorAll("input").forEach(function (el) {
        el.checked = true; exportSel.datasets[el.value] = true;
      });
    });
    $("exTypesNone").addEventListener("click", function () {
      $("exTypes").querySelectorAll("input").forEach(function (el) {
        el.checked = false; exportSel.datasets[el.value] = false;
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

    /* ---- bind import ---- */
    $("doImport").addEventListener("click", async function () {
      var file = $("importFile").files[0];
      if (!file) { msg("请先选择文件", "err"); return; }
      var btn = this;
      btn.disabled = true; btn.textContent = "正在导入…";
      var fd = new FormData();
      fd.append("file", file);
      fd.append("dataset", $("importDataset").value);
      try {
        var r = await fetch("/api/admin/import", { method: "POST", body: fd });
        var j = await r.json();
        if (!j.ok) throw new Error(j.error || ("HTTP " + r.status));
        lastImportResult = j.result;
        msg("导入完成：成功新增 " + (j.result.imported || 0) + " 行，更新 " +
            (j.result.updated || 0) + " 行，重复跳过 " + (j.result.duplicates || 0) +
            " 行，失败 " + (j.result.failed || 0) + " 行",
            (j.result.failed || 0) ? "err" : "ok");
        await refresh();
      } catch (e) {
        msg(e.message, "err");
      } finally {
        btn.disabled = false; btn.textContent = "上传并导入";
      }
    });
    $("dlTemplate").addEventListener("click", function () {
      var codes = readChecks("hfFunds");
      window.location = "/api/admin/template" +
        (codes.length ? "?codes=" + encodeURIComponent(codes.join(",")) : "");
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

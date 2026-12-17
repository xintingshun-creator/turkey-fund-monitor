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
        fundList(); renderEdit(); renderHistory();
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
        '<button class="btn" data-export="csv">导出 CSV</button>' +
        '<button class="btn" data-export="xlsx">导出 Excel</button>' +
      '</div><div class="hint" style="margin-top:8px">' +
      'Excel 含「当前数据 / 历史快照 / 历史净值 / 字段来源」四个工作表；CSV 单次导出一个数据集。' +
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
    $("tabEdit").querySelectorAll("[data-export]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        window.location = "/api/admin/export?format=" + btn.dataset.export +
          "&dataset=current";
      });
    });
  }

  function bindAllocDelete() {
    $("allocList").querySelectorAll("[data-del]").forEach(function (btn) {
      btn.onclick = function () { btn.closest(".alloc-row").remove(); };
    });
  }

  /* ---------------------------------------------------------- history tab */
  async function renderHistory() {
    if (!$("tabHistory")) return;
    try {
      var j = await api("/api/admin/history?code=" + encodeURIComponent(currentCode || ""));
      var h = j.history;
      var snap = h.snapshots.map(function (r) {
        return "<tr><td>" + esc(r.fund_code) + "</td><td>" + esc(r.data_date) +
          "</td><td class='val num'>" + esc(numFmt(r.last_price)) +
          "</td><td class='val num'>" + esc(numFmt(r.total_value)) +
          "</td><td>" + esc(r.source) + "</td><td>" + esc(r.origin) +
          "</td><td>" + esc(cnTime(r.retrieved_at)) + "</td></tr>";
      }).join("");
      var nav = h.nav.slice(0, 120).map(function (r) {
        return "<tr><td>" + esc(r.fund_code) + "</td><td>" + esc(r.nav_date) +
          "</td><td class='val num'>" + esc(numFmt(r.nav_value)) + "</td><td>" +
          esc(r.source) + "</td><td>" + esc(r.origin) + "</td></tr>";
      }).join("");
      $("tabHistory").innerHTML =
        '<div class="admin-section"><div class="asec-title">历史快照 / Snapshots</div>' +
        '<div class="scroll-x" style="margin-top:10px"><table class="grid"><thead><tr>' +
        '<th>基金</th><th>基金数据日期</th><th>单位净值</th><th>基金规模</th>' +
        '<th>来源</th><th>类型</th><th>取得时间（北京时间）</th></tr></thead><tbody>' +
        (snap || '<tr><td colspan="7">暂无记录</td></tr>') + "</tbody></table></div></div>" +
        '<div class="admin-section"><div class="asec-title">历史净值 / NAV History（最近 120 条，日期为该净值所属估值日）</div>' +
        '<div class="scroll-x" style="margin-top:10px"><table class="grid"><thead><tr>' +
        '<th>基金</th><th>净值日期</th><th>单位净值</th><th>来源</th><th>类型</th>' +
        '</tr></thead><tbody>' + (nav || '<tr><td colspan="5">暂无记录</td></tr>') +
        "</tbody></table></div></div>";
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

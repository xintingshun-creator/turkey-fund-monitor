# Turkey Fund Monitor V3.6 · 使用说明

> **V3.6 两项更新：**
> 1. **四支基金资产配置全部来自 TEFAS 官方接口**并显示在详情页（此前显示"未披露"的 SSR/BRE 现在有真实环形图：SSR 投资基金份额 100%，BRE 房地产 99.56% + 定存 0.19% + 基金份额 0.25%）。接口 `dagilimSiraliGetirT`，`fonTipi` 必须用 `GYF`/`GSYF` 枚举详见 `reports/V3.6_验收总报告.md`。
> 2. **服务绑定到所有网卡，内网可访问**：同事在同一内网打开 `http://192.168.2.118:8000/`（IP 以 `ipconfig getifaddr en0` 为准）。仅限内部网络，勿暴露公网。macOS 防火墙已放行项目 venv Python。

---

一套本地可长期运行的土耳其四支重点基金监控系统。所有页面数据来自 **Python 后端 → SQLite → 官网采集程序**，没有任何离线快照、预置 JSON 或模拟接口。

> **V3.5 最重要的变化：打通 TEFAS 官方 JSON API，四支基金全部字段与历史净值 1:1 对齐官网。**
> 此前 `/api/DB/*` 网关已下线、HTML 页面被 WAF 拦截的判断只对旧接口成立；新版 Next.js SPA 的
> `fonBilgiGetir` / `fonFiyatBilgiGetir` / `fonProfilDtyGetir` 三个官方接口稳定可用，四支基金
> （含此前被视为"官网无数据"的 SSR 与 BRE）的净值、份额、规模、投资者、市占、类别排名、日/月/YTD/1年收益
> 与真实历史净值全部从官网取得并写库。`collectors/tefas_api.py` 为权威来源，管理公司官网仅补充资产配置。
> 详见 `reports/V3.5_验收总报告.md`。

---

## 0. V3.5 改了什么（TEFAS 官方接口 1:1）

| 项目 | V3.4 | **V3.5** |
|---|---|---|
| 快照数据来源 | 四家管理公司官网，多字段显示"未披露" | **TEFAS 官方 JSON API：四基金 8/8 字段全部有值** |
| 历史净值 | RAA/NGC/BRE 来自管理公司、SSR 为空 | **四基金统一来自 TEFAS `fonFiyatBilgiGetir`，SSR 首次拥有 112 个真实净值点** |
| 净值来源标签 | 混用 manager 名称 | 统一为 `TEFAS`；迁移脚本 `scripts/migrate_tefas_nav.py`（幂等） |
| 收益口径 | 各管理公司口径不一、多项为空 | TEFAS `fonProfilDtyGetir` 提供月/YTD/1年收益，官网原值展示 |
| 验收 | 39/39（SSR 净值预期为空） | **39/39（SSR 净值改为预期有值），四基金 8/8 官网 1:1** |

复现：`python scripts/update_once.py` → `python scripts/reconcile.py` → `python scripts/verify_e2e.py`。

> **V3.3 最重要的变化：必须通过本地服务打开。**
> 桌面上的 `Turkey_Fund_Monitor.html` / `TEFAS_Fund_Monitor.html` 现在只是**启动引导页，不含任何基金数据**。
> 直接双击 HTML 看不到净值——这是刻意设计，目的是杜绝「用旧数据冒充实时数据」。
> 请先启动后端，再访问 `http://127.0.0.1:8000/`。

---

## 0. V3.4 改了什么（CBRT 汇率 + 30 分钟巡检 + 总览页整改）

| 项目 | V3.3 | **V3.4** |
|---|---|---|
| 总览页下半部分 | 四张卡片下方大片留白 | 新增与卡片同宽的 **USD/TRY 大型汇率区**：左侧最新官方汇率 / 当日涨跌 / 数据日期，右侧 1M·3M·1Y 历史折线（悬停显示日期与汇率） |
| 汇率数据 | 无 | **CBRT 官方公报** `tcmb.gov.tr/kurlar/*.xml`，口径固定 `Döviz Satış / ForexSelling`；写入 SQLite 表 `fx_rates`，经 `/api/fx` 返回 |
| 汇率历史 | 无 | 285 个真实官方交易日（2025-10-08 起），无插值、无第三方报价 |
| 采集频率 | 每天 23:00 一次 | **每 30 分钟检查一次官网**（内置 `IntervalScheduler`）；只有官网发布新估值日/新公报才写库 |
| 基金名称 | RAA 显示「Rota」 | 统一为 **Rota RAA**（代码 / 简称 / 正式登记名称 / 管理公司分列存储） |
| 卡片字段 | 英文标签 + Turkish Lira 等装饰小字 | 中文标签：最新单位净值 / 基金总规模 (TL) / 日收益率 / 月收益率 / YTD / 近一年收益率；缺失显示 — |
| 汇率校验 | 无 | `python scripts/verify_fx.py` 重新下载 CBRT 公报逐项比对，输出 `reports/FX_核对.md` |

### 新增/变更文件

| 文件 | 作用 |
|---|---|
| `collectors/fx.py` | CBRT 汇率采集模块（增量 + 一次性补历史 `backfill()`） |
| `data/schema.sql` → `fx_rates` | 汇率表：`rate_date` 主键、`usd_sell`、`usd_buy`、`bulletin_no`、`source_url`、`retrieved_at` |
| `app/store.py::fx_series()` | 按周期返回最新汇率、当日涨跌、历史点 |
| `app/web.py` → `/api/fx`、`POST /api/fx/refresh` | 汇率 API |
| `app/scheduler.py` | 由「每日 23:00」改为「每 30 分钟」区间调度 |
| `static/js/app.js`、`static/css/app.css` | 总览页汇率区与卡片排版 |
| `scripts/verify_fx.py` | 汇率核对脚本 |

### 汇率口径与时间规则（重要）

- 只用 CBRT **Döviz Satış（外汇卖出价）**；不使用现钞价、商业银行报价、第三方中间价。
- `rate_date` 取 XML 公报内的日期（伊斯坦布尔），**不把北京时间当天当作汇率发布日期**。
- CBRT 通常在土耳其时间下午发布当日公报；在此之前系统展示最近一个已公布交易日，并在页面上标注该日期（当前为 2026-12-01，公报 2026/226，1 USD = 50,8380 TRY）。
- 右上角只显示北京时间当天日期；基金卡片显示各自官方估值日；汇率区显示 CBRT 公报日。三者互不替代。

### 定时任务说明（二选一，不要同时开）

1. **内置调度（默认，已启用）**：`run.py` 运行时每 30 分钟检查一次。服务由 launchd `com.turkeyfundmonitor.web` 托管（开机自启、崩溃重启），因此电脑重启后会自动恢复采集。
2. **系统级 launchd（可选）**：`python scripts/install_scheduler.py` 安装 `StartInterval=1800` 的 LaunchAgent，适合「网页服务不常开」的场景。安装后请把 `FUND_MONITOR_SCHEDULE` 设为 `0`，否则每次检查会执行两遍。

---

## 0.1 V3.3 改了什么（数据真实性与历史净值图表整改）

| 项目 | V3.2 | **V3.3** |
|---|---|---|
| 打开方式 | 双击离线 HTML 快照，或启动服务 | **只能通过 `http://127.0.0.1:8000/`** |
| 数据来源 | 离线快照内嵌 `__SNAP__` + `window.fetch` 覆盖 | 彻底删除；前端只发真实 `fetch('/api/*')` |
| 后端不可用时 | 快照仍显示旧数值 | 显示 `BACKEND CONNECTION FAILED`，**不显示任何基金数值** |
| NGC 历史净值 | 22 点（页面内嵌 `window.priceHistory`） | **222 点**（找到官网图表真实接口 `/tr/fon/api/prices`） |
| BRE 历史净值 | 598 点混口径，含 1000→0.76 的虚假崩塌 | **433 点连续单位净值**；165 条旧口径标记 `legacy_non_nav` 保留审计但不绘图 |
| 历史点溯源 | 来源标签 | 每点含 `date` / `value` / `source` / `origin` / `retrieved_at`；tooltip 显示来源 |
| 字段溯源 | 来源、日期、采集时间、状态 | 增加 `raw_value`（官网原始值）、`unit`（单位）、`caliber`（口径） |
| 页面数值 | 可能显示历史核实值 | 只显示**当前官网确认**的字段；未确认的显示 `—`，数据库仍保留供审计 |
| 证据 | 页面截图 | `logs/access.log` 记录每个真实 HTTP 请求；`/api/health` 给出五层链路与表计数 |

V3.1（名称、排序、官方入口、北京时间）与 V3.2（只更新时间不更新数据的修复、删除重复日期说明）的全部能力均保留。

---

## 1. 快速开始（推荐：双击）

双击桌面 **`启动基金监控系统.command`**：自动创建 `.venv`、安装依赖、启动 Flask 服务，并打开浏览器。
关闭终端窗口即停止服务。

或命令行：

```bash
cd fund-monitor-system
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/init_db.py       # 首次建库；已有数据不删除
.venv/bin/python run.py
```

浏览器打开：

- 监控页 **`http://127.0.0.1:8000/`**
- 数据管理 **`http://127.0.0.1:8000/admin`**
- 链路健康检查 **`http://127.0.0.1:8000/api/health`**

启动后终端会打印五层链路：前端页面 / Python 后端 / SQLite / 官网采集程序 / 定时任务。

### 桌面上的其他入口

| 双击 | 作用 |
|---|---|
| `设置服务开机自启.command` | **推荐：只运行一次**。把服务交给 macOS 托管，之后开机自启、崩溃自动重启，不用开终端窗口、不用管 WorkBuddy 会话 |
| `启动基金监控系统.command` | 手动启动一次；弹出的终端窗口需保持打开，关掉服务即停（未设置自启时使用） |
| `页面设计_可编辑.css` → `应用我的页面设计.command` | 自己改颜色 / 字体 / 间距 / 布局 |
| `恢复默认设计.command` | 恢复出厂样式 |
| `基金数据_可编辑.xlsx` → `导入我改好的数据.command` | 改数字、名称、顺序、官网链接 |
| `安装每日自动更新.command` | 安装 macOS 系统级每日 23:00 采集任务 |
| `Turkey_Fund_Monitor.html` / `TEFAS_Fund_Monitor.html` | 仅启动引导页，**无数据** |

### 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `FUND_MONITOR_DB` | `data/monitor.db` | 数据库路径 |
| `FUND_MONITOR_TZ` | `Asia/Shanghai` | 北京时间 UTC+8 |
| `FUND_MONITOR_SCHEDULE` | `1` | 是否启用内置定时 |
| `FUND_MONITOR_UPDATE_HOUR` / `_MINUTE` | `23` / `0` | 每日自动更新时间（北京） |
| `FUND_MONITOR_HOST` / `_PORT` | `127.0.0.1` / `8000` | 服务地址 |

### 让服务一直在线（推荐）

桌面 `设置服务开机自启.command` 双击一次即可注册 `~/Library/LaunchAgents/com.turkeyfundmonitor.web.plist`（`RunAtLoad` + `KeepAlive`）。注册后服务由 macOS 托管：开机自动启动、崩溃自动重启，**不依赖终端窗口，也不依赖 WorkBuddy 会话**。日志在 `logs/launchd-web.out.log` / `launchd-web.err.log`。

```bash
launchctl print gui/501/com.turkeyfundmonitor.web   # 查看状态，应显示 state = running
launchctl bootout gui/501/com.turkeyfundmonitor.web # 取消开机自启
```

> 注意：由 AI 会话临时启动的后台进程会随会话结束被回收，不能当作长期服务。要稳定可用请用上面的自启注册，或在自己的终端里保持 `启动基金监控系统.command` 的窗口开着。

---

## 2. 五层链路（必须全部连接）

```
浏览器 http://127.0.0.1:8000/
   │ 真实 HTTP  fetch('/api/overview' | '/api/funds/<code>' | '/api/nav/<code>')
   ▼
app/web.py  (Flask)  ── 写 logs/access.log，提供 /api/health
   │ 只读 SQLite
   ▼
data/monitor.db
   ▲ 只有采集器写入
   │
collectors/managers.py  ── Rota / Anatolia / Atlas / QInvest 四个独立采集器
   ▲
app/scheduler.py + scripts/install_scheduler.py（或 scripts/update_once.py）
```

- HTML / JS 中没有 `__SNAP__`、没有 `window.fetch` 覆盖、没有预置基金数值。
- 后端不可用时 `static/js/app.js` 的 `connectionError()` 显示明确错误，**不做任何本地 fallback**。
- `logs/access.log` 是「浏览器请求真的到达后端」的证据（含时间、路径、状态码、耗时、UA）。

---

## 3. 项目结构

```
fund-monitor-system/
├── run.py                          本地启动入口（默认 127.0.0.1:8000）
├── config.py                       路径、北京时间、端口、官网 URL、字段标签、颜色
├── requirements.txt                Flask、openpyxl
├── app/
│   ├── web.py                      Flask 页面与 API；访问日志；/api/health
│   ├── db.py                       SQLite 连接、V3.1/3.2/3.3 迁移、种子装载、口径迁移
│   ├── store.py                    业务读写层；_confirmed() 只显示官网确认值；nav_series()
│   ├── transfer.py                 CSV / Excel 导入导出（4 个工作表）
│   └── scheduler.py                内置每日定时（北京时间）
├── collectors/
│   ├── base.py                     HTTP、TLS、重试、WAF 检测、日期解析
│   ├── managers.py                 ★ 四家官网采集器（含历史净值底层接口）
│   ├── runner.py                   ★ 四种采集结果、内容指纹、真实写入判定
│   └── rota.py / tefas.py          V3.0 旧采集器（保留，不再是主路径）
├── data/
│   ├── schema.sql                  数据库结构
│   ├── monitor.db                  ★ 数据库（含真实采集数据）
│   ├── seed_v31.json / seed_v31_nav.json
│   ├── probe/                      ★ 四家官网原始响应证据（8 个文件）
│   └── system_roots.pem            macOS 系统根证书缓存
├── static/
│   ├── css/app.css                 基础视觉样式
│   ├── css/custom.css              ★ 用户可编辑设计层（在 app.css 之后加载）
│   ├── css/custom.default.css      出厂默认设计
│   └── js/app.js / admin.js        前端逻辑（真实 fetch，无快照）
├── templates/index.html / admin.html
├── reports/                        ★ 官网逐字段核对报告 + V3.3 验收总报告
├── logs/access.log                 ★ 每个真实浏览器请求
├── logs/update.log                 采集运行日志
├── scripts/
│   ├── update_once.py              立即真实采集四家官网
│   ├── verify_e2e.py               ★ V3.3 端到端 35 项验收（需服务已启动）
│   ├── reconcile.py                ★ 实际访问官网 + 读 SQLite，生成逐字段核对报告
│   ├── verify_collection.py        数据库采集验收表
│   ├── test_failure_guard.py       失败保护测试（数据库副本）
│   ├── test_scheduler.py           真实触发内置调度循环
│   ├── install_scheduler.py        macOS launchd 安装 / 状态 / 卸载
│   ├── design.py                   设计文件 init / apply / reset
│   ├── init_db.py / build_v31_seed.py
│   └── make_editable_workbook.py / import_desktop_excel.py
├── 启动引导页.html                  桌面 HTML 的来源（无数据）
└── *.command                       双击启动 / 应用设计 / 恢复设计 / 导入数据 / 安装每日更新
```

### 数据库表

| 表 | 用途 |
|---|---|
| `funds` | 代码、正式名称、展示简称、管理公司、顺序、四个官方入口 URL |
| `snapshots` | 纯追加历史快照；`data_date` 是基金自己的估值日期 |
| `allocations` | 每次快照的资产配置（官网原文分类与占比） |
| `nav_history` | 历史单位净值；**V3.3 新增 `caliber`**，`unit_nav` 才参与绘图 |
| `field_meta` | 逐字段来源、数据日期、采集时间、状态；**V3.3 新增 `raw_value` / `unit` / `caliber`** |
| `overrides` / `field_locks` | 人工编辑值与手动锁定 |
| `fund_collection_status` | 逐基金区分最近成功读取 / 最近真实写入 / 失败原因 / 累计次数 |
| `update_runs` / `settings` | 运行日志；`last_success_at` 仅在真实写入后推进 |

---

## 4. 四家官网数据来源与限制（重要）

| 基金 | 官网 | 实际披露 | 历史单位净值 | 页面显示 |
|---|---|---|---|---|
| **RAA** | Rota Portföy `rotaportfoy.com.tr` | Daily / Monthly / YTD / Yearly Return、Fund Share Price、Total Value、Asset Allocation | `/api/Fon/GetFundDataByDatePeriod?fundCode=RAA&period=5` → 251 点 | 四项收益齐全，真实曲线 |
| **NGC** | Anatolia Portföy `anatoliaportfoy.com.tr` | 内嵌 `fundDataJson`：P1D / P1M、price、total_mv、shares、investor_count、FundDistribution | **`/tr/fon/api/prices?code=NGC&start=2026-01-13&end=…` → 222 点** | YTD（`XYTD`）与近一年（`P1Y`）官网为 `null` → `—` |
| **BRE** | Atlas Portföy `atlasportfoy.com` | `Son Fiyat`、`Son 1 Ay Getirisi`、`Son 1 Yıl Getirisi` | `/fon-detay-data/?kod=BRE` → 598 行中 433 行是连续单位净值 | 日收益 / YTD / 规模 / 份额 / 投资者 / 资产配置 → `—` |
| **SSR** | Astra Portföy 已更名 QInvest Portföy | 设立与管理基金清单均未列 SSR | 无 | 全部 `—`，NAV Trend 显示具体原因的空状态 |

### 官网图表底层数据的两个关键发现

- **NGC**：官网 `chart.min.js` 的 `getApiBasePath()` 生成 `/tr/grafik/api/prices`，实测 404；页面内嵌 `window.priceHistory` 只有 22 点。真实接口是 `/tr/fon/api/prices`，返回 222 个真实单位净值点。这是此前 1 年走势图缺失的根因。
- **BRE**：官网 `fiyat[]` 前 165 行（2024-08-16 ~ 2025-04-03）从 `1000.0` 降到 `0.761817`，与当前 `Son Fiyat 2.072429` 不是同一口径。V3.3 标记为 `caliber='legacy_non_nav'` 保留审计但**不参与绘图**，避免虚假崩塌。不插值、不平滑、不修改真实净值。

### 其他明确限制

- **TEFAS**：本机 HTTP 与 headless Chrome 访问 `tefas.gov.tr` 被 WAF `Request Rejected`，旧 `/api/DB/*` 返回 `ERR-002` / 404。TEFAS 链接只作为官方入口保留，**不标为已确认有效数据来源**，不用于自动采集。
- **KAP**：四只基金各用各自的 KAP 链接（NGC / BRE / SSR 用官方 `fundOid`，RAA 用管理公司 KAP 公司页），仅作入口，不自动采集。
- **QInvest TLS**：证书链不完整，仅该只读公开页使用不校验证书的连接，日志中明确记录。
- 官网未披露的字段：数据库按 append-only 保留历史核实值供审计，`field_meta.status` 标记 `unverified`，页面显示 `—`，**不用旧值冒充当前官网数据**。
- 技术报告：`GET /api/sources` 逐基金列出可用 / 未披露字段与 TEFAS 状态。

---

## 5. 自动更新

### 四种结果

| 状态 | 含义 | 写数据库 | 推进更新时钟 |
|---|---|---|---|
| `updated` | 官网读到新估值日 / 同日修订 / 新增历史净值点 | 是 | 是 |
| `unchanged` | 官网访问成功，内容指纹一致 | 否 | 否 |
| `not_published` | 官网可访问但尚未发布可核实的新估值日 | 否 | 否 |
| `failed` | 官网不可达 / 解析失败，记录原因 | 否 | 否 |

`settings.last_success_at` **只在 `funds_written > 0` 时推进**；每只基金单独 try/except，失败不覆盖上一次有效数据，不刷新字段溯源，不把旧数据的日期改成当天。

### 三个（实际是四个）时间互不替代

| 概念 | 位置 | 含义 |
|---|---|---|
| 系统最近真实写入 | `settings.last_success_at` | 只有完成「官网采集 + 校验 + 数据库写入」才更新 |
| 最近一次任务运行 | `settings.last_run_at` / `update_runs` | 每次运行都记，与是否写入无关 |
| 基金数据日期 | `snapshots.data_date` | 官方估值日，各基金可不同 |
| 净值日期 | `nav_history.nav_date` | 每个 NAV 点所属估值日 |

`fund_collection_status.last_success_at`（成功读取官网）与 `last_write_at`（真实写入）分列保存。所有系统时间用北京时间 UTC+8 显示，数据库内部以 UTC ISO 存储。

### 运行与定时任务

```bash
.venv/bin/python scripts/update_once.py                  # 立即真实采集，输出完整 JSON
curl -X POST http://127.0.0.1:8000/api/admin/update     # 或点管理页「立即更新一次」
.venv/bin/python scripts/verify_collection.py            # 只读数据库验收表

# V3.4 默认：run.py 内置调度每 30 分钟检查一次（无需额外安装）
# 可选：系统级 launchd，同样 30 分钟一次（与内置调度二选一）
.venv/bin/python scripts/install_scheduler.py
.venv/bin/python scripts/install_scheduler.py --status
.venv/bin/python scripts/install_scheduler.py --uninstall

# Linux cron（每 30 分钟）
*/30 * * * * cd /path/to/fund-monitor-system && .venv/bin/python scripts/update_once.py
```

> 内置定时器只在 `run.py` 进程存活时有效。本机已用 launchd `com.turkeyfundmonitor.web` 托管该进程（`KeepAlive=true`、`RunAtLoad=true`），因此服务常驻、电脑重启后自动恢复，30 分钟巡检随之继续。原来的 `com.turkeyfundmonitor.daily`（每日 23:00）已卸载，避免与内置调度重复执行。

---

## 6. 数据管理页 `/admin`

三个页签：**数据编辑**（基金身份、官方入口、数据字段、资产配置、字段来源、导入导出）、**历史数据**（历史快照与历史净值）、**更新与日志**（手动更新、逐基金结果、运行日志）。

- **手动锁定**：保存数据字段后自动锁定，锁定字段不会被自动采集覆盖；解锁会删除人工值并恢复自动采集值。历史快照永远不被改写。
- **导入 / 导出**：Excel 四个工作表 `当前数据` / `历史快照` / `历史净值` / `字段来源`；CSV 单次一个数据集 `current` / `snapshots` / `nav` / `fields`。
- **口径守卫**：导入当前数据必须填 `data_date`（基金估值日期）；标注 `Rota Portfoy` 的历史净值只能归属 RAA。导入按新增快照处理，旧记录完整保留。

---

## 7. 页面结构

### 总览页 `/`

顶部只有 `Turkey Fund Monitor · 土耳其重点基金监测` 与右上角北京时间 `YYYY.MM.DD`（唯一日期，是日历日期不是更新时间）；下方四张卡片，顺序 **RAA / NGC / BRE / SSR**。无状态条、无模块编号、无版本号、无免责声明、无页脚文字。卡片显示基金代码、简称、官方估值日、最新单位净值、基金总规模 (TL)、日收益率、月收益率、YTD、近一年收益率与 `View Fund Detail`。

四张卡片下方是与卡片同宽的 **USD / TRY 汇率区**：左侧 `1 USD = 50,8380 TRY`、当日涨跌、CBRT 公报日与口径；右侧 1 个月 / 3 个月 / 1 年历史折线，悬停显示日期与汇率。数据来自 `/api/fx`，SQLite 表 `fx_rates`。

### 详情页 `/#/RAA`（NGC / BRE / SSR 同构）

1. `Fund Information` — Last Price / Shares / Fund Total Value / Category Degree / Investors / Market Share
2. `基金资产配置` — 真实环形图，分类与占比来自官网原文，不为凑满 100% 调整数字；官网当前未披露时显示空状态
3. `Return Information` — Daily / Monthly / YTD / Last 1 Year Return，2×2 卡片
4. `NAV Trend` — 近 1 个月 / 3 个月 / 1 年，真实历史净值折线图，悬停显示**净值日期、单位净值、官方来源**；无数据时显示具体原因的空状态
5. `Official Sources` — 管理公司官网（含基金页）、TEFAS 基金详情页、KAP，均为简洁文字入口

详情页不重复显示数据日期、系统更新时间或来源说明。后台数据库仍完整保存数据日期、采集时间、来源与逐字段溯源，**不要删后台字段**。

可用 `?period=1m#/NGC` 这类深链直接以指定周期打开详情页，便于核对三个周期。

---

## 8. ★ 自己改页面的设计

**改页面外观，不改数据**：

1. 用任何文本编辑器打开桌面 `页面设计_可编辑.css`。
2. 第 1 区改颜色、字体、圆角；第 2 区是版式示例（删注释即生效）；第 3 区可写任意 CSS。
3. 双击 `应用我的页面设计.command` → 同步到 `static/css/custom.css`（在 `app.css` 之后加载）。
4. **刷新浏览器（Cmd+Shift+R）即可看到新设计，不需要重启服务**。V3.3 没有离线快照需要重建。
5. 不满意双击 `恢复默认设计.command`。

```bash
.venv/bin/python scripts/design.py init     # 首次生成桌面可编辑文件
.venv/bin/python scripts/design.py apply    # 应用
.venv/bin/python scripts/design.py reset    # 恢复默认
```

> 改数据请用 `/admin` 或 `基金数据_可编辑.xlsx`。`custom.css` 只影响外观，永远不写数据库。

---

## 9. 数据质量控制

- 资产配置合计偏离 100% 超容差 → 提示，**不改原始数据**。
- 单位净值 × 份额 与基金总规模偏差 > 5% → 提示复核。
- 净值较上一条跳变 > 20% → 提示复核。
- 所有异常只写 `qc_flags`，绝不自动改数。
- 缺失值统一 `—`；收益率格式统一 `+` / `-`、4 位小数、土耳其逗号小数分隔、末尾 `%`，绝不显示 `0%`。
- 每个估值日只有一条净值记录（`UNIQUE(fund_id, nav_date)`）；`nav_series()` 只取 `caliber='unit_nav'`。
- `scripts/verify_e2e.py` 检查每点含 `source`、无重复日期、无插值、`official_only=true`。

---

## 10. 验收报告与复核命令

完整实测结果见 **`reports/V3.4_验收总报告.md`**（V3.4 交付前测试 + 四家官网逐字段核对表 + 历史净值核对 + CBRT 汇率核对 + 限制说明）；V3.3 的详细报告保留在 `reports/V3.3_验收总报告.md`。

```bash
.venv/bin/python scripts/verify_e2e.py          # ★ 39 项端到端验收（服务需已启动）
.venv/bin/python scripts/update_once.py         # 真实采集四家官网
.venv/bin/python scripts/verify_collection.py   # 数据库采集验收表
.venv/bin/python scripts/reconcile.py           # 重新生成四家官网逐字段核对报告
.venv/bin/python scripts/verify_fx.py           # 重新下载 CBRT 公报核对汇率
.venv/bin/python scripts/fx_backfill.py        # 首次安装后补满一年汇率历史（可选）
.venv/bin/python scripts/test_failure_guard.py  # 失败保护（数据库副本）
.venv/bin/python scripts/test_scheduler.py      # 调度循环
```

报告目录 `reports/`：`RAA_官网核对.md` / `NGC_官网核对.md` / `BRE_官网核对.md` / `SSR_官网核对.md` / `官网核对汇总.md` / `官网核对.json` / `FX_核对.md` / `V3.4_验收总报告.md` / `V3.3_验收总报告.md` 及原始测试输出。

`curl http://127.0.0.1:8000/api/health` 可随时查看五层链路状态、数据库表计数、`offline_snapshot=false`、`embedded_data=false`。

---

## 11. 常见问题

**Q：双击桌面 HTML 为什么看不到基金数据？**
V3.3 已彻底删除离线快照。桌面 HTML 只是启动引导页。请先双击 `启动基金监控系统.command`，再访问 `http://127.0.0.1:8000/`。

**Q：页面显示 `BACKEND CONNECTION FAILED`？**
后端没启动或已关闭。这是预期行为：系统宁可明确报错，也不显示旧数据。启动 `python run.py` 后刷新。

**Q：右上角日期变了，但基金数据没变，是不是又坏了？**
不是。右上角是**北京时间日历日期**，不是系统更新时间，不能当作「数据已更新」的证据。真正的更新时间在 `/admin` 顶部，只有完成真实数据库写入才推进。用 `verify_collection.py` 看逐基金采集结果与数据库行数。

**Q：运行显示 `unchanged` 正常吗？**
正常。官网访问成功但内容与数据库一致，按「不重复写旧数据、不推进时钟」处理。看 `update_runs` / `fund_collection_status`，不要看页面日期。

**Q：为什么 SSR 全部是 `—`、没有走势图？**
Astra Portföy 官网已更名 QInvest Portföy，设立与管理基金清单均未列 SSR，无基金详情页、无收益披露、无历史净值接口。如实显示空状态，不伪造曲线。

**Q：为什么 NGC 的 YTD / 近一年收益是 `—`？**
Anatolia 官网内嵌数据 `XYTD` 与 `P1Y` 为 `null`；不估算、不用其他周期口径替代。

**Q：为什么 BRE 的走势图从 2025-04-04 开始，而不是 2024-08-16？**
官网 `fiyat[]` 更早的 165 行是不同口径（1000→0.76），不是当前单位净值。保留审计但不混入曲线，避免虚假崩塌。

**Q：改了 CSS 但页面没变？**
浏览器缓存，强制刷新 Cmd+Shift+R；并确认已双击 `应用我的页面设计.command`。V3.3 不需要重建任何离线文件。

**Q：换了电脑怎么迁移？**
整个 `fund-monitor-system` 文件夹拷过去即可（路径全部相对 `config.py` 定位）。首次运行会自动建虚拟环境、装依赖、生成 macOS 系统根证书缓存。

---

*V3.3 · 无离线快照 · 五层链路真实连接 · 每个历史净值点可追溯到官网 · 更新时间只在真实数据库写入后推进 · 所有无可靠来源的字段显示 `—`，无任何模拟或估算数据。*

# Turkey Fund Monitor — Vercel 部署版（V3.7）

土耳其重点基金监控系统：RAA / NGC / BRE / SSR 四只基金 + USD/TRY 汇率，
数据全部来自 TEFAS 与 CBRT 官方接口，无任何模拟数据或离线快照。

本文件夹是可直接上传 GitHub 并由 Vercel 部署的完整项目（前端 + Flask 后端 + 真实数据库 + 采集程序 + 定时任务）。

---

## 1. 架构与工作原理（务必先读）

Vercel 的 Serverless 函数**文件系统只读、且每次调用后重置**，不能像本地那样
常驻运行 Flask + SQLite 写入。因此采用如下成熟方案：

```
浏览器 ──HTTPS──> Vercel（Flask 只读 API + 前端页面）
                        │ 读取仓库内 data/monitor.db（真实数据）
                        │
GitHub Actions ──每30分钟──> 运行 scripts/vercel_update.py
                        │ 采集 TEFAS / CBRT，写回 data/monitor.db
                        │ commit + push
                        ▼
                  Vercel 检测到提交 → 自动重新部署 → 网站数据更新
```

- **网站（Vercel）**：只读。`VERCEL=1` 时自动进入只读模式，只读取数据库，
  不写入任何文件。页面、四只基金详情、净值/资产配置/汇率图表、全局时间组件全部保留。
- **数据更新（GitHub Actions）**：在真正可写的 Linux 运行器上执行真实采集，
  写回数据库并提交。无需你本地电脑开机。
- **数据持久化**：数据库作为仓库文件随每次提交持久保存，不需要购买外部数据库。

这是一个有意的设计取舍：Vercel 负责"展示"，GitHub 负责"更新"。数据永远是真实的，
只是更新频率取决于 GitHub Actions 的定时（约 30 分钟，GitHub 高峰时可能延迟几分钟）。

### SQLite 只读兼容性（重要修复，勿回退）

Vercel 的文件系统只读，无法创建 SQLite 的 WAL/SHM 辅助文件。本交付包已做如下处理，
解决了 `/api/health`、`/api/overview` 曾返回 `unable to open database file` 的问题：

1. `data/monitor.db` 已在本地执行 `wal_checkpoint(TRUNCATE)` 并转换为 **DELETE**
   journal mode（`PRAGMA journal_mode=DELETE`）。主数据库文件完全自包含，不依赖任何
   `-wal` / `-shm` 文件；仓库中也不包含这些辅助文件。
2. `app/db.py` 在只读模式（Vercel）下使用
   `file:<path>?mode=ro&immutable=1` 打开数据库：`immutable=1` 让 SQLite 完全不做锁、
   不创建任何辅助文件、不写入任何内容——这是只读部署上唯一可靠的打开方式。
3. `vercel.json` 通过 `includeFiles: "data/monitor.db"` 显式确保数据库文件被打包进
   Serverless 函数。
4. GitHub Actions 的采集脚本 `scripts/vercel_update.py` 在每次采集后都会再次执行
   checkpoint + 转 DELETE，保证提交回仓库的数据库始终是 Vercel 可读状态（防止再次变回 WAL）。

**数据完整性**：以上操作不修改任何业务数据。四只基金、847 个历史 NAV 点、
288 条 USD/TRY 汇率、资产配置与历史记录全部原样保留（修复前后逐表计数一致，
`PRAGMA integrity_check = ok`）。

---

## 2. 部署到 Vercel（约 5 分钟）

### 前提
- 一个 GitHub 账号、一个 Vercel 账号（可用 GitHub 账号直接登录 Vercel）。

### 步骤

**第 1 步：上传到 GitHub**
1. 在 GitHub 新建一个仓库（建议私有，因数据虽公开但避免他人改动），例如 `turkey-fund-monitor`。
2. 把本文件夹全部内容（含隐藏的 `.github` 目录和 `.env.example`）上传到该仓库的 main 分支。
   - 可以用网页上传，也可以用 git：
     ```bash
     cd Turkey-Fund-Monitor-Vercel
     git init
     git add -A
     git commit -m "initial Vercel deployment"
     git remote add origin https://github.com/你的账号/turkey-fund-monitor.git
     git branch -M main
     git push -u origin main
     ```
   - 注意：`.github/workflows/update-data.yml` 必须上传，否则自动更新不会运行。

**第 2 步：导入 Vercel**
1. 登录 https://vercel.com → **Add New → Project**。
2. 选择刚创建的 GitHub 仓库，点 **Import**。
3. Framework Preset 选 **Other**；Build Command / Output Directory 留空（已由 vercel.json 配置）。
4. 环境变量：无需设置（见下方清单，全部可选）。
5. 点 **Deploy**。约 1 分钟后得到形如 `https://xxx.vercel.app` 的网址，即正式公网地址，自带 HTTPS。

**第 3 步：验证**
- 打开 `https://你的域名/` 应看到四基金总览。
- 打开 `https://你的域名/api/health` 应返回 JSON，`read_only` 为 `true`，`counts.funds` 为 4。
- 点击任一基金卡片，详情页与图表应正常。

### 自定义域名（可选）
Vercel 项目 → Settings → Domains → 添加你的域名，按提示在域名商处添加一条 CNAME 记录即可，HTTPS 证书由 Vercel 自动签发。

---

## 3. 自动更新配置（GitHub Actions）

文件：`.github/workflows/update-data.yml`，已配置好，上传后自动生效。

- **触发频率**：每 30 分钟一次（`cron: '*/30 * * * *'`），也可在 Actions 页面手动点 **Run workflow**。
- **需要配置吗**：不需要。workflow 使用 GitHub 自动提供的 `GITHUB_TOKEN`（workflow 里已声明 `contents: write` 权限），无需你手动创建密钥。
- **如果自动更新没运行**：GitHub 对长期无活动的仓库会暂停定时任务。进入仓库 → Actions → 确认 workflow 已启用；若被暂停，点启用即可。
- **更新流程**：采集脚本把新数据写入 `data/monitor.db` → 若有变化则提交并推送 → Vercel 自动重新部署。
- **失败保护**：某个官网采集失败时保留上一次成功数据，不会用假数据覆盖（沿用原有采集逻辑）。

### 手动触发一次更新
GitHub 仓库 → Actions → **Update fund data** → **Run workflow**。

---

## 4. 环境变量清单

**Vercel 上无需配置任何环境变量**（`VERCEL=1` 由平台自动注入，代码据此进入只读模式）。

以下均为可选，仅本地运行时可能需要，详见 `.env.example`：

| 变量名 | 默认值 | 用途 | Vercel 是否需设置 |
|---|---|---|---|
| `VERCEL` | 平台自动设为 `1` | 开启只读模式 | 否（自动） |
| `FUND_MONITOR_READONLY` | `0` | 手动强制只读 | 否 |
| `FUND_MONITOR_DB` | `data/monitor.db` | 数据库路径 | 否 |
| `FUND_MONITOR_TZ` | `Asia/Shanghai` | 时区（北京时间） | 否 |
| `FUND_MONITOR_HOST` | `0.0.0.0` | 本地监听地址 | 否 |
| `FUND_MONITOR_PORT` | `8000` | 本地端口 | 否 |
| `FUND_MONITOR_SCHEDULE` | `1` | 本地内置调度开关 | 否（Vercel 由 Actions 负责） |

**没有任何 API 密钥、Token 或密钥需要填入 Vercel。**

---

## 5. 本地运行（可选，用于开发与数据维护）

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
# 浏览器打开 http://127.0.0.1:8000/
```

本地模式是可读写的：可在 `/admin` 页面手动编辑数据、立即更新、导入导出。
这些写操作在 Vercel 上被禁用（只读），因为 Vercel 无法持久化写入。

---

## 6. 无法迁移到 Vercel 的功能及原因（如实说明）

| 功能 | Vercel 上状态 | 原因 / 替代方案 |
|---|---|---|
| 网站手动编辑数据（/admin 的保存、锁定、导入） | **不可用**（返回 405） | Vercel 文件系统只读，无法持久化写入。数据更新改由 GitHub Actions 自动采集；如需人工修数，请在本地运行 `python run.py` 编辑后，把 `data/monitor.db` 提交到仓库，Vercel 会自动重新部署。 |
| 网页内"立即更新一次"按钮 | **不可用**（返回 405） | 同上。用 GitHub Actions 的 **Run workflow** 手动触发。 |
| Flask 进程内常驻定时任务 | **不启用** | Serverless 函数不会常驻。改由 GitHub Actions 定时触发（已配置）。 |
| Vercel Cron | **未使用** | Vercel Cron 只能发起 HTTP 请求，而 Vercel 函数无法写入持久化数据库，故采用 GitHub Actions（可写仓库）而非 Vercel Cron。 |
| 外部数据库 | **不需要** | 数据库作为仓库文件 + GitHub 提交实现持久化，无需 PostgreSQL 等外部数据库。 |

以上限制只影响"写入/编辑"，不影响任何展示功能：四基金总览、四个详情页、最新净值/规模/份额/投资者数、日/月/YTD/近一年收益、资产配置饼图、历史 NAV 走势图、USD/TRY 汇率与 1月/3月/1年切换、全局时间组件、全站日期清理、官方来源链接、页面跳转——全部保留且正常。

---

## 7. 项目结构

```
Turkey-Fund-Monitor-Vercel/
├── api/index.py                  # Vercel serverless 入口（WSGI app）
├── vercel.json                   # Vercel 构建与路由配置
├── requirements.txt              # 依赖：Flask、openpyxl
├── .env.example                  # 环境变量示例（无密钥）
├── .github/workflows/
│   └── update-data.yml           # 每30分钟采集并回写数据库
├── app/                          # Flask 后端：路由、数据读取、导入导出、调度
├── collectors/                   # TEFAS / CBRT 官方数据采集
├── data/
│   ├── monitor.db                # 真实数据库（4基金/847净值点/288汇率点）
│   ├── schema.sql                # 建表 SQL
│   ├── seed*.json                # 初始化数据
│   └── system_roots.pem          # SSL 证书链（采集用）
├── scripts/
│   ├── vercel_update.py          # GitHub Actions 专用更新入口
│   ├── init_db.py                # 数据库初始化
│   ├── update_once.py            # 单次更新（本地）
│   └── verify_*.py 等            # 数据校验脚本
├── static/                       # CSS / JS
├── templates/                    # index.html（总览+详情）、admin.html（数据管理）
├── config.py                     # 配置（含 Vercel 只读模式识别）
└── run.py                        # 本地启动入口
```

---

## 8. 数据来源

- 基金净值与字段：TEFAS 官方 JSON API（`fonBilgiGetir` / `fonFiyatBilgiGetir` / `fonProfilDtyGetir` / `dagilimSiraliGetirT`）
- 汇率：CBRT 官方 `Döviz Satış / ForexSelling`
- 页面底部"Official Sources"保留各基金管理公司、TEFAS、KAP 官方链接。

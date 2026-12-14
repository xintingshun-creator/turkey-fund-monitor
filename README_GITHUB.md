# Turkey Fund Monitor

土耳其九支重点基金的本地监控与可视化系统。

数据来自 **TEFAS 官方接口 + CBRT 官方汇率 + 土耳其财经媒体 RSS**，经 Python 后端写入 SQLite；页面全部由真实数据渲染，没有离线快照、预置假数据或模拟接口。

---

## 页面结构（四层）

| 路径 | 页面 | 说明 |
|---|---|---|
| `/` | Landing Page | 榕树 + 「祝您一叶生财」+ 撕纸转场 |
| `/monitor` | Market Overview | **九支基金 3×3 总览（页面主体）**；右上角手绘燕尾夹，点击展开 `TODAY'S FX` 与 `DAILY BRIEF` 两张悬浮便利贴；右下角种子生长动画是数据管理入口 |
| `/funds` | Fund Universe | 同一套九基金网格（独立路由） |
| `/monitor#/CODE` | Fund Details | 单支基金详情（图表 / 资产配置 / 收益 / 官方来源），返回入口 `← Fund Universe` |
| `/news-test` | 新闻测试页 | 独立采集测试页，**不与首页任何入口相连** |
| `/admin` | 数据管理 | 采集触发与状态（由右下角小树进入，页面上无文字链接） |

**九支基金**：RAA · NGC · BRE · SSR · GF2 · YG7 · NH2 · FT1 · NUZ。数据缺失时显示 `—`，不以 0 代替。
**桌面端一屏**：1536×960 / 1366×768 / 1280×800 / 1920×1080 均完整显示九张卡片且无纵向滚动；平板两列、手机单列可滚动。

---

## 快速开始

```bash
git clone <this-repo>
cd turkey-fund-monitor

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python run.py
```

打开 <http://127.0.0.1:8000/>。

macOS 可直接双击 **`启动系统.command`**，会自动建虚拟环境、装依赖并启动。

首次运行会从随仓库分发的 `seed_v31*.json` 初始化九支基金（含真实历史净值）；之后由采集器从官方接口更新。

---

## 技术栈

| 层 | 实现 |
|---|---|
| 后端 | Flask（`app/web.py`） |
| 数据 | SQLite（`data/monitor.db`，运行时生成，不入库） |
| 采集 | `collectors/`：TEFAS 官方 API、CBRT 汇率、新闻 RSS/Atom |
| 前端 | 原生 JS（`app.js`）+ 手写 CSS + 原创 SVG（榕树、叶片、生长动画） |
| 定时 | 服务内置 30 分钟巡检 |

依赖只有 `Flask` 与 `openpyxl`。

---

## 主要接口

| 路径 | 说明 |
|---|---|
| `GET /api/health` | 健康检查 |
| `GET /api/overview` | 九支基金总览 |
| `GET /api/funds/<code>` | 单支基金详情 |
| `GET /api/nav/<code>` | 历史净值 |
| `GET /api/fx` | CBRT USD/TRY |
| `GET /api/news/brief` | 本周快讯（只读） |

## 采集

```bash
.venv/bin/python scripts/update_once.py        # 采集一次基金数据
.venv/bin/python scripts/news_collect_test.py  # 采集一次新闻
```

## 目录

```
app/            Flask 应用、路由、SQLite 初始化
collectors/     官方数据采集器
scripts/        一次性任务与维护脚本
static/         CSS / JS / SVG / 图片
  css/          app.css(基础) · custom.css(全站设计层) · banyan.css(落地页) · leaf-cursor.css(全站叶片指针)
  js/           app.js(总览/卡片/便利贴/彩蛋) · banyan.js(落叶与撕纸) · admin.js(数据管理)
  img/          榕树与叶片 SVG、纸张纹理素材
templates/      Jinja2 模板（index / brand / admin / news_test）
data/           种子数据（入库）+ 运行时数据库（不入库）
reports/        验收报告
```

### 正式文件与临时文件的区分

仓库内**只有运行必需的文件**，没有测试脚本、调试产物或备份副本：

| 类别 | 位置 | 说明 |
|---|---|---|
| 正式源码 | `app/` `collectors/` `scripts/` `static/` `templates/` `config.py` `run.py` | 全部在 Git 版本控制下 |
| 运行时产物 | `data/monitor.db` `logs/` `reports/*.png,csv` | 由 `.gitignore` 排除，本地自动生成 |
| 编辑期备份 | `.backup-*/` `*.bak_pre9_*` | 由 `.gitignore` 排除，不入库 |

浏览器自动化验收脚本（CDP）保存在**开发工作目录**，不属于产品代码，因此不在本仓库内。

### 视觉规范

全站共用一套参数（`custom.css` 的 `:root`），落地页、总览页、详情页使用同一张纸张纹理素材与同一组色值：

| 变量 | 值 | 用途 |
|---|---|---|
| `--paper` | `#F4F1E9` | 暖米白纸张背景 |
| `--ink` / `--ink-strong` | `#46513F` / `#333E30` | 深橄榄墨色文字 |
| `--card` | `#FAF8F2` | 略浅于背景的暖白卡片 |
| `--pos` / `--neg` | `#51694A` / `#9C5A4A` | 柔和橄榄绿 / 低饱和砖红 |
| 香槟金 | `#A98C55` `#D8C49A` | 仅用于 RAA 皇冠等少量重点 |

---

## 说明

- 数据来自公开官方接口，仅供个人研究参考，**不构成投资建议**。
- 服务默认只监听本地；如需内网访问请自行调整，**不要暴露到公网**。
- 多数基金的管理公司/KAP 链接尚未逐一核验，仓库中留空而非猜测；TEFAS 官方链接始终可用。

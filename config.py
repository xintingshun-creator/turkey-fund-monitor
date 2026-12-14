"""Central configuration — Turkey Fund Monitor V3.3.

All paths are relative to this file, so the project can be moved to any folder
or another computer without editing code.
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"
REPORT_DIR = BASE_DIR / "reports"
PROBE_DIR = DATA_DIR / "probe"          # raw official responses kept as evidence

DB_PATH = Path(os.environ.get("FUND_MONITOR_DB", str(DATA_DIR / "monitor.db")))
# Vercel serverless sets VERCEL=1 automatically. FUND_MONITOR_READONLY=1 can
# force the same read-only mode elsewhere (e.g. to preview the deployed behaviour
# locally). In read-only mode the app only reads the committed SQLite file and
# never writes/creates WAL/SHM sidecar files — those cannot exist on Vercel's
# read-only filesystem. Collection writes happen in GitHub Actions instead.
VERCEL = os.environ.get("VERCEL", "") == "1"
READ_ONLY = VERCEL or os.environ.get("FUND_MONITOR_READONLY", "0") == "1"
SCHEMA_PATH = DATA_DIR / "schema.sql"
SEED_PATH = DATA_DIR / "seed_v31.json"
SEED_NAV_PATH = DATA_DIR / "seed_v31_nav.json"
MANUAL_TEFAS_DIR = DATA_DIR / "manual" / "tefas"
LOG_FILE = LOG_DIR / "update.log"
ACCESS_LOG = LOG_DIR / "access.log"      # V3.3: proof that browser requests reach Flask

BRAND = "Turkey Fund Monitor"
BRAND_CN = "土耳其重点基金监测"

# --- time -----------------------------------------------------------------
# V3.1: display timestamps are Beijing time (UTC+8). Kept for the existing UI.
TIMEZONE = os.environ.get("FUND_MONITOR_TZ", "Asia/Shanghai")
# V2: all COLLECTION scheduling and news-day logic uses the market's own
# timezone (Europe/Istanbul). GitHub Actions cron is defined in UTC and must
# be offset against this zone (TRT = UTC+3, no DST since 2016).
COLLECT_TZ = os.environ.get("FUND_MONITOR_COLLECT_TZ", "Europe/Istanbul")
SCHEDULE_ENABLED = os.environ.get("FUND_MONITOR_SCHEDULE", "1") == "1"
# V3.4: check the official sources every 30 minutes. The check itself writes
# nothing unless the official site published a new valuation date, so a short
# interval cannot fabricate an update.
UPDATE_INTERVAL_MINUTES = int(os.environ.get("FUND_MONITOR_INTERVAL_MIN", "30"))
# Kept for backwards compatibility with older scripts / plists.
UPDATE_HOUR = int(os.environ.get("FUND_MONITOR_UPDATE_HOUR", "23"))
UPDATE_MINUTE = int(os.environ.get("FUND_MONITOR_UPDATE_MINUTE", "0"))

# --- web server -----------------------------------------------------------
# V3.6: bind to all interfaces so colleagues on the internal network can
# open the dashboard at http://<this-machine-LAN-IP>:8000/. The service is
# for INTERNAL USE ONLY; do not expose port 8000 to the public internet.
HOST = os.environ.get("FUND_MONITOR_HOST", "0.0.0.0")
# V3.3: the ONLY way to open the dashboard is through this local HTTP server.
# There is no file:// page with embedded data any more.
PORT = int(os.environ.get("FUND_MONITOR_PORT", os.environ.get("PORT", "8000")))
DEBUG = os.environ.get("FUND_MONITOR_DEBUG", "0") == "1"

# --- collection -----------------------------------------------------------
HTTP_TIMEOUT = 20
HTTP_RETRIES = 3
HTTP_BACKOFF = 2
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

TEFAS_DETAIL_URL = "https://www.tefas.gov.tr/tr/fon-detayli-analiz/{code}"
TEFAS_API_BASE = "https://www.tefas.gov.tr/api/DB/"
ROTA_FUND_URL = (
    "https://www.rotaportfoy.com.tr/en/fund-world/"
    "real-estate-investment-funds/raa/"
)
ROTA_NAV_API = "https://www.rotaportfoy.com.tr/api/Fon/GetFundDataByDatePeriod"
ATLAS_NAV_API = "https://www.atlasportfoy.com/fon-detay-data/"
# V3.3: the REAL endpoint behind Anatolia's price chart. The chart JS computes
# /tr/grafik/api/prices (404); the working route is /tr/fon/api/prices. It
# returns {"dates":[...],"prices":[...]} — 222 real unit-NAV points for NGC,
# versus only 22 points embedded as window.priceHistory in the page itself.
ANATOLIA_PRICES_API = "https://anatoliaportfoy.com.tr/tr/fon/api/prices"
ANATOLIA_FIRST_DATA_DATE = "2026-01-13"  # first_data_date from the official page

# Verified on 2026-12-01 by actually opening each official page.
MANAGER_URLS = {
    "RAA": {
        "manager": "Rota Portföy",
        "manager_url": "https://www.rotaportfoy.com.tr/",
        "fund_url": ROTA_FUND_URL,
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/RAA",
        # RAA is absent from the KAP fund list; this is the official KAP page
        # of its management company, verified HTTP 200 on 2026-12-01.
        "kap_url": "https://www.kap.org.tr/tr/sirket-bilgileri/ozet/5540-rota-portfoy-yonetimi-a-s",
        "official_name": "Rota Portföy Yönetimi A.Ş. Avrupa-Anadolu Gayrimenkul Yatırım Fonu",
        "display_name": "Rota RAA",
        "order": 1,
        "tefas_status": "TEFAS 官方 JSON API 已确认为权威数据来源（快照字段 + 真实历史净值）；管理公司官网仅补充资产配置",
        "nav_source": "TEFAS",
    },
    "NGC": {
        "manager": "Anatolia Portföy",
        "manager_url": "https://anatoliaportfoy.com.tr/",
        "fund_url": "https://anatoliaportfoy.com.tr/tr/fon/mg-harbour-gayrimenkul-yatirim-fonu",
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/NGC",
        # fundOid read from the official KAP fund list, same form as BRE / SSR.
        "kap_url": "https://www.kap.org.tr/tr/fon-bilgileri/ozet/4028328d998eebe80199947e5bfb0860",
        "official_name": "ANATOLIA GAYRİMENKUL VE GİRİŞİM SERMAYESİ PORTFÖY YÖNETİMİ A.Ş. MG HARBOUR GAYRİMENKUL YATIRIM FONU",
        "display_name": "MG 港湾",
        "order": 2,
        "tefas_status": "TEFAS 官方 JSON API 已确认为权威数据来源（快照字段 + 真实历史净值）；管理公司官网仅补充资产配置",
        "nav_source": "TEFAS",
    },
    "BRE": {
        "manager": "Atlas Portföy",
        "manager_url": "https://www.atlasportfoy.com/",
        "fund_url": "https://www.atlasportfoy.com/fondetay/bre-birinci-gayrimenkul-yatirim-fonu",
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/BRE",
        # Fund-specific KAP link is given verbatim on the Atlas BRE page.
        "kap_url": "https://www.kap.org.tr/tr/fon-bilgileri/ozet/4028328d8e21d0ec018e7a5fcdb97ac5",
        "official_name": "ATLAS PORTFÖY YÖNETİMİ A.Ş. POLAT BİRİNCİ PROJE GAYRİMENKUL YATIRIM FONU",
        "display_name": "帕莎",
        "order": 3,
        "tefas_status": "TEFAS 官方 JSON API 已确认为权威数据来源（快照字段 + 真实历史净值）；管理公司官网仅补充资产配置",
        "nav_source": "TEFAS",
    },
    "SSR": {
        "manager": "Astra Portföy",
        "manager_url": "https://astraportfoy.com/",
        "fund_url": "https://www.qinvestportfoy.com/kurucusu-oldugumuz-fonlar/",
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/SSR",
        "kap_url": "https://www.kap.org.tr/tr/fon-bilgileri/ozet/4028328c9e276fa9019e8daa5ba234ae",
        "official_name": "ASTRA PORTFÖY YÖNETİMİ A.Ş. STAG GİRİŞİM SERMAYESİ YATIRIM FONU",
        "display_name": "STAG（VC）",
        "order": 4,
        "tefas_status": "TEFAS 官方 JSON API 已确认为权威数据来源（快照字段 + 真实历史净值）；管理公司官网仅补充资产配置",
        "nav_source": "TEFAS",
    },
    "GF2": {
        "manager": "One Portföy",
        "manager_url": "",
        "fund_url": "",
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/GF2",
        # KAP fund page not verified for this fund; left empty rather than
        # guessing an identifier. TEFAS remains the authoritative official link.
        "kap_url": "",
        "official_name": "ONE PORTFÖY YÖNETİMİ A.Ş. İKİNCİ GAYRİMENKUL YATIRIM FONU",
        "display_name": "One GYF 2",
        "order": 5,
        "tefas_status": "TEFAS 官方 JSON API 为权威数据来源（快照字段 + 真实历史净值）；资产配置来自 dagilimSiraliGetirT",
        "nav_source": "TEFAS",
    },
    "YG7": {
        "manager": "24 Portföy",
        "manager_url": "",
        "fund_url": "",
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/YG7",
        # KAP fund page not verified for this fund; left empty rather than
        # guessing an identifier. TEFAS remains the authoritative official link.
        "kap_url": "",
        "official_name": "24 GAYRİMENKUL VE GİRİŞİM SERMAYESİ PORTFÖY YÖNETİMİ A.Ş. YEDİNCİ GAYRİMENKUL YATIRIM FONU",
        "display_name": "24 GYF 7",
        "order": 6,
        "tefas_status": "TEFAS 官方 JSON API 为权威数据来源（快照字段 + 真实历史净值）；资产配置来自 dagilimSiraliGetirT",
        "nav_source": "TEFAS",
    },
    "NH2": {
        "manager": "Neo Portföy",
        "manager_url": "",
        "fund_url": "",
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/NH2",
        # KAP fund page not verified for this fund; left empty rather than
        # guessing an identifier. TEFAS remains the authoritative official link.
        "kap_url": "",
        "official_name": "NEO PORTFÖY YÖNETİMİ A.Ş. CORNERSTONE GAYRİMENKUL YATIRIM FONU",
        "display_name": "Neo Cornerstone",
        "order": 7,
        "tefas_status": "TEFAS 官方 JSON API 为权威数据来源（快照字段 + 真实历史净值）；资产配置来自 dagilimSiraliGetirT",
        "nav_source": "TEFAS",
    },
    "FT1": {
        "manager": "FT Portföy",
        "manager_url": "",
        "fund_url": "",
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/FT1",
        # KAP fund page not verified for this fund; left empty rather than
        # guessing an identifier. TEFAS remains the authoritative official link.
        "kap_url": "",
        "official_name": "FT GAYRİMENKUL VE GİRİŞİM SERMAYESİ PORTFÖY YÖNETİMİ A.Ş. BİRİNCİ GAYRİMENKUL YATIRIM FONU",
        "display_name": "FT GYF 1",
        "order": 8,
        "tefas_status": "TEFAS 官方 JSON API 为权威数据来源（快照字段 + 真实历史净值）；资产配置来自 dagilimSiraliGetirT",
        "nav_source": "TEFAS",
    },
    "NUZ": {
        "manager": "FT Portföy",
        "manager_url": "",
        "fund_url": "",
        "tefas_url": "https://www.tefas.gov.tr/tr/fon-detayli-analiz/NUZ",
        # KAP fund page not verified for this fund; left empty rather than
        # guessing an identifier. TEFAS remains the authoritative official link.
        "kap_url": "",
        "official_name": "FT GAYRİMENKUL VE GİRİŞİM SERMAYESİ PORTFÖY YÖNETİMİ A.Ş. NUZ GAYRİMENKUL YATIRIM FONU",
        "display_name": "FT NUZ",
        "order": 9,
        "tefas_status": "TEFAS 官方 JSON API 为权威数据来源（快照字段 + 真实历史净值）；资产配置来自 dagilimSiraliGetirT",
        "nav_source": "TEFAS",
    },
}

# Canonical NAV provenance label. Collectors use an ASCII source name for
# parsing, but the database must store ONE spelling per fund, otherwise
# UNIQUE(fund_id, nav_date, source) silently allows two rows for the same
# valuation date.
NAV_SOURCE_LABELS = {code: cfg["manager"] for code, cfg in MANAGER_URLS.items()}

# V3.5: TEFAS's official JSON API now supplies genuine NAV history for all
# four funds, including SSR. This map is only the fallback shown if a future
# API outage leaves no data at all; it never invents a curve.
NAV_UNAVAILABLE_REASON = {
    "SSR": "TEFAS 官方接口本次未返回 SSR 的有效单位净值；"
           "管理公司官网（原 Astra，现 QInvest Portföy）亦无该基金详情页。"
           "未取得可验证数据时不绘图、不推算。",
}

# Data-quality thresholds
ALLOCATION_SUM_TOLERANCE = 1.0
VALUE_CONSISTENCY_TOLERANCE = 0.05
NAV_JUMP_THRESHOLD = 0.20
# V3.3: Atlas BRE's official `fiyat` array silently mixes two different
# calibers. Values before 2025-04-04 run 1000 -> 0.76 and are NOT unit NAV;
# from 2025-04-04 they match "Son Fiyat" and the published 1-year return.
# A >20% single-day jump while walking backwards marks the caliber break.
NAV_CALIBER_BREAK_THRESHOLD = 0.20

ASSET_COLORS = {
    "Private Sector Lease Certificates": "#1b3a6b",
    "Real Estate Investments": "#4a7bb5",
    "Investment Funds Participation Share": "#a6813f",
    "Investment Fund Participation Units": "#a6813f",
    "Exchange Traded Fund Participation Share": "#a6813f",
    "Deposit Account (Turkish Lira)": "#93a9c0",
}
FALLBACK_COLORS = ["#6e8b8b", "#7d6a9c", "#8c7a55", "#5b7f80"]

NUMERIC_FIELDS = [
    "last_price", "shares", "total_value", "investors", "market_share",
    "daily_return", "monthly_return", "ytd_return", "yearly_return",
]
TEXT_FIELDS = ["category_degree", "data_date"]
ALL_DATA_FIELDS = NUMERIC_FIELDS + TEXT_FIELDS + ["allocation"]

FIELD_LABELS = {
    "last_price": "Last Price (TL) / 单位净值",
    "shares": "Shares / 基金份额",
    "total_value": "Fund Total Value (TL) / 基金总规模",
    "investors": "Number of Investors / 投资者人数",
    "market_share": "Market Share (%) / 市场份额",
    "category_degree": "Last 1 Year Category Degree / 类别排名",
    "daily_return": "Daily Return (%) / 日收益率",
    "monthly_return": "Monthly Return (%) / 月收益率",
    "ytd_return": "YTD Return (%) / 年初至今收益率",
    "yearly_return": "Last 1 Year Return (%) / 近一年收益率",
    "data_date": "Data Date / 基金数据日期",
    "allocation": "Asset Allocation / 资产配置",
    "name": "Official Name / 正式登记名称",
    "display_name": "Display Name / 展示简称",
    "management_company": "Management Company / 管理公司",
    "code": "Fund Code / 基金代码",
    "display_order": "Display Order / 展示顺序",
}

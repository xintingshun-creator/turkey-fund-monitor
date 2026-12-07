"""One-command local start: python run.py

V3.3: this is the ONLY way to view Turkey Fund Monitor. There is no offline
HTML snapshot. The browser must talk to this Flask server over real HTTP;
Flask reads SQLite; SQLite is written only by the official-site collectors.

    python run.py
    open http://127.0.0.1:8000/

Override with FUND_MONITOR_HOST / FUND_MONITOR_PORT, or turn off the built-in
scheduler with FUND_MONITOR_SCHEDULE=0 (an OS-level launchd/cron job is better).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config as C                      # noqa: E402
from app.db import init_db, today_cn    # noqa: E402
from app.scheduler import DailyScheduler, next_run_time  # noqa: E402
from app.web import app                 # noqa: E402


def main():
    info = init_db()
    print("=" * 72)
    print(f"  {C.BRAND} · {C.BRAND_CN}  V3.7")
    print("=" * 72)
    display_host = "127.0.0.1" if C.HOST in ("0.0.0.0", "") else C.HOST
    print(f"  监控页      : http://{display_host}:{C.PORT}/")
    print(f"  数据管理    : http://{display_host}:{C.PORT}/admin")
    print(f"  健康检查    : http://{display_host}:{C.PORT}/api/health")
    if C.HOST == "0.0.0.0":
        print("  内网同事    : http://<本机局域网IP>:" + str(C.PORT) +
              "/  （仅限内部网络，勿暴露到公网）")
    print(f"  今日（北京）: {today_cn()}   (UTC+8)")
    print("-" * 72)
    print("  五层链路（全部在本地，无付费服务）")
    print("    1 前端页面    templates/ + static/   经真实 HTTP 请求 /api/*")
    print("    2 Python 后端 app/web.py (Flask)     只读数据库，不内嵌数据")
    print(f"    3 SQLite      {C.DB_PATH}")
    print("    4 官网采集    collectors/tefas_api.py   TEFAS 官方 JSON API（四支基金权威来源）")
    print("                  collectors/managers.py   管理公司官网（资产配置补充）")
    print("    5 定时任务    app/scheduler.py + scripts/install_scheduler.py")
    print("-" * 72)
    print(f"  数据库      : {'已创建' if info['created'] else '已存在'}（{info['funds']} 只基金）")
    print(f"  内置定时    : {'开启' if C.SCHEDULE_ENABLED else '关闭'}，"
          f"每 {C.UPDATE_INTERVAL_MINUTES} 分钟检查一次官网 {C.TIMEZONE}")
    if C.SCHEDULE_ENABLED:
        print(f"  下次更新    : {next_run_time().strftime('%Y-%m-%d %H:%M %Z')}")
    print("  手动采集    : python scripts/update_once.py")
    print("  数据库验收  : python scripts/verify_collection.py")
    print("  官网核对    : python scripts/reconcile.py")
    print("  访问日志    : logs/access.log  （浏览器请求到达后端的证据）")
    print("=" * 72)
    DailyScheduler().start()
    app.run(host=C.HOST, port=C.PORT, debug=C.DEBUG,
            threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()

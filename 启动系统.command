#!/bin/bash
# 双击启动 Turkey Fund Monitor V3.4 的本地 Python 后端。
# V3.4：没有离线 HTML 快照，页面只能通过 http://127.0.0.1:8000/ 访问。
set -e

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$SELF_DIR/run.py" ]; then
  PROJ="$SELF_DIR"
else
  PROJ="$SELF_DIR"
fi
cd "$PROJ" || { echo "找不到项目目录：$PROJ"; exit 1; }

PORT="${FUND_MONITOR_PORT:-8000}"
URL="http://127.0.0.1:$PORT/"

open_browser() {
  [ "${FUND_MONITOR_NO_OPEN:-0}" = "1" ] && return 0
  if command -v open >/dev/null 2>&1; then
    open "$URL"
    open "${URL}admin"
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL"
    xdg-open "${URL}admin"
  fi
}

if curl -s -o /dev/null --max-time 2 "$URL/api/health"; then
  echo "服务已在运行：$URL"
  open_browser
  echo "此窗口可以直接关闭。"
  exit 0
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "首次运行：创建本地 Python 环境…"
  python3 -m venv .venv
fi
PY=".venv/bin/python"

echo "检查并安装依赖（只需首次较久）…"
"$PY" -m pip install -q --disable-pip-version-check -r requirements.txt

# First run only: prepare the editable data workbook and the editable DESIGN
# file. Existing user edits are never overwritten on later restarts.
if [ ! -f "$HOME/Desktop/基金数据_可编辑.xlsx" ]; then
  "$PY" scripts/make_editable_workbook.py || true
fi
"$PY" scripts/design.py init || true

( sleep 2; open_browser ) &
echo ""
echo "  Turkey Fund Monitor V3.4 已启动 · 北京时间 UTC+8"
echo "  监控页      : $URL"
echo "  数据管理    : ${URL}admin"
echo "  健康检查    : ${URL}api/health"
echo "  手动采集    : python scripts/update_once.py"
echo "  官网核对    : python scripts/reconcile.py"
echo "  数据库验收  : python scripts/verify_collection.py"
echo "  改页面设计  : 桌面「页面设计_可编辑.css」→ 双击「应用我的页面设计.command」"
echo "  每30分钟巡检: 已内置（服务常驻即生效）"
echo ""
echo "  注意：本系统没有离线数据页。关闭服务后页面将无法打开，不会显示旧数据。"
echo "  关闭此窗口或按 Ctrl+C 即可停止服务"
echo ""
exec "$PY" run.py

#!/bin/bash
# 双击安装 macOS 系统级每日采集任务（不依赖网页服务是否打开）。
set -e

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$SELF_DIR/run.py" ]; then
  PROJ="$SELF_DIR"
else
  PROJ="$SELF_DIR"
fi
cd "$PROJ" || { echo "找不到项目目录：$PROJ"; exit 1; }

if [ ! -x ".venv/bin/python" ]; then
  echo "首次运行：创建本地 Python 环境并安装依赖…"
  python3 -m venv .venv
  .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
fi
PY=".venv/bin/python"

echo "安装每日 23:00（北京时间）自动采集任务…"
"$PY" scripts/install_scheduler.py
echo ""
echo "立即触发一次系统级任务，用于验证定时任务确实会执行…"
"$PY" scripts/install_scheduler.py --run-now
echo ""
echo "稍等几秒后可用以下命令查看结果："
echo "  $PY scripts/verify_collection.py"
echo "  $PY scripts/install_scheduler.py --status"
echo ""
echo "卸载命令：$PY scripts/install_scheduler.py --uninstall"
echo "此窗口可以直接关闭。"

#!/bin/bash
# Double-click: apply the CSS you edited on the Desktop to the live pages.
# V3.3: there is no offline HTML snapshot. Pages are served by the Python
# backend only; refresh the browser to see the new design.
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

echo "读取桌面「页面设计_可编辑.css」并同步到项目…"
"$PY" scripts/design.py apply
echo ""
echo "完成：请刷新浏览器 http://127.0.0.1:8000/ 查看新设计。"
echo "若尚未启动服务，请先双击「启动基金监控系统.command」。"
echo "此窗口可以直接关闭。"

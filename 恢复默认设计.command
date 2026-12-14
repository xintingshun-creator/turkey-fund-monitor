#!/bin/bash
# Double-click: restore the shipped default page design and rebuild everything.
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

echo "恢复默认页面设计…"
"$PY" scripts/design.py reset
echo ""
echo "完成：桌面「页面设计_可编辑.css」与项目样式都已恢复默认，刷新浏览器即可生效。"
echo "此窗口可以直接关闭。"

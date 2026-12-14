#!/bin/bash
# Double-click after editing 基金数据_可编辑.xlsx to push your changes in.
set -e

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$SELF_DIR/run.py" ]; then
  PROJ="$SELF_DIR"
else
  PROJ="$SELF_DIR"
fi
cd "$PROJ" || { echo "找不到项目目录：$PROJ"; exit 1; }

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

echo "正在导入桌面「基金数据_可编辑.xlsx」的修改…"
echo ""
"$PY" scripts/import_desktop_excel.py || true
echo ""
echo "—— 按回车键关闭此窗口 ——"
read -r _

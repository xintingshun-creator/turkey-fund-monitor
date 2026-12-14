#!/bin/bash
# 让 Turkey Fund Monitor 的本地服务由 macOS 自己托管：开机自启、崩溃自动重启、
# 不再依赖 WorkBuddy 会话或任何终端窗口。只需双击运行这一次。
set -e

PLIST="$HOME/Library/LaunchAgents/com.turkeyfundmonitor.web.plist"
LABEL="com.turkeyfundmonitor.web"
PROJ="$SELF_DIR"

echo "================================================================"
echo " Turkey Fund Monitor · 设置服务常驻（开机自启 / 崩溃自动重启）"
echo "================================================================"
echo ""

if [ ! -f "$PLIST" ]; then
  echo "❌ 找不到配置文件：$PLIST"
  echo "   请先让阿澈重新生成，或检查项目是否还在 $PROJ"
  read -r -p "按回车关闭…" _
  exit 1
fi

if [ ! -x "$PROJ/.venv/bin/python" ]; then
  echo "❌ 找不到项目运行环境：$PROJ/.venv/bin/python"
  read -r -p "按回车关闭…" _
  exit 1
fi

echo "1) 移除可能存在的旧注册…"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true

# 若 8000 已被一个非 launchd 托管的临时进程占用（例如 WorkBuddy 会话里
# 临时启动的服务），先释放端口，否则 launchd 服务会因端口冲突反复重启。
OLD_PID="$(lsof -ti tcp:8000 -sTCP:LISTEN 2>/dev/null | head -1 || true)"
if [ -n "$OLD_PID" ]; then
  echo "   检测到端口 8000 上的临时服务 (PID $OLD_PID)，先停止它…"
  kill "$OLD_PID" 2>/dev/null || true
  sleep 2
fi

echo "2) 注册到当前登录会话…"
if ! launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>&1; then
  echo ""
  echo "⚠️  bootstrap 失败，改用旧接口 load -w…"
  launchctl load -w "$PLIST" 2>&1 || true
fi

echo "3) 等待服务启动…"
for i in $(seq 1 20); do
  if curl -s -o /dev/null --max-time 2 "http://127.0.0.1:8000/api/health"; then
    break
  fi
  sleep 1
done

echo ""
if curl -s -o /dev/null --max-time 3 "http://127.0.0.1:8000/api/health"; then
  echo "✅ 成功：服务已常驻，以后开机自动运行，关闭终端也不影响。"
  echo "   现在打开：http://127.0.0.1:8000/"
  command -v open >/dev/null 2>&1 && open "http://127.0.0.1:8000/"
else
  echo "❌ 服务仍未启动。请查看日志："
  echo "   $PROJ/logs/launchd-web.err.log"
  echo ""
  echo "   也可以先双击桌面「启动基金监控系统.command」并保留终端窗口。"
fi

echo ""
echo "如需取消自启：launchctl bootout gui/$(id -u)/$LABEL"
echo ""
read -r -p "按回车关闭此窗口…" _

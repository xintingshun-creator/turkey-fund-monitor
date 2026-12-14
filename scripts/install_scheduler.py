"""Install / remove the macOS OS-level collection job (launchd).

V3.4: the official sources are checked every 30 minutes (StartInterval 1800).
The built-in interval scheduler in app/scheduler.py already does this while
`run.py` is alive, so use ONE of the two — enabling both makes every check run
twice. This launchd job is the option for "collect even when the web server is
closed".

    python scripts/install_scheduler.py              # install & load
    python scripts/install_scheduler.py --status
    python scripts/install_scheduler.py --uninstall
    python scripts/install_scheduler.py --run-now    # fire the OS job once

On Linux/Windows use cron / Task Scheduler with the same command:
    <python> scripts/update_once.py
"""
from __future__ import annotations

import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL = "com.turkeyfundmonitor.daily"
PLIST = Path.home() / "Library" / "LaunchAgents" / (LABEL + ".plist")
# Keep the venv launcher path (do NOT resolve the symlink): resolving it drops
# the virtualenv context and silently loses Flask / openpyxl on some machines.
PY = Path(sys.executable).absolute()
SCRIPT = ROOT / "scripts" / "update_once.py"
OUT = ROOT / "logs" / "launchd.out.log"
ERR = ROOT / "logs" / "launchd.err.log"


def build_plist() -> dict:
    (ROOT / "logs").mkdir(parents=True, exist_ok=True)
    return {
        "Label": LABEL,
        "ProgramArguments": [str(PY), str(SCRIPT)],
        "WorkingDirectory": str(ROOT),
        "StartInterval": 1800,
        "StandardOutPath": str(OUT),
        "StandardErrorPath": str(ERR),
        "RunAtLoad": False,
        "KeepAlive": False,
        "ProcessType": "Background",
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
    }


def launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def install():
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with PLIST.open("wb") as fh:
        plistlib.dump(build_plist(), fh)
    r = launchctl("load", "-w", str(PLIST))
    print(f"written : {PLIST}")
    print(f"program : {PY} {SCRIPT}")
    print("schedule: 每 30 分钟检查一次官网（Asia/Shanghai / UTC+8）")
    print(f"logs    : {OUT} / {ERR}")
    if r.returncode:
        print(f"launchctl load: {r.stderr.strip() or r.stdout.strip()}")
    s = launchctl("list", LABEL)
    loaded = s.returncode == 0
    # `launchctl load` can exit 0 while the job is still not registered (common
    # in sandboxed / non-GUI sessions). Never report success without checking.
    print(f"status  : {'已加载' if loaded else '未加载（launchctl 未注册该任务）'}")
    if not loaded:
        print("提示    : 请在普通「终端」中双击 安装每日自动更新.command，"
              "或手动执行 launchctl bootstrap gui/$(id -u) " + str(PLIST))
        print("          未加载时每日任务不会自动执行；仍可用 "
              "python scripts/update_once.py 手动更新，或保持 run.py 运行使用内置定时器。")
    return 0 if loaded else 2


def status():
    if not PLIST.exists():
        print(f"未安装：{PLIST}")
        return 1
    s = launchctl("list", LABEL)
    print(f"plist   : {PLIST}")
    print(f"job     : {'已加载' if s.returncode == 0 else '未加载（可执行 launchctl load -w）'}")
    if s.returncode == 0:
        print(s.stdout.strip())
    if OUT.exists():
        print(f"最近输出日志（末尾 5 行）：\n" +
              "\n".join(OUT.read_text(encoding="utf-8", errors="replace").splitlines()[-5:]))
    return 0


def uninstall():
    if PLIST.exists():
        launchctl("unload", "-w", str(PLIST))
        PLIST.unlink()
        print(f"removed : {PLIST}")
    else:
        print("未安装，无需卸载")
    return 0


def run_now():
    if not PLIST.exists():
        print("请先安装：python scripts/install_scheduler.py")
        return 1
    if launchctl("list", LABEL).returncode != 0:
        print("任务未注册，无法通过 launchctl 触发；"
              "可直接运行 python scripts/update_once.py 验证同一采集程序。")
        return 2
    r = launchctl("start", LABEL)
    print(f"launchctl start: {'OK' if r.returncode == 0 else r.stderr.strip()}")
    return r.returncode


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--uninstall":
        return uninstall()
    if arg == "--status":
        return status()
    if arg == "--run-now":
        return run_now()
    return install()


if __name__ == "__main__":
    sys.exit(main())

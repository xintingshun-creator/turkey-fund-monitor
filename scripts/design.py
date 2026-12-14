"""Design tools — let the user edit the LOOK of the pages, not the data.

    python scripts/design.py init     create the Desktop editable CSS (first run)
    python scripts/design.py apply    Desktop CSS -> project (refresh browser)
    python scripts/design.py reset    restore the shipped default design

The editable file is `页面设计_可编辑.css` on the Desktop. The project loads
`static/css/custom.css` after `app.css`, so any rule there wins. Data lives in
SQLite and is never touched by any of these commands.

V3.3: there is NO offline HTML snapshot any more. Design changes apply to the
pages served by the Python backend only; refresh the browser to see them.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DESKTOP = Path.home() / "Desktop" / "页面设计_可编辑.css"
CUSTOM = ROOT / "static" / "css" / "custom.css"
DEFAULT = ROOT / "static" / "css" / "custom.default.css"


def _ensure_default():
    """Keep a pristine copy of the shipped design for the reset command."""
    if not DEFAULT.exists() and CUSTOM.exists():
        shutil.copyfile(CUSTOM, DEFAULT)


def init():
    _ensure_default()
    if not DESKTOP.exists():
        shutil.copyfile(DEFAULT if DEFAULT.exists() else CUSTOM, DESKTOP)
        print(f"created: {DESKTOP}")
    else:
        print(f"exists : {DESKTOP} (left untouched)")


def apply():
    _ensure_default()
    if not DESKTOP.exists():
        init()
    text = DESKTOP.read_text(encoding="utf-8")
    if not text.strip():
        raise SystemExit("页面设计_可编辑.css 是空的；请填入 CSS 规则或使用「恢复默认设计」。")
    if "/*" in text and text.count("/*") != text.count("*/"):
        raise SystemExit("CSS 注释没有成对闭合（/* 与 */ 数量不一致），已停止应用，原设计未改动。")
    CUSTOM.write_text(text, encoding="utf-8")
    print(f"applied : {DESKTOP} -> {CUSTOM}")
    print("完成：请刷新浏览器（Cmd+Shift+R）查看新设计；数据仍由 Python 后端从 SQLite 读取。")


def reset():
    _ensure_default()
    src = DEFAULT if DEFAULT.exists() else CUSTOM
    shutil.copyfile(src, CUSTOM)
    shutil.copyfile(src, DESKTOP)
    print(f"restored: {CUSTOM}")
    print(f"restored: {DESKTOP}")
    print("完成：已恢复默认设计；刷新浏览器即可生效。")


def main():
    action = (sys.argv[1] if len(sys.argv) > 1 else "init").lower()
    if action == "init":
        init()
    elif action == "apply":
        apply()
    elif action == "reset":
        reset()
    else:
        raise SystemExit("用法: python scripts/design.py init | apply | reset")


if __name__ == "__main__":
    main()

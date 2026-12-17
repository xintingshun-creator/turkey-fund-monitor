#!/usr/bin/env python3
"""Turkey Fund Monitor V3.3 — end-to-end acceptance over real HTTP.

Starts nothing. It requires `python run.py` to be running, then proves that
the browser-facing API really reaches Flask / SQLite and that every historical
NAV point is traceable to an official source. Uses only the standard library.

    .venv/bin/python scripts/verify_e2e.py
    .venv/bin/python scripts/verify_e2e.py --url http://127.0.0.1:8000 --json
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402

CODES = ("RAA", "NGC", "BRE", "SSR")
PERIODS = ("1m", "3m", "1y")
RETURN_KEYS = ("daily_return", "monthly_return", "ytd_return", "yearly_return")


def get(base: str, path: str) -> dict:
    with urllib.request.urlopen(base + path, timeout=10) as r:
        if r.status != 200:
            raise RuntimeError(f"{path} -> HTTP {r.status}")
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=f"http://127.0.0.1:{C.PORT}")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()
    base = args.url.rstrip("/")

    checks: list[tuple[str, bool, str]] = []
    detail_rows: dict[str, dict] = {}

    def check(name: str, passed: bool, note: str = "") -> None:
        checks.append((name, bool(passed), note))

    try:
        health = get(base, "/api/health")
    except (urllib.error.URLError, OSError) as e:
        print(f"无法连接后端 {base}：{e}")
        print("请先在项目目录执行：python run.py （或双击「启动基金监控系统.command」）")
        return 2

    h = health.get("data", health)
    check("后端 /api/health 可达", health.get("ok") is True, h.get("service", ""))
    check("无离线数据快照", h.get("offline_snapshot") is False)
    check("HTML/JS 无预置数据", h.get("embedded_data") is False)
    check("SQLite 数据库存在", h.get("database_exists") is True, str(h.get("database")))
    check("五层链路均已声明", set(h.get("layers", {})) ==
          {"frontend", "backend", "database", "collectors", "scheduler"})

    ov = get(base, "/api/overview")
    funds = ov.get("funds", [])
    check("总览返回 4 只基金", len(funds) == 4, ",".join(f["code"] for f in funds))
    check("基金顺序 RAA/NGC/BRE/SSR",
          [f["code"] for f in funds] == list(CODES))
    check("总览日期为北京时间 UTC+8", ov.get("timezone") == "Asia/Shanghai",
          str(ov.get("today")))

    for code in CODES:
        d = get(base, f"/api/funds/{code}")
        check(f"{code} 详情从数据库返回", d.get("ok") is True and bool(d.get("fund")))
        f = d["fund"]
        detail_rows[code] = {
            "data_date": f.get("data_date"), "source": f.get("source"),
            "nav_count": f.get("nav_count"),
            "returns": {k: f.get("returns", {}).get(k) for k in RETURN_KEYS},
            "allocation_items": len(f.get("allocation", [])),
            "official_sources": len(f.get("official_sources", [])),
            "field_meta_items": len(f.get("field_meta", {})),
        }
        check(f"{code} 逐字段溯源已记录", len(f.get("field_meta", {})) > 0)
        check(f"{code} 三个官方入口", len(f.get("official_sources", [])) == 3)

    for code in CODES:
        for period in PERIODS:
            n = get(base, f"/api/nav/{code}?period={period}")["nav"]
            pts = n.get("points", [])
            integ = n.get("integrity", {})
            # V3.5: all four funds now have genuine TEFAS unit-NAV history,
            # including SSR. No fund is expected to be empty any more.
            ok = (len(pts) > 0
                  and all(p.get("date") and p.get("value") is not None
                          and p.get("source") for p in pts)
                  and integ.get("duplicate_dates") == 0
                  and integ.get("interpolated") == 0
                  and integ.get("official_only") is True)
            note = (f"{len(pts)} 点 · 来源 {','.join(n.get('sources') or [])} · "
                    f"最新 {n.get('latest')} = {n.get('latest_value')}")
            check(f"{code}/{period} 真实历史净值可追溯", ok, note)

    st = get(base, "/api/status")["status"]
    check("系统更新时间只在真实写入后推进",
          st.get("clock_is_real_write") is True, str(st.get("status_label")))

    # No stale values from an offline snapshot may appear anywhere in the page.
    with urllib.request.urlopen(base + "/", timeout=10) as r:
        html = r.read().decode("utf-8")
    check("首页 HTML 不含预置基金数值", "__SNAP__" not in html
          and "36.712839" not in html and "1213.293058" not in html)
    check("首页 HTML 不覆盖 window.fetch", "window.fetch =" not in html)

    # --- V3.4 CBRT USD/TRY -------------------------------------------------
    fx = get(base, "/api/fx?period=1y").get("fx", {})
    fx_latest = fx.get("latest") or {}
    fx_pts = fx.get("points", [])
    check("汇率来自 CBRT 且可用", fx.get("available") is True
          and (fx_latest.get("source") or "").upper() == "CBRT",
          str(fx_latest.get("date")))
    check("汇率口径为 Döviz Alış / ForexBuying", "ForexBuying" in (fx.get("caliber") or ""),
          fx.get("caliber", ""))
    check("汇率序列无重复/无非正值", len(fx_pts) == len({p["date"] for p in fx_pts})
          and all(float(p["rate"]) > 0 for p in fx_pts), f"{len(fx_pts)} 点")
    check("汇率日期为官方公报日（非北京时间）", bool(fx_latest.get("date"))
          and fx_latest["date"] <= ov.get("today", "9999"))

    if args.json:
        print(json.dumps({
            "base": base, "health": h, "overview_today": ov.get("today"),
            "funds": detail_rows, "status": st,
            "checks": [{"name": n, "pass": p, "note": x} for n, p, x in checks],
            "passed": sum(1 for _, p, _ in checks if p), "total": len(checks),
        }, ensure_ascii=False, indent=2))
    else:
        print("=" * 100)
        print(" Turkey Fund Monitor V3.4 · 端到端验收（真实 HTTP → Flask → SQLite）")
        print("=" * 100)
        print(f" 服务: {base}   北京时间: {ov.get('today')}   数据库: {h.get('database')}")
        print("-" * 100)
        for name, passed, note in checks:
            print(f" {'PASS' if passed else 'FAIL'}  {name:<42} {note}")
        print("-" * 100)
        print(" 官网历史净值核对（数据库 unit_nav 口径）：")
        for code in CODES:
            print(f"   {code}: nav_count={detail_rows[code]['nav_count']} "
                  f"数据日期={detail_rows[code]['data_date']} "
                  f"来源={detail_rows[code]['source']}")
        passed = sum(1 for _, p, _ in checks if p)
        print("-" * 100)
        print(f" 结果：{passed}/{len(checks)} 项通过"
              + ("  → 全部通过" if passed == len(checks) else "  → 存在失败项"))
    return 0 if all(p for _, p, _ in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())

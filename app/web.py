"""Flask application: monitoring API + Data Management API."""
from __future__ import annotations

import io
import json
import threading
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import Flask, Response, g, jsonify, render_template, request, send_file

import config as C
from app import store, transfer
from app.db import db, utcnow_iso
from app.scheduler import next_run_time
from collectors.runner import api_status_report, run_update

app = Flask(__name__, static_folder=str(C.STATIC_DIR),
            template_folder=str(C.TEMPLATE_DIR))
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
_update_lock = threading.Lock()


# ------------------------------------------------- V3.3 access evidence -----
@app.before_request
def _mark_request():
    g._t0 = time.perf_counter()
    # Vercel runs read-only: the filesystem cannot be written and the committed
    # SQLite file is opened immutable. Refuse every mutating request with a
    # clear 405 instead of letting it crash on a read-only DB. OPTIONS is kept
    # for CORS preflight; data updates happen in GitHub Actions, not here.
    if C.READ_ONLY and request.method not in ("GET", "HEAD", "OPTIONS"):
        return jsonify({
            "ok": False,
            "error": "read_only_deployment",
            "message": "线上为只读展示环境；数据由云端定时任务自动更新。",
        }), 405


@app.after_request
def _log_request(response):
    """Every real browser request is appended to logs/access.log.

    This is the verifiable proof that the front end talks to Flask over HTTP
    instead of reading an embedded snapshot. It records the User-Agent so a
    headless-Chrome load can be distinguished from a curl probe.
    """
    try:
        elapsed = (time.perf_counter() - getattr(g, "_t0", time.perf_counter())) * 1000
        C.LOG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(ZoneInfo(C.TIMEZONE)).isoformat(timespec="milliseconds")
        ua = (request.headers.get("User-Agent") or "-")[:90].replace("\n", " ")
        with C.ACCESS_LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {request.remote_addr} {request.method} "
                     f"{request.full_path.rstrip('?')} {response.status_code} "
                     f"{elapsed:.1f}ms UA={ua}\n")
    except Exception:                                  # noqa: BLE001
        pass                                           # logging must never break a page
    # V3.6: allow the standalone desktop/lan HTML portal (opened via file://)
    # to read the SAME live API. No data is embedded in that file; every
    # figure is fetched at open time from this server.
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response


def ok(payload):
    return jsonify({"ok": True, **payload})


def fail(exc, code=400):
    return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), code


# ------------------------------------------------------------- pages -----
@app.get("/")
def page_brand():
    """Quiet Botanical brand entrance; the fund monitor now lives at /monitor."""
    return render_template("brand.html")


@app.get("/monitor")
def page_index():
    """Market Overview — brand mark, FX, weekly brief and the Fund Universe entry."""
    return render_template("index.html")


@app.get("/funds")
def page_funds():
    """Fund Universe — all monitored funds in one independent grid.
    Shares index.html/app.js with /monitor; the JS picks the view by path."""
    return render_template("index.html")


@app.get("/admin")
def page_admin():
    return render_template("admin.html")


# ------------------------------------------------- news test (read-only) -----
# Independent test surface. It reads a JSON file produced by
# scripts/news_collect_test.py and never touches the fund database, the
# scheduled pipeline or any existing page.
NEWS_TEST_PATH = C.DATA_DIR / "news_test.json"


def _load_news_test() -> dict:
    empty = {"state": "not_run", "generated_at": None, "stats": {},
             "sources": [], "items": []}
    try:
        data = json.loads(NEWS_TEST_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return empty
    except (OSError, ValueError) as exc:
        return {**empty, "state": "error", "error": f"{type(exc).__name__}: {exc}"}
    data.setdefault("sources", [])
    data.setdefault("items", [])
    data.setdefault("stats", {})
    return data


@app.get("/news-test")
def page_news_test():
    return render_template("news_test.html", news=_load_news_test())


@app.get("/api/news/test")
def api_news_test():
    return jsonify(_load_news_test())


@app.get("/api/news/brief")
def api_news_brief():
    """Daily 4-item brief, read from the persisted news database.

    V2: news is collected by the scheduler into SQLite (see
    collectors/news_store.py). Every item carries the ORIGINAL publication
    date, the media source and its real link. The response also exposes the
    last collection time and state so the UI can tell fresh data from stale.
    No collection happens here — this endpoint is strictly read-only.
    """
    limit = max(1, min(int(request.args.get("limit", 4)), 12))
    from collectors.news_store import load_brief
    data = load_brief(limit)
    return ok({
        "available": data["available"],
        "items": [{
            "title": i["title"],
            "source": i["source"],
            "date": i["date"],              # original source publication date
            "link": i["link"],
            "category": i["category"],
            "importance": i["importance"],
            "fetched_at": i["fetched_at"],  # when WE collected it (UTC)
        } for i in data["items"]],
        "total": len(data["items"]),
        "last_collected_at": data["last_collected_at"],
        "last_state": data["last_state"],
        "source_count": data["source_count"],
        "timezone": "Asia/Shanghai",
    })


# --------------------------------------------------------- monitoring -----
@app.get("/api/health")
def api_health():
    """Proof of the five-layer wiring, read straight from SQLite."""
    with db() as con:
        s = store.system_status(con)
        modules = store.module_status(con)
        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("funds", "snapshots", "nav_history", "field_meta",
                            "update_runs", "fund_collection_status", "fx_rates",
                            "news_items", "news_runs", "history_archive",
                            "field_meta_history", "collection_events")}
    return ok({
        "service": C.BRAND + " V4.3",
        "checked_at": datetime.now(ZoneInfo(C.TIMEZONE)).isoformat(timespec="seconds"),
        "timezone": C.TIMEZONE,
        "database": str(C.DB_PATH),
        "database_exists": C.DB_PATH.exists(),
        "access_log": str(C.ACCESS_LOG),
        "layers": {
            "frontend": "templates/ + static/ served by Flask; fetch('/api/*') only",
            "backend": "app/web.py (Flask, 127.0.0.1)",
            "database": "SQLite, read-only from the API",
            "collectors": "collectors/managers.py — four official management sites",
            "scheduler": "app/scheduler.py + scripts/install_scheduler.py",
        },
        "offline_snapshot": False,
        "embedded_data": False,
        "counts": counts,
        "status": s,
        "modules": modules,
    })


@app.get("/api/overview")
def api_overview():
    return ok(store.overview())


@app.get("/api/funds/<code>")
def api_fund(code):
    data = store.detail(code)
    return ok({"fund": data}) if data else (jsonify({"ok": False, "error": "未知基金"}), 404)


@app.get("/api/nav/<code>")
def api_nav(code):
    data = store.nav_series(code, request.args.get("period", "1y"))
    return ok({"nav": data}) if data else (jsonify({"ok": False, "error": "未知基金"}), 404)


@app.get("/api/fx")
def api_fx():
    """CBRT official USD/TRY buying rate (ForexBuying) — value + history."""
    return ok({"fx": store.fx_series(request.args.get("period", "1m"))})


@app.post("/api/fx/refresh")
def api_fx_refresh():
    from collectors import fx as fx_collector
    try:
        return ok({"result": fx_collector.update(days_back=30)})
    except Exception as exc:                        # noqa: BLE001
        return fail(exc, 500)


@app.get("/api/status")
def api_status():
    with db() as con:
        s = store.system_status(con)
        modules = store.module_status(con)
        s["next_run"] = next_run_time().isoformat()
        s["schedule_enabled"] = C.SCHEDULE_ENABLED
        s["timezone"] = C.TIMEZONE
    return ok({"status": s, "modules": modules})


@app.get("/api/sources")
def api_sources():
    """Technical availability report (not shown on the monitoring pages)."""
    return ok({"report": api_status_report()})


# -------------------------------------------------------------- admin -----
@app.get("/api/admin/state")
def api_admin_state():
    return ok({"state": store.admin_state()})


@app.put("/api/admin/fields")
def api_set_field():
    body = request.get_json(force=True) or {}
    try:
        store.set_manual_field(body["code"], body["field"], body.get("value"),
                               bool(body.get("lock", True)))
        return ok({"state": store.admin_state()})
    except Exception as exc:                        # noqa: BLE001
        return fail(exc)


@app.put("/api/admin/allocation")
def api_set_allocation():
    body = request.get_json(force=True) or {}
    try:
        store.set_manual_field(body["code"], "allocation", body.get("rows", []),
                               bool(body.get("lock", True)))
        return ok({"state": store.admin_state()})
    except Exception as exc:                        # noqa: BLE001
        return fail(exc)


@app.put("/api/admin/locks")
def api_set_lock():
    body = request.get_json(force=True) or {}
    try:
        store.set_lock(body["code"], body["field"], bool(body["locked"]))
        return ok({"state": store.admin_state()})
    except Exception as exc:                        # noqa: BLE001
        return fail(exc)


@app.get("/api/admin/history")
def api_history():
    """Full archive query: filters + explicit totals + optional full dump.

    Params: code, field, date_from, date_to, source, record_type, status,
    page, page_size (0 = all), all=1, order=desc|asc, limit (legacy alias),
    exclude_recheck=1.
    """
    a = request.args
    try:
        all_rows = a.get("all") in ("1", "true", "yes")
        ps = a.get("page_size")
        page_size = int(ps) if ps not in (None, "") else None
        limit = int(a.get("limit", 0) or 0)
        data = store.history(
            code=a.get("code") or None,
            codes=a.get("codes") or a.getlist("code") or None,
            limit=limit or 300,
            field=a.get("field") or None,
            date_from=a.get("date_from") or None,
            date_to=a.get("date_to") or None,
            source=a.get("source") or None,
            record_type=a.get("record_type") or None,
            status=a.get("status") or None,
            page=int(a.get("page", 1) or 1),
            page_size=page_size,
            order=a.get("order") or "desc",
            all_rows=all_rows,
            exclude_recheck=a.get("exclude_recheck") in ("1", "true", "yes"),
        )
        return ok({"history": data})
    except Exception as exc:                        # noqa: BLE001
        return fail(exc, 400)


@app.get("/api/admin/history/records")
def api_history_records():
    """Direct history table: multi-fund, data type, date range, sort, page.

    Params: codes (RAA,NGC or repeated code), data_type (snapshots|nav|size|
    returns|investors), date_from, date_to, order=desc|asc, sort=date|fund,
    page, page_size (0 = all), source.
    """
    a = request.args
    try:
        codes = a.get("codes") or a.getlist("code") or None
        ps = a.get("page_size")
        page_size = int(ps) if ps not in (None, "") else 50
        data = store.history_records(
            codes=codes,
            data_type=a.get("data_type") or a.get("dataset") or "snapshots",
            date_from=a.get("date_from") or None,
            date_to=a.get("date_to") or None,
            order=a.get("order") or "desc",
            sort=a.get("sort") or "date",
            page=int(a.get("page", 1) or 1),
            page_size=page_size,
            source=a.get("source") or None,
        )
        return ok({"records": data})
    except Exception as exc:                        # noqa: BLE001
        return fail(exc, 400)


@app.get("/api/admin/runs")
def api_runs():
    with db() as con:
        runs = store.recent_runs(int(request.args.get("limit", 20)))
        status = store.system_status(con)
    return ok({"runs": runs, "running": _update_lock.locked(),
               "status": status["status"]})


@app.post("/api/admin/update")
def api_update():
    if not _update_lock.acquire(blocking=False):
        return ok({"started": False, "message": "已有更新任务正在运行"})
    sync = request.args.get("sync") == "1"

    def work():
        try:
            run_update("api")
        except Exception as exc:                    # noqa: BLE001
            from collectors.base import log_line
            log_line(f"update task raised {type(exc).__name__}: {exc}")
        finally:
            _update_lock.release()

    if sync:
        work()
    else:
        threading.Thread(target=work, name="manual-update", daemon=True).start()
    return ok({"started": True, "sync": sync})


@app.post("/api/admin/import")
def api_import():
    try:
        upload = request.files.get("file")
        if not upload:
            raise ValueError("未收到文件")
        result = transfer.import_file(upload.filename, upload.read(),
                                      request.form.get("dataset", "auto"))
        return ok({"result": result})
    except Exception as exc:                        # noqa: BLE001
        return fail(exc)


@app.get("/api/admin/export")
def api_export():
    """Export complete history: 8-sheet Excel, CSV dataset or ZIP of all CSVs.

    Optional filters (code, field, date_from, date_to, source, record_type,
    status) narrow the export; without filters EVERYTHING is exported. Nothing
    is paginated or truncated.
    """
    fmt = (request.args.get("format") or "csv").lower()
    dataset = request.args.get("dataset", "current")
    datasets = request.args.get("datasets")
    filters = {k: request.args.get(k) or None for k in
               ("code", "codes", "field", "date_from", "date_to", "source",
                "record_type", "status")}
    if request.args.get("code"):
        filters["codes"] = ",".join(request.args.getlist("code"))
    stamp = utcnow_iso()[:10]
    tag = "selected" if datasets else "all"
    try:
        if fmt in ("xlsx", "excel"):
            payload = transfer.export_xlsx(filters, datasets)
            return send_file(io.BytesIO(payload), as_attachment=True,
                             download_name=f"fund-monitor-data-{stamp}.xlsx",
                             mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if fmt in ("zip", "all"):
            payload = transfer.export_zip(filters, datasets)
            return send_file(io.BytesIO(payload), as_attachment=True,
                             download_name=f"fund-monitor-data-{stamp}.zip",
                             mimetype="application/zip")
        text = transfer.export_csv(dataset, filters)
        return Response(text, mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition":
                                 f'attachment; filename="fund-monitor-{dataset}-{stamp}.csv"'})
    except Exception as exc:                        # noqa: BLE001
        return fail(exc, 500)


@app.get("/api/admin/template")
def api_template():
    """CSV template = current real data with the exact import header."""
    filters = {}
    if request.args.get("codes"):
        filters["codes"] = request.args.get("codes")
    elif request.args.get("code"):
        filters["codes"] = ",".join(request.args.getlist("code"))
    text = transfer.export_csv("current", filters)
    return Response(text, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="import-template.csv"'})

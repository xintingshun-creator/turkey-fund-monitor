"""V3.2 update orchestration — collection truth, per fund.

One run per trigger; every fund is isolated; every field carries its own
provenance. Collection goes through the four REAL management-company
collectors in `collectors/managers.py` — TEFAS is an official *entry link* only,
not a confirmed data source (local HTTP is WAF-blocked, /api/DB/* is retired).

V3.2 fixes the "date changed, data did not" defect
--------------------------------------------------
V3.1 computed `fresh = ok - no_data` and advanced `settings.last_success_at`
whenever that was > 0. A run that successfully READ three official pages but
inserted ZERO rows therefore moved the system update clock. That is exactly the
reported symptom. V3.2 introduces four distinct outcomes and one hard rule:

    updated         official page read OK, new business data really written
    unchanged       official page read OK, no new data, NO duplicate row written
    not_published   official page read OK, no verifiable valuation date yet
    failed          official source unreachable / unparsable, history preserved

Only `updated` advances a fund's `last_write_at`; only a run with at least one
`updated` fund advances the global `settings.last_success_at`. A fund-level
`fund_collection_status` row records both the last successful OFFICIAL READ and
the last real DATABASE WRITE separately, with the actual source URLs, error and
run id.

Failure / non-disclosure rules
------------------------------
* A fund whose official site cannot be read writes NOTHING.
* A fund whose official site discloses no new valuation date writes NOTHING.
* `field_meta` is only refreshed when business data was really written; a
  no-data attempt must never relabel previously verified provenance as fresh.
* Return fields are NEVER carried forward: no official disclosure -> NULL -> —.
* Non-return fields not disclosed by the manager site keep the old value with
  explicit `carried_forward` provenance (including the ORIGINAL retrieval time),
  so old data is never presented as freshly collected.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import config as C
from app.archive import (archive_nav_point, archive_snapshot, log_event)
from app.db import (db, insert_allocations, insert_snapshot, set_setting,
                    utcnow_iso, write_field_meta)
from app.store import list_funds, quality_check
from collectors.base import log_line
from collectors.managers import collect

RETURN_FIELDS = ("daily_return", "monthly_return", "ytd_return", "yearly_return")
SNAPSHOT_FIELDS = (
    "last_price", "shares", "total_value", "investors", "market_share",
    "category_degree", "daily_return", "monthly_return", "ytd_return",
    "yearly_return",
)

# Signatures of "the source itself is unreachable", as opposed to "our parser
# or our logic broke". Only these may be reported as a source outage; a code
# error must never be excused as one.
SOURCE_ERROR_SIGNS = (
    "timed out", "timeout", "remote end closed", "connection reset",
    "connection refused", "connection aborted", "urlopen error",
    "temporary failure in name resolution", "name or service not known",
    "network is unreachable", "ssl", "502", "503", "504",
)


def _is_source_error(text: str) -> bool:
    t = (text or "").lower()
    return any(s in t for s in SOURCE_ERROR_SIGNS)


def _carry_meta(prev_row, key, existing=None):
    """Provenance for a value reused from the previous snapshot.

    The FIELD's own provenance wins over the snapshot-level source label. The
    original retrieval time is preserved too: a carried-forward value must not
    look like it was collected during this run.
    """
    old = (existing or {}).get(key) or {}
    source = old.get("source") or prev_row["source"]
    date = old.get("data_date") or prev_row["data_date"]
    old_note = old.get("note") or ""
    if "本次管理公司官网未披露该字段" not in old_note:
        old_note += (" 本次管理公司官网未披露该字段；沿用 %s 的 %s 已核实值，"
                     "未被当作最新采集数据" % (date, source))
    return {
        "source": source,
        "source_url": old.get("source_url"),
        "source_label": old.get("source_label") or "沿用上一次已核实值",
        "data_date": date,
        "retrieved_at": old.get("retrieved_at"),
        "raw_value": old.get("raw_value"),
        "unit": old.get("unit"),
        "caliber": old.get("caliber"),
        "status": "carried_forward",
        "note": old_note,
    }


# Size fields where an exact 0 is never a real disclosure — TEFAS emits 0 for
# VC funds that do not publish AUM / share count. Such a 0 must be treated as
# "not disclosed" (rendered as —), never carried forward as if it were data.
ZERO_MEANS_MISSING = ("total_value", "shares")


def _clean(key, value):
    """Reject placeholder zeros for size fields."""
    if key in ZERO_MEANS_MISSING and isinstance(value, (int, float)) and value <= 0:
        return None
    return value


def _merge_values(result, prev_row, existing_meta=None):
    """Fresh official values win; non-disclosed info fields keep the old value
    with explicit carried-forward provenance; return fields stay NULL."""
    prev = dict(prev_row) if prev_row else None
    values, carried = {}, []
    for key in SNAPSHOT_FIELDS:
        fresh = _clean(key, result.values.get(key))
        if fresh is not None:
            values[key] = fresh
        elif key in RETURN_FIELDS:
            values[key] = None           # no reliable disclosure -> —
        elif prev and _clean(key, prev.get(key)) is not None:
            values[key] = prev[key]
            carried.append(key)
        else:
            values[key] = None
    meta = {k: dict(v) for k, v in (result.field_meta or {}).items()}
    if prev:
        for key in carried:
            meta[key] = _carry_meta(prev, key, existing_meta)
    return values, meta, carried


def _previous_allocations(con, snapshot_id):
    return [dict(r) for r in con.execute(
        "SELECT asset_class,percentage,color FROM allocations "
        "WHERE snapshot_id=? ORDER BY sort_order,id", (snapshot_id,)
    )]


def _signature(values, allocation):
    """Content fingerprint of the business data actually shown on the page.

    V3.1 skipped writing whenever `data_date` was unchanged. That silently
    discarded genuine same-day corrections published by an official site. A
    changed value (or changed allocation) on the same valuation date IS new
    official data and must be written — it is not a duplicate of an old row.
    """
    normalised = {}
    for key in SNAPSHOT_FIELDS:
        v = values.get(key)
        if isinstance(v, (int, float)):
            normalised[key] = round(float(v), 8)
        else:
            normalised[key] = None if v is None else str(v)
    alloc = [(str(a.get("asset_class") or "").strip(),
              round(float(a.get("percentage") or 0), 6))
             for a in allocation]
    return json.dumps({"values": normalised, "allocation": alloc},
                      sort_keys=True, ensure_ascii=False)


def _prev_signature(con, prev_row, allocation):
    if not prev_row:
        return None
    p = dict(prev_row)
    return _signature({k: p.get(k) for k in SNAPSHOT_FIELDS}, allocation)


def _accessed_urls(code, result):
    """Real URLs opened by the collector, taken from its own provenance."""
    urls = {m.get("source_url") for m in (result.field_meta or {}).values()
            if isinstance(m, dict) and m.get("source_url")}
    urls.add(C.MANAGER_URLS.get(code, {}).get("fund_url", ""))
    return sorted(u for u in urls if u)


def _record_status(con, fund_id, *, run_id, stamp, status, reason, data_date,
                   source, source_url, error, wrote, snapshot_id, nav_added):
    """Per-fund collection truth. Read OK and DB write are separate clocks."""
    row = con.execute(
        "SELECT * FROM fund_collection_status WHERE fund_id=?", (fund_id,)
    ).fetchone()
    cur = dict(row) if row else {}
    read_ok = status in ("updated", "unchanged")
    failed = status == "failed"
    fields = {
        "last_attempt_at": stamp,
        "last_attempt_status": status,
        "last_attempt_run_id": run_id,
        "last_success_at": stamp if read_ok else cur.get("last_success_at"),
        "last_write_at": stamp if wrote else cur.get("last_write_at"),
        "last_data_date": data_date if wrote else cur.get("last_data_date"),
        "last_source": source if read_ok else cur.get("last_source"),
        "last_source_url": source_url if read_ok else cur.get("last_source_url"),
        "last_error": error,
        "last_message": reason,
        "written_snapshot_id": snapshot_id if snapshot_id else cur.get("written_snapshot_id"),
        "written_nav_points": (cur.get("written_nav_points") or 0) + nav_added,
        "total_attempts": (cur.get("total_attempts") or 0) + 1,
        "total_successes": (cur.get("total_successes") or 0) + (1 if read_ok else 0),
        "total_writes": (cur.get("total_writes") or 0) + (1 if wrote else 0),
        "total_failures": (cur.get("total_failures") or 0) + (1 if failed else 0),
    }
    cols = list(fields)
    con.execute(
        "INSERT INTO fund_collection_status(fund_id," + ",".join(cols) + ") "
        "VALUES(" + ",".join(["?"] * (len(cols) + 1)) + ") "
        "ON CONFLICT(fund_id) DO UPDATE SET " +
        ",".join(c + "=excluded." + c for c in cols),
        (fund_id, *[fields[c] for c in cols]),
    )


def run_update(trigger: str = "manual") -> dict:
    run_id = str(uuid.uuid4())
    started = utcnow_iso()
    with db() as con:
        con.execute(
            "INSERT INTO update_runs(id,started_at,finished_at,status,trigger,funds_ok,"
            "funds_failed,message,details) VALUES(?,?,NULL,'running',?,0,0,'',?)",
            (run_id, started, trigger, "[]"),
        )
        funds = list_funds(con)

    log_line(f"update start trigger={trigger} funds={len(funds)}", run_id)
    results = []
    counts = {"updated": 0, "unchanged": 0, "not_published": 0, "failed": 0}
    # Circuit breaker: when TEFAS is unreachable (timeout / dropped socket) the
    # remaining funds cannot succeed either, and nine full retry ladders turn a
    # 30-second outage into an 8-minute job. Three consecutive source-level
    # failures stop the run; every remaining fund is still REPORTED as failed
    # (nothing is silently skipped) and nothing is written.
    consecutive_down = 0
    DOWN_LIMIT = 3

    for idx, fund in enumerate(funds):
        if consecutive_down >= DOWN_LIMIT:
            break
        # TEFAS drops connections when the nine funds are hit back to back
        # ("Remote end closed connection without response"). A short, fixed
        # gap between funds keeps the whole run well inside the source's
        # tolerance; it costs ~10s and removes a whole class of false
        # failures. No retry is invented here — failures still surface.
        if idx:
            time.sleep(2.0)
        code = fund["code"]
        entry = {
            "code": code, "ok": False, "status": "", "reason": "",
            "data_date": None, "source": "", "sources": [],
            "new_snapshot": False, "db_written": False, "nav_added": 0,
            "qc_flags": [], "carried_fields": [], "notes": [], "error": "",
        }
        result = None
        try:
            result = collect(code)
            entry["data_date"] = result.data_date
            entry["notes"] = result.notes
            entry["source"] = result.source
            entry["sources"] = _accessed_urls(code, result)
            stamp = utcnow_iso()

            with db() as con:
                prev = con.execute(
                    "SELECT * FROM snapshots WHERE fund_id=? "
                    "ORDER BY data_date DESC,id DESC LIMIT 1", (fund["id"],)
                ).fetchone()
                prev_dict = dict(prev) if prev else None
                existing_meta = {r["field_key"]: dict(r) for r in con.execute(
                    "SELECT * FROM field_meta WHERE fund_id=?", (fund["id"],)
                )}
                values, meta, carried = _merge_values(result, prev_dict, existing_meta)
                entry["carried_fields"] = carried

                allocation = list(result.allocation or [])
                prev_allocation = _previous_allocations(con, prev["id"]) if prev else []
                if not allocation and prev:
                    allocation = list(prev_allocation)
                    meta["allocation"] = _carry_meta(prev_dict, "allocation", existing_meta)
                flags = quality_check(values, allocation, prev_dict)
                entry["qc_flags"] = flags

                snapshot_id = None
                nav_added = 0
                nav_changed = 0
                archive_stats = {"rows": 0, "changed": 0, "corrections": 0,
                                 "rechecks": 0, "originals": 0}

                if not result.data_date:
                    # Official site was reachable but publishes no verifiable
                    # valuation date. Write NOTHING — not even provenance.
                    entry["status"] = "not_published"
                    entry["reason"] = ("官网已访问，但尚未发布可核实的新估值日期；"
                                       "未写入任何业务数据，保留上一次成功数据")
                else:
                    same_day = bool(prev and prev["data_date"] == result.data_date)
                    changed = _signature(values, allocation) != _prev_signature(
                        con, prev_dict, prev_allocation)
                    want_snapshot = (not same_day) or changed or prev is None

                    if want_snapshot:
                        snapshot_id = insert_snapshot(
                            con, fund["id"], values,
                            data_date=result.data_date, source=result.source,
                            origin="auto", retrieved_at=stamp, run_id=run_id,
                            qc_flags=flags,
                        )
                        insert_allocations(con, snapshot_id, allocation)
                        entry["new_snapshot"] = True

                    # V4.2: every read leaves an immutable archive row. A new
                    # date / changed value is original/correction; an unchanged
                    # re-read is recorded as a `recheck` (never a fake change).
                    archive_stats = archive_snapshot(
                        con, fund, values, meta, allocation,
                        data_date=result.data_date, source=result.source,
                        retrieved_at=stamp, run_id=run_id, origin="auto",
                        recheck=not want_snapshot, qc_flags=flags,
                    )
                    entry["archive"] = archive_stats

                    # V3.5/V4.2: TEFAS is the authoritative NAV source. Only
                    # insert new dates or update genuinely changed values; old
                    # values are archived BEFORE a same-date correction.
                    nav_src = result.source
                    for point in result.nav:
                        existing = con.execute(
                            "SELECT nav_value,source,origin,retrieved_at,caliber "
                            "FROM nav_history WHERE fund_id=? AND nav_date=?",
                            (fund["id"], point["date"]),
                        ).fetchone()
                        new_val = point["value"]
                        if existing is None:
                            con.execute(
                                "INSERT INTO nav_history(fund_id,nav_date,nav_value,"
                                "source,origin,retrieved_at,caliber) "
                                "VALUES(?,?,?,?,?,?,'unit_nav')",
                                (fund["id"], point["date"], new_val, nav_src,
                                 "auto", stamp),
                            )
                            nav_added += 1
                            archive_nav_point(
                                con, fund, nav_date=point["date"],
                                nav_value=new_val, source=nav_src,
                                retrieved_at=stamp, run_id=run_id, origin="auto",
                            )
                            continue
                        old_val = existing["nav_value"]
                        same_val = (
                            isinstance(old_val, (int, float))
                            and isinstance(new_val, (int, float))
                            and abs(float(old_val) - float(new_val)) <= 1e-9
                        )
                        same_meta = (
                            existing["source"] == nav_src
                            and (existing["origin"] or "auto") == "auto"
                            and (existing["caliber"] or "unit_nav") == "unit_nav"
                        )
                        if not same_val:
                            has_old = con.execute(
                                "SELECT 1 FROM history_archive WHERE fund_id=? "
                                "AND field_key='nav' AND data_date=? LIMIT 1",
                                (fund["id"], point["date"]),
                            ).fetchone()
                            if not has_old:
                                archive_nav_point(
                                    con, fund, nav_date=point["date"],
                                    nav_value=old_val, source=existing["source"],
                                    retrieved_at=existing["retrieved_at"],
                                    origin=existing["origin"] or "auto",
                                    caliber=existing["caliber"] or "unit_nav",
                                )
                            con.execute(
                                "UPDATE nav_history SET nav_value=?,source=?,origin=?,"
                                "retrieved_at=?,caliber='unit_nav' "
                                "WHERE fund_id=? AND nav_date=?",
                                (new_val, nav_src, "auto", stamp,
                                 fund["id"], point["date"]),
                            )
                            archive_nav_point(
                                con, fund, nav_date=point["date"],
                                nav_value=new_val, source=nav_src,
                                retrieved_at=stamp, run_id=run_id, origin="auto",
                            )
                            nav_changed += 1
                        elif not same_meta:
                            con.execute(
                                "UPDATE nav_history SET source=?,origin=?,"
                                "retrieved_at=?,caliber='unit_nav' "
                                "WHERE fund_id=? AND nav_date=?",
                                (nav_src, "auto", stamp, fund["id"], point["date"]),
                            )
                            archive_nav_point(
                                con, fund, nav_date=point["date"],
                                nav_value=new_val, source=nav_src,
                                retrieved_at=stamp, run_id=run_id, origin="auto",
                                recheck=True,
                            )
                    entry["nav_added"] = nav_added
                    entry["nav_changed"] = nav_changed

                    wrote = bool(snapshot_id) or nav_added > 0 or nav_changed > 0
                    entry["db_written"] = wrote
                    if wrote:
                        # Provenance is refreshed ONLY alongside real data.
                        write_field_meta(con, fund["id"], meta, stamp, run_id=run_id)
                        # A genuinely new snapshot may release unlocked manual
                        # overrides; locked fields are never cleared.
                        if snapshot_id:
                            con.execute(
                                "DELETE FROM overrides WHERE fund_id=? AND field_key NOT IN "
                                "(SELECT field_key FROM field_locks WHERE fund_id=?)",
                                (fund["id"], fund["id"]),
                            )
                        entry["status"] = "updated"
                        if snapshot_id:
                            basis = ("新估值日 " + result.data_date) if not same_day \
                                else "官网同日数据修订"
                            reason = "已写入新快照（" + basis + "）"
                        else:
                            reason = "已写入新增历史净值"
                        if nav_added:
                            reason += "；新增净值点 %d 个" % nav_added
                        if nav_changed:
                            reason += "；修正净值点 %d 个" % nav_changed
                        entry["reason"] = reason
                    else:
                        entry["status"] = "unchanged"
                        entry["reason"] = ("本次采集成功，但官网数据未变化；"
                                           "未重复写入旧数据，未推进更新时间")

                entry["ok"] = entry["status"] in ("updated", "unchanged")
                consecutive_down = 0        # the source answered this fund
                counts[entry["status"]] += 1
                _record_status(
                    con, fund["id"], run_id=run_id, stamp=stamp,
                    status=entry["status"], reason=entry["reason"],
                    data_date=result.data_date, source=result.source,
                    source_url=", ".join(entry["sources"]),
                    error=None, wrote=entry["db_written"],
                    snapshot_id=snapshot_id, nav_added=nav_added,
                )
                # V4.2: every attempt is logged, including unchanged reads.
                log_event(
                    con, module="funds", run_id=run_id, fund_id=fund["id"],
                    fund_code=code, status=entry["status"],
                    data_date=result.data_date, source=result.source,
                    source_url=", ".join(entry["sources"]),
                    fields_collected=archive_stats["rows"],
                    fields_changed=archive_stats["changed"],
                    nav_points_added=nav_added, snapshot_id=snapshot_id,
                    error=None, message=entry["reason"], attempt_at=stamp,
                    details={
                        "nav_changed": nav_changed,
                        "originals": archive_stats["originals"],
                        "corrections": archive_stats["corrections"],
                        "rechecks": archive_stats["rechecks"],
                        "carried_fields": carried,
                        "qc_flags": flags,
                    },
                )
            log_line(f"{code}: {entry['status'].upper()} {entry['reason']} "
                     f"db_written={entry['db_written']} nav+{nav_added} "
                     f"nav~{nav_changed} archive={archive_stats['rows']} "
                     f"carry={len(carried)} qc={len(flags)} "
                     f"urls={len(entry['sources'])}", run_id)
        except Exception as exc:                       # noqa: BLE001 - isolation by design
            entry["status"] = "failed"
            entry["error"] = f"{type(exc).__name__}: {exc}"
            entry["reason"] = ("官网采集失败，未写入任何业务数据，保留上一次成功数据；"
                               f"失败原因：{entry['error']}")
            if _is_source_error(entry["error"]):
                consecutive_down += 1
            else:
                consecutive_down = 0        # a parse bug must not trip the breaker
            entry["source"] = result.source if result else C.MANAGER_URLS.get(code, {}).get("manager", "")
            entry["sources"] = (entry["sources"] or
                                [C.MANAGER_URLS.get(code, {}).get("fund_url", "")])
            counts["failed"] += 1
            try:
                with db() as con:
                    fail_stamp = utcnow_iso()
                    _record_status(
                        con, fund["id"], run_id=run_id, stamp=fail_stamp,
                        status="failed", reason=entry["reason"],
                        data_date=None, source=entry["source"],
                        source_url=C.MANAGER_URLS.get(code, {}).get("fund_url"),
                        error=entry["error"], wrote=False,
                        snapshot_id=None, nav_added=0,
                    )
                    # Failure is recorded with its real reason; NO value rows
                    # are created in the archive.
                    log_event(
                        con, module="funds", run_id=run_id, fund_id=fund["id"],
                        fund_code=code, status="failed", data_date=None,
                        source=entry["source"],
                        source_url=C.MANAGER_URLS.get(code, {}).get("fund_url"),
                        error=entry["error"], message=entry["reason"],
                        attempt_at=fail_stamp,
                        details={"phase": "collect", "no_data_written": True},
                    )
            except Exception as log_exc:               # noqa: BLE001
                log_line(f"{code}: STATUS RECORD FAILED {log_exc}", run_id)
            log_line(f"{code}: FAILED {entry['error']}", run_id)
        results.append(entry)

    # Funds the breaker never reached are still reported, so the run summary
    # always accounts for all nine. They are NOT marked "unchanged": no read
    # happened, so the honest status is failed with an explicit reason.
    if len(results) < len(funds):
        for fund in funds[len(results):]:
            results.append({
                "code": fund["code"], "ok": False, "status": "failed",
                "reason": ("数据源连续不可用（超时/断连），本轮提前结束，未再尝试采集；"
                           "保留上一次成功数据，未写入任何内容"),
                "data_date": None, "source": "", "sources": [],
                "new_snapshot": False, "db_written": False, "nav_added": 0,
                "qc_flags": [], "carried_fields": [], "notes": [],
                "error": "source_unavailable",
            })
            counts["failed"] += 1
            log_line(f"{fund['code']}: SKIPPED (source unavailable)", run_id)
            try:
                with db() as con:
                    fid = con.execute("SELECT id FROM funds WHERE code=?",
                                      (fund["code"],)).fetchone()
                    log_event(
                        con, module="funds", run_id=run_id,
                        fund_id=fid["id"] if fid else None,
                        fund_code=fund["code"], status="failed",
                        source=C.MANAGER_URLS.get(fund["code"], {}).get("manager"),
                        source_url=C.MANAGER_URLS.get(fund["code"], {}).get("fund_url"),
                        error="source_unavailable",
                        message="数据源连续不可用（超时/断连），本轮提前结束，未再尝试采集；保留上一次成功数据，未写入任何内容",
                        details={"phase": "skipped_after_breaker",
                                 "no_data_written": True},
                    )
            except Exception:                          # noqa: BLE001
                pass

    # V3.4: CBRT USD/TRY runs in the same schedule but is fully isolated —
    # a central-bank outage never changes any fund's status.
    fx_result = None
    try:
        from collectors import fx as fx_collector
        fx_result = fx_collector.update()
    except Exception as exc:                          # noqa: BLE001
        fx_result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        log_line(f"fx: FAILED {fx_result['error']}", run_id)

    finished = utcnow_iso()
    written = counts["updated"]
    ok = counts["updated"] + counts["unchanged"]
    failed = counts["failed"]
    not_published = counts["not_published"]
    # True when nothing could be read because the source itself was down. The
    # caller uses this to warn instead of failing the pipeline: the committed
    # database is still valid and the site keeps serving the last good data.
    source_unavailable = bool(
        ok == 0 and failed > 0 and
        all((r.get("error") == "source_unavailable") or _is_source_error(r.get("error") or "")
            for r in results)
    )

    if failed and ok == 0 and written == 0:
        status = "failed"
    elif written > 0 and failed == 0:
        status = "success"
    elif written > 0:
        status = "partial"
    elif failed > 0:
        status = "partial"
    elif not_published and ok == 0:
        status = "no_data"
    else:
        status = "unchanged"

    message = (f"{written} 只写入新数据；{counts['unchanged']} 只采集成功但官方数据未变化；"
               f"{not_published} 只官方尚未发布新数据；{failed} 只采集失败。"
               "未取得新数据的基金保留上一次成功数据及其真实数据日期；"
               + ("本次存在真实数据库写入，系统更新时间已推进。"
                  if written else "本次无真实数据库写入，系统更新时间保持不变。"))
    if fx_result:
        message += ("　CBRT USD/TRY：" + (fx_result.get("message") or
                                         fx_result.get("error") or "未取得"))
    with db() as con:
        con.execute(
            "UPDATE update_runs SET finished_at=?,status=?,funds_ok=?,funds_failed=?,"
            "message=?,details=? WHERE id=?",
            (finished, status, ok, failed, message,
             json.dumps({"results": results, "fx": fx_result,
                         "funds_updated": written,
                         "funds_unchanged": counts["unchanged"],
                         "funds_not_published": not_published,
                         "funds_failed": failed, "funds_written": written,
                         "database_written": written > 0},
                        ensure_ascii=False), run_id),
        )
        set_setting(con, "last_run_at", finished)
        # V3.2 HARD RULE: the global success clock moves ONLY when a real
        # collection, validation and database write completed in this run.
        if written > 0:
            set_setting(con, "last_success_at", finished)
    log_line(f"update end status={status} ok={ok} written={written} "
             f"unchanged={counts['unchanged']} not_published={not_published} "
             f"failed={failed} clock_advanced={written > 0}", run_id)
    return {
        "run_id": run_id, "status": status, "funds_ok": ok, "funds_failed": failed,
        "funds_not_published": not_published, "funds_unchanged": counts["unchanged"],
        "funds_written": written, "database_written": written > 0,
        "source_unavailable": source_unavailable,
        "message": message, "results": results, "fx": fx_result,
        "started_at": started, "finished_at": finished, "trigger": trigger,
    }


def api_status_report() -> dict:
    """Honest, machine-readable description of every official source."""
    return {
        "checked_at": datetime.now(ZoneInfo(C.TIMEZONE)).isoformat(timespec="seconds"),
        "timezone": C.TIMEZONE,
        "managers": {
            "RAA": {
                "company": "Rota Portföy",
                "url": C.MANAGER_URLS["RAA"]["fund_url"],
                "status": "allocation_source",
                "discloses": ["Asset Allocation (Chart.js labels/data)"],
                "note": "V3.5: TEFAS is authoritative for all snapshot fields and "
                        "NAV history; the manager site contributes asset allocation.",
            },
            "NGC": {
                "company": "Anatolia Portföy",
                "url": C.MANAGER_URLS["NGC"]["fund_url"],
                "status": "allocation_source",
                "discloses": ["FundDistribution (asset allocation)"],
                "note": "V3.5: TEFAS is authoritative for all snapshot fields and "
                        "NAV history; the manager site contributes asset allocation.",
            },
            "BRE": {
                "company": "Atlas Portföy",
                "url": C.MANAGER_URLS["BRE"]["fund_url"],
                "status": "no_additional_data",
                "discloses": [],
                "note": "TEFAS supplies all fields incl. fund size, shares, investors, "
                        "daily return and asset allocation is not published.",
            },
            "SSR": {
                "company": "Astra Portföy / QInvest Portföy",
                "url": C.MANAGER_URLS["SSR"]["fund_url"],
                "status": "no_additional_data",
                "discloses": [],
                "note": "Manager site (now QInvest) has no SSR page, but TEFAS publishes "
                        "all snapshot fields and genuine NAV history for SSR.",
            },
        },
        "tefas": {
            "status": "authoritative_source",
            "official_api": "live_json_api",
            "api_detail": "The Next.js SPA's own JSON API is LIVE: POST "
                          "/api/funds/fonBilgiGetir (snapshot), "
                          "fonFiyatBilgiGetir (genuine daily NAV), "
                          "fonProfilDtyGetir (period returns). Reverse-engineered "
                          "from the site's JS bundle; all four funds return data.",
            "web_detail": "HTML page navigation is WAF-blocked (Request Rejected), "
                          "but the JSON API is accessible with a desktop UA + "
                          "Origin/Referer and verified TLS.",
            "effect": "TEFAS is the authoritative source for all snapshot fields "
                      "and unit-NAV history of RAA/NGC/BRE/SSR. Manager sites "
                      "contribute asset allocation only. No third-party data.",
        },
        "kap": {"status": "entry_only",
                "effect": "Per-fund or management-company KAP disclosure links; "
                          "no automatic collection."},
        "third_party_used": False,
        "no_estimated_or_interpolated_values": True,
    }

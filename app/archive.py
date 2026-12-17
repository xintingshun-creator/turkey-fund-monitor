"""V4.2 append-only historical archive.

Every collected value is written to ``history_archive`` as an immutable row.
A new valuation date starts at version 1 (``original``). A same-day official
correction inserts a NEW row with version+1 (``correction``) and marks the
previous current row ``superseded`` — old values are never overwritten. A
successful collection whose value did not change still leaves a ``recheck``
row, so the archive proves every read. Failed collections never create value
rows; they are recorded in ``collection_events`` with the real error only.
"""
from __future__ import annotations

import json

import config as C
from app.db import utcnow_iso

ARCHIVE_FIELDS = (
    "last_price", "shares", "total_value", "investors", "market_share",
    "category_degree", "daily_return", "monthly_return", "ytd_return",
    "yearly_return", "allocation", "data_date",
)
RETURN_FIELDS = ("daily_return", "monthly_return", "ytd_return", "yearly_return")
TEXT_ARCHIVE_FIELDS = ("category_degree", "allocation", "data_date")
FIELD_UNITS = {
    "last_price": "TL", "shares": "份", "total_value": "TL",
    "investors": "人", "market_share": "%", "category_degree": "排名",
    "daily_return": "%", "monthly_return": "%", "ytd_return": "%",
    "yearly_return": "%", "allocation": "%", "data_date": "date", "nav": "TL",
}
DEFAULT_LABELS = {
    "last_price": "Son Fiyat / 单位净值",
    "shares": "Tedavüldeki Pay Sayısı / 基金份额",
    "total_value": "Fon Toplam Değeri / 基金总规模",
    "investors": "Yatırımcı Sayısı / 投资者人数",
    "market_share": "Pazar Payı / 市场份额",
    "category_degree": "Kategori Derecesi / 类别排名",
    "daily_return": "Günlük Getiri / 日收益率",
    "monthly_return": "Son 1 Ay Getirisi / 月收益率",
    "ytd_return": "Yıl Başından Bu Yana Getiri / 年初至今收益率",
    "yearly_return": "Son 1 Yıl Getirisi / 近一年收益率",
    "allocation": "Varlık Dağılımı / 资产配置",
    "data_date": "Veri Tarihi / 数据日期",
    "nav": "Birim Pay Değeri / 单位净值",
}

_INSERT_COLS = (
    "fund_id", "fund_code", "field_key", "raw_value", "normalized_value",
    "text_value", "unit", "data_date", "source", "source_label", "caliber",
    "retrieved_at", "run_id", "origin", "version", "record_type",
    "is_current", "status", "changed", "supersedes_id", "note", "qc_flags",
)


def _insert_row(con, **kw) -> int:
    cur = con.execute(
        "INSERT INTO history_archive(" + ",".join(_INSERT_COLS) + ") "
        "VALUES(" + ",".join(["?"] * len(_INSERT_COLS)) + ")",
        tuple(kw.get(c) for c in _INSERT_COLS),
    )
    return cur.lastrowid


def _same_value(prev, normalized_value, text_value) -> bool:
    if prev is None:
        return False
    p_norm = prev["normalized_value"]
    if normalized_value is not None or p_norm is not None:
        if normalized_value is None or p_norm is None:
            return False
        try:
            a, b = float(normalized_value), float(p_norm)
        except (TypeError, ValueError):
            return False
        return abs(a - b) <= max(1e-9, abs(b) * 1e-12)
    a = "" if prev["text_value"] is None else str(prev["text_value"])
    b = "" if text_value is None else str(text_value)
    return a == b


def record_field(con, *, fund_id, fund_code, field_key, normalized_value=None,
                 text_value=None, raw_value=None, unit=None, data_date=None,
                 source=None, source_label=None, caliber=None, retrieved_at=None,
                 run_id=None, origin="auto", recheck=False, note=None,
                 qc_flags=None) -> dict:
    """Append one archive row for a field. Never updates or deletes old rows."""
    stamp = retrieved_at or utcnow_iso()
    prev = con.execute(
        "SELECT * FROM history_archive WHERE fund_id=? AND field_key=? "
        "AND data_date IS ? AND record_type<>'recheck' "
        "ORDER BY version DESC, id DESC LIMIT 1",
        (fund_id, field_key, data_date),
    ).fetchone()
    label = source_label or DEFAULT_LABELS.get(field_key, field_key)
    qc = qc_flags if isinstance(qc_flags, str) or qc_flags is None else json.dumps(
        qc_flags, ensure_ascii=False)

    if prev is not None and _same_value(prev, normalized_value, text_value):
        rid = _insert_row(
            con, fund_id=fund_id, fund_code=fund_code, field_key=field_key,
            raw_value=raw_value if raw_value is not None else prev["raw_value"],
            normalized_value=(normalized_value if normalized_value is not None
                              else prev["normalized_value"]),
            text_value=(text_value if text_value is not None else prev["text_value"]),
            unit=unit or prev["unit"], data_date=data_date,
            source=source or prev["source"], source_label=label,
            caliber=caliber or prev["caliber"], retrieved_at=stamp, run_id=run_id,
            origin=origin, version=prev["version"], record_type="recheck",
            is_current=0, status="confirmed", changed=0, supersedes_id=None,
            note=note, qc_flags=qc,
        )
        return {"id": rid, "record_type": "recheck", "version": prev["version"],
                "changed": 0, "superseded_id": None}

    version = (prev["version"] if prev is not None else 0) + 1
    record_type = "correction" if prev is not None else "original"
    con.execute(
        "UPDATE history_archive SET is_current=0, status='superseded' "
        "WHERE fund_id=? AND field_key=? AND data_date IS ? AND is_current=1",
        (fund_id, field_key, data_date),
    )
    rid = _insert_row(
        con, fund_id=fund_id, fund_code=fund_code, field_key=field_key,
        raw_value=raw_value, normalized_value=normalized_value,
        text_value=text_value, unit=unit or FIELD_UNITS.get(field_key),
        data_date=data_date, source=source, source_label=label,
        caliber=caliber, retrieved_at=stamp, run_id=run_id, origin=origin,
        version=version, record_type=record_type, is_current=1,
        status="effective", changed=1,
        supersedes_id=prev["id"] if prev is not None else None,
        note=note, qc_flags=qc,
    )
    return {"id": rid, "record_type": record_type, "version": version,
            "changed": 1, "superseded_id": prev["id"] if prev is not None else None}


def _canonical_allocation(allocation) -> str:
    rows = [{"asset_class": str(a.get("asset_class") or "").strip(),
             "percentage": round(float(a.get("percentage") or 0), 6)}
            for a in (allocation or [])]
    return json.dumps(rows, sort_keys=True, ensure_ascii=False)


def archive_snapshot(con, fund, values, meta=None, allocation=None, *, data_date,
                     source, retrieved_at=None, run_id=None, origin="auto",
                     recheck=False, qc_flags=None) -> dict:
    """Archive every unified field of one fund snapshot. Returns row stats."""
    meta = meta or {}
    stats = {"rows": 0, "changed": 0, "corrections": 0, "rechecks": 0,
             "originals": 0}
    for key in ARCHIVE_FIELDS:
        m = meta.get(key) or {}
        common = dict(
            fund_id=fund["id"], fund_code=fund["code"], field_key=key,
            data_date=data_date, source=m.get("source") or source,
            source_label=m.get("source_label") or DEFAULT_LABELS.get(key),
            caliber=m.get("caliber"), retrieved_at=retrieved_at, run_id=run_id,
            origin=origin, recheck=recheck, note=m.get("note"), qc_flags=qc_flags,
        )
        if key == "allocation":
            canonical = _canonical_allocation(allocation)
            res = record_field(con, normalized_value=None, text_value=canonical,
                               raw_value=canonical, unit=FIELD_UNITS[key], **common)
        elif key == "data_date":
            res = record_field(con, normalized_value=None, text_value=data_date,
                               raw_value=data_date, unit=FIELD_UNITS[key], **common)
        elif key in TEXT_ARCHIVE_FIELDS:
            v = values.get(key)
            text = None if v is None else str(v)
            res = record_field(con, normalized_value=None, text_value=text,
                               raw_value=m.get("raw_value") or text,
                               unit=FIELD_UNITS[key], **common)
        else:
            v = values.get(key)
            norm = float(v) if isinstance(v, (int, float)) else None
            raw = m.get("raw_value")
            if raw is None and v is not None:
                raw = str(v)
            res = record_field(con, normalized_value=norm, text_value=None,
                               raw_value=raw, unit=FIELD_UNITS[key], **common)
        stats["rows"] += 1
        stats["changed"] += res["changed"]
        if res["record_type"] == "correction":
            stats["corrections"] += 1
        elif res["record_type"] == "recheck":
            stats["rechecks"] += 1
        elif res["record_type"] == "original":
            stats["originals"] += 1
    return stats


def archive_nav_point(con, fund, *, nav_date, nav_value, source, retrieved_at=None,
                      run_id=None, origin="auto", caliber="unit_nav",
                      raw_value=None, source_label=None, recheck=False) -> dict:
    return record_field(
        con, fund_id=fund["id"], fund_code=fund["code"], field_key="nav",
        normalized_value=(float(nav_value) if isinstance(nav_value, (int, float)) else None),
        text_value=None,
        raw_value=raw_value if raw_value is not None else (
            None if nav_value is None else str(nav_value)),
        unit=FIELD_UNITS["nav"], data_date=nav_date, source=source,
        source_label=source_label or DEFAULT_LABELS["nav"], caliber=caliber,
        retrieved_at=retrieved_at, run_id=run_id, origin=origin, recheck=recheck,
    )


def log_event(con, *, module="funds", run_id=None, fund_id=None, fund_code=None,
              status, data_date=None, source=None, source_url=None,
              fields_collected=0, fields_changed=0, nav_points_added=0,
              snapshot_id=None, error=None, message=None, details=None,
              attempt_at=None) -> int:
    """Append one collection attempt (success, unchanged or failure)."""
    stamp = attempt_at or utcnow_iso()
    det = details
    if det is not None and not isinstance(det, str):
        det = json.dumps(det, ensure_ascii=False)
    cur = con.execute(
        "INSERT INTO collection_events(run_id,module,fund_id,fund_code,attempt_at,"
        "status,data_date,source,source_url,fields_collected,fields_changed,"
        "nav_points_added,snapshot_id,error,message,details) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, module, fund_id, fund_code, stamp, status, data_date, source,
         source_url, fields_collected, fields_changed, nav_points_added,
         snapshot_id, error, message, det),
    )
    return cur.lastrowid


# --------------------------------------------------------------- backfill ---
def _backfill_meta_history(con) -> int:
    n = 0
    for r in con.execute("SELECT m.*, f.code AS fund_code FROM field_meta m "
                         "JOIN funds f ON f.id=m.fund_id"):
        exists = con.execute(
            "SELECT 1 FROM field_meta_history WHERE fund_id=? AND field_key=? LIMIT 1",
            (r["fund_id"], r["field_key"])).fetchone()
        if exists:
            continue
        con.execute(
            "INSERT INTO field_meta_history(fund_id,fund_code,field_key,source,"
            "source_url,source_label,data_date,retrieved_at,status,note,raw_value,"
            "unit,caliber,prev_source,prev_source_url,prev_raw_value,prev_status,"
            "changed,run_id,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (r["fund_id"], r["fund_code"], r["field_key"], r["source"],
             r["source_url"], r["source_label"], r["data_date"],
             r["retrieved_at"], r["status"], r["note"], r["raw_value"],
             r["unit"], r["caliber"], None, None, None, None, 0, None,
             r["retrieved_at"] or utcnow_iso()),
        )
        n += 1
    return n


def backfill_archive(con) -> dict:
    """One-time migration of pre-V4.2 rows into the append-only archive.

    Existing snapshots (including older same-day versions), NAV history and
    current provenance are preserved and tagged, never discarded.
    """
    from app.db import get_setting, set_setting

    if get_setting(con, "v42_archive_backfilled"):
        return {"skipped": True}

    stats = {"snapshots": 0, "fields": 0, "nav": 0, "meta": 0}
    funds = {r["id"]: dict(r) for r in con.execute("SELECT * FROM funds")}
    meta_all = {}
    for r in con.execute("SELECT * FROM field_meta"):
        meta_all.setdefault(r["fund_id"], {})[r["field_key"]] = dict(r)

    if con.execute("SELECT COUNT(*) FROM history_archive").fetchone()[0] == 0:
        snaps = [dict(r) for r in con.execute(
            "SELECT * FROM snapshots ORDER BY fund_id, data_date, id")]
        groups = {}
        for s in snaps:
            groups.setdefault((s["fund_id"], s["data_date"]), []).append(s)
        for (fid, ddate), rows in groups.items():
            fund = funds.get(fid)
            if not fund:
                continue
            for idx, s in enumerate(rows, start=1):
                is_cur = 1 if idx == len(rows) else 0
                supersedes = rows[idx - 2]["id"] if idx > 1 else None
                con.execute(
                    "UPDATE snapshots SET version=?,is_current=?,supersedes_id=? "
                    "WHERE id=?", (idx, is_cur, supersedes, s["id"]))
                alloc = [dict(r) for r in con.execute(
                    "SELECT asset_class,percentage,color FROM allocations "
                    "WHERE snapshot_id=? ORDER BY sort_order,id", (s["id"],))]
                meta = meta_all.get(fid, {})
                for key in ARCHIVE_FIELDS:
                    m = meta.get(key) or {}
                    # Only reuse provenance whose data_date matches THIS
                    # snapshot; otherwise fall back to the snapshot's own source
                    # so old rows never borrow today's raw wording.
                    if m.get("data_date") and m.get("data_date") != ddate:
                        m = {}
                    common = dict(
                        fund_id=fid, fund_code=fund["code"], field_key=key,
                        data_date=ddate, source=m.get("source") or s["source"],
                        source_label=m.get("source_label") or DEFAULT_LABELS.get(key),
                        caliber=m.get("caliber"), retrieved_at=s["retrieved_at"],
                        run_id=s.get("run_id"), origin=s.get("origin") or "auto",
                        version=idx,
                        record_type=("original" if idx == 1 else "correction"),
                        is_current=is_cur,
                        status=("effective" if is_cur else "superseded"),
                        changed=1, supersedes_id=supersedes, note=None,
                        qc_flags=s.get("qc_flags"),
                    )
                    if key == "allocation":
                        canonical = _canonical_allocation(alloc)
                        _insert_row(con, raw_value=canonical, normalized_value=None,
                                    text_value=canonical, unit=FIELD_UNITS[key], **common)
                    elif key == "data_date":
                        _insert_row(con, raw_value=ddate, normalized_value=None,
                                    text_value=ddate, unit=FIELD_UNITS[key], **common)
                    elif key in TEXT_ARCHIVE_FIELDS:
                        v = s.get(key)
                        text = None if v is None else str(v)
                        _insert_row(con, raw_value=m.get("raw_value") or text,
                                    normalized_value=None, text_value=text,
                                    unit=FIELD_UNITS[key], **common)
                    else:
                        v = s.get(key)
                        norm = float(v) if isinstance(v, (int, float)) else None
                        raw = m.get("raw_value")
                        if raw is None and v is not None:
                            raw = str(v)
                        _insert_row(con, raw_value=raw, normalized_value=norm,
                                    text_value=None, unit=FIELD_UNITS[key], **common)
                    stats["fields"] += 1
                stats["snapshots"] += 1

        for r in con.execute(
            "SELECT n.*, f.code AS fund_code FROM nav_history n "
            "JOIN funds f ON f.id=n.fund_id ORDER BY n.fund_id, n.nav_date"
        ):
            _insert_row(
                con, fund_id=r["fund_id"], fund_code=r["fund_code"],
                field_key="nav", raw_value=str(r["nav_value"]),
                normalized_value=float(r["nav_value"]), text_value=None,
                unit=FIELD_UNITS["nav"], data_date=r["nav_date"],
                source=r["source"], source_label=DEFAULT_LABELS["nav"],
                caliber=r["caliber"] or "unit_nav", retrieved_at=r["retrieved_at"],
                run_id=None, origin=r["origin"] or "auto", version=1,
                record_type="original", is_current=1, status="effective",
                changed=1, supersedes_id=None, note=None, qc_flags=None,
            )
            stats["nav"] += 1

    stats["meta"] = _backfill_meta_history(con)
    set_setting(con, "v42_archive_backfilled", utcnow_iso())
    return stats

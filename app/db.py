"""SQLite connection, schema initialisation, V3.1/V3.2 migration and seed loading."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import config as C


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_utc(iso: str | None) -> str:
    """Store every timestamp as UTC +00:00 so ISO strings sort chronologically."""
    if not iso:
        return utcnow_iso()
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def local_display_date(iso: str | None = None) -> str:
    """Render a timestamp in Beijing time (UTC+8) as YYYY.MM.DD."""
    tz = ZoneInfo(C.TIMEZONE)
    dt = datetime.fromisoformat(iso) if iso else datetime.now(tz)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz).strftime("%Y.%m.%d")


def today_cn() -> str:
    """Today's date in Beijing time — used for the header clock."""
    return datetime.now(ZoneInfo(C.TIMEZONE)).strftime("%Y.%m.%d")


def connect() -> sqlite3.Connection:
    if C.READ_ONLY:
        # Vercel serverless: the filesystem is read-only, so WAL/SHM/journal
        # sidecar files cannot be created. The committed monitor.db is
        # checkpointed and converted to DELETE journal mode by the collection
        # workflow before commit, so it is fully self-contained. immutable=1
        # tells SQLite the file never changes: no locking, no sidecar files, no
        # writes at all — the only reliable way to read a DB on a read-only
        # deploy. mode=ro alone is NOT enough for a WAL-mode database.
        if not C.DB_PATH.exists():
            raise RuntimeError(
                "Read-only mode: database not found at " + str(C.DB_PATH) +
                ". Ensure data/monitor.db is committed to the repository."
            )
        uri = "file:" + str(C.DB_PATH.resolve()) + "?mode=ro&immutable=1"
        con = sqlite3.connect(uri, uri=True, timeout=30, check_same_thread=False)
    else:
        C.DATA_DIR.mkdir(parents=True, exist_ok=True)
        C.LOG_DIR.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(C.DB_PATH), timeout=30, check_same_thread=False)
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA journal_mode=WAL")
    con.row_factory = sqlite3.Row
    return con


@contextmanager
def db():
    con = connect()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def get_setting(con, key, default=None):
    row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(con, key, value):
    con.execute(
        "INSERT INTO settings(key,value,updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, "" if value is None else str(value), utcnow_iso()),
    )


def insert_snapshot(con, fund_id: int, values: dict, *, data_date: str,
                    source: str, origin: str, retrieved_at: str | None = None,
                    run_id: str | None = None, qc_flags: list | None = None) -> int:
    """Append a snapshot. Same-day re-writes get version+1; old rows stay."""
    cols = ["last_price", "shares", "total_value", "investors", "market_share",
            "category_degree", "daily_return", "monthly_return", "ytd_return",
            "yearly_return"]
    prev = con.execute(
        "SELECT id,version FROM snapshots WHERE fund_id=? AND data_date=? "
        "ORDER BY version DESC,id DESC LIMIT 1", (fund_id, data_date)).fetchone()
    version = (prev["version"] if prev and prev["version"] else 0) + 1
    con.execute(
        "UPDATE snapshots SET is_current=0 WHERE fund_id=? AND data_date=? "
        "AND is_current=1", (fund_id, data_date))
    cur = con.execute(
        "INSERT INTO snapshots(fund_id,data_date,retrieved_at,run_id,source,origin,"
        + ",".join(cols) + ",qc_flags,version,is_current,supersedes_id) VALUES("
        + ",".join(["?"] * (6 + len(cols) + 4)) + ")",
        (fund_id, data_date, retrieved_at or utcnow_iso(), run_id, source, origin,
         *[values.get(c) for c in cols], json.dumps(qc_flags or []),
         version, 1, prev["id"] if prev else None),
    )
    return cur.lastrowid


def insert_allocations(con, snapshot_id: int, rows: list[dict]):
    for i, a in enumerate(rows):
        name = str(a.get("asset_class", "")).strip()
        if not name:
            continue
        color = a.get("color") or C.ASSET_COLORS.get(name) or C.FALLBACK_COLORS[i % len(C.FALLBACK_COLORS)]
        con.execute(
            "INSERT INTO allocations(snapshot_id,asset_class,percentage,color,sort_order) "
            "VALUES(?,?,?,?,?)",
            (snapshot_id, name, float(a.get("percentage") or 0), color, i),
        )


def write_field_meta(con, fund_id: int, meta: dict, retrieved_at: str | None = None,
                     run_id: str | None = None):
    """Upsert per-field provenance and append every change to field_meta_history.

    A field with no fresh value keeps its old provenance rather than being
    relabelled as a new collection. The append-only history table preserves
    before/after source, raw value and status for every real change.
    """
    stamp = retrieved_at or utcnow_iso()
    frow = con.execute("SELECT code FROM funds WHERE id=?", (fund_id,)).fetchone()
    fund_code = frow["code"] if frow else None
    compare = ("source", "source_url", "source_label", "data_date", "status",
               "note", "raw_value", "unit", "caliber")

    def _diff(a, b):
        if a is None and b is None:
            return False
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(float(a) - float(b)) > 1e-12
        return str("" if a is None else a) != str("" if b is None else b)

    for key, m in (meta or {}).items():
        if not isinstance(m, dict):
            continue
        old = con.execute(
            "SELECT * FROM field_meta WHERE fund_id=? AND field_key=?",
            (fund_id, key)).fetchone()
        old = dict(old) if old else {}
        new = {
            "source": m.get("source"), "source_url": m.get("source_url"),
            "source_label": m.get("source_label"), "data_date": m.get("data_date"),
            "retrieved_at": m.get("retrieved_at") or stamp,
            "status": m.get("status", "unverified"), "note": m.get("note"),
            "raw_value": m.get("raw_value"), "unit": m.get("unit"),
            "caliber": m.get("caliber"),
        }
        changed = bool(old) and any(_diff(old.get(c), new[c]) for c in compare)
        con.execute(
            "INSERT INTO field_meta(fund_id,field_key,source,source_url,source_label,"
            "data_date,retrieved_at,status,note,raw_value,unit,caliber) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(fund_id,field_key) DO UPDATE SET "
            "source=excluded.source,source_url=excluded.source_url,"
            "source_label=excluded.source_label,data_date=excluded.data_date,"
            "retrieved_at=excluded.retrieved_at,status=excluded.status,note=excluded.note,"
            "raw_value=excluded.raw_value,unit=excluded.unit,caliber=excluded.caliber",
            (fund_id, key, new["source"], new["source_url"], new["source_label"],
             new["data_date"], new["retrieved_at"], new["status"], new["note"],
             new["raw_value"], new["unit"], new["caliber"]),
        )
        if changed or not old:
            con.execute(
                "INSERT INTO field_meta_history(fund_id,fund_code,field_key,source,"
                "source_url,source_label,data_date,retrieved_at,status,note,raw_value,"
                "unit,caliber,prev_source,prev_source_url,prev_raw_value,prev_status,"
                "changed,run_id,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fund_id, fund_code, key, new["source"], new["source_url"],
                 new["source_label"], new["data_date"], new["retrieved_at"],
                 new["status"], new["note"], new["raw_value"], new["unit"],
                 new["caliber"], old.get("source"), old.get("source_url"),
                 old.get("raw_value"), old.get("status"),
                 1 if (old and changed) else 0, run_id, stamp),
            )


FUND_COLUMNS = {
    "display_name": "TEXT", "official_name": "TEXT", "management_company": "TEXT",
    "manager_code": "TEXT", "manager_url": "TEXT", "fund_url": "TEXT",
    "tefas_url": "TEXT", "kap_url": "TEXT", "tefas_status": "TEXT",
}

# V3.3: provenance is no longer just "which site" — it also records the
# verbatim value, the unit and the official calculation caliber.
FIELD_META_COLUMNS = {"raw_value": "TEXT", "unit": "TEXT", "caliber": "TEXT"}


def _ensure_columns(con):
    existing = {r["name"] for r in con.execute("PRAGMA table_info(funds)")}
    for col, typ in FUND_COLUMNS.items():
        if col not in existing:
            con.execute(f"ALTER TABLE funds ADD COLUMN {col} {typ}")
    meta_cols = {r["name"] for r in con.execute("PRAGMA table_info(field_meta)")}
    for col, typ in FIELD_META_COLUMNS.items():
        if col not in meta_cols:
            con.execute(f"ALTER TABLE field_meta ADD COLUMN {col} {typ}")
    nav_cols = {r["name"] for r in con.execute("PRAGMA table_info(nav_history)")}
    if "caliber" not in nav_cols:
        con.execute("ALTER TABLE nav_history ADD COLUMN caliber "
                    "TEXT NOT NULL DEFAULT 'unit_nav'")
    snap_cols = {r["name"] for r in con.execute("PRAGMA table_info(snapshots)")}
    if "version" not in snap_cols:
        con.execute("ALTER TABLE snapshots ADD COLUMN version INTEGER NOT NULL DEFAULT 1")
    if "is_current" not in snap_cols:
        con.execute("ALTER TABLE snapshots ADD COLUMN is_current INTEGER NOT NULL DEFAULT 1")
    if "supersedes_id" not in snap_cols:
        con.execute("ALTER TABLE snapshots ADD COLUMN supersedes_id INTEGER")


def _migrate_fx_caliber(con):
    """V4.3: make ForexBuying (usd_buy) the primary FX column.

    Older databases declared usd_sell NOT NULL and usd_buy nullable. All
    historical rows already carry the official ForexBuying value, so the table
    is rebuilt in place preserving every date/row; no history is dropped.
    """
    cols = {r["name"]: dict(r) for r in con.execute("PRAGMA table_info(fx_rates)")}
    if not cols:
        return
    buy = cols.get("usd_buy") or {}
    sell = cols.get("usd_sell") or {}
    if buy.get("notnull") == 1 and sell.get("notnull", 0) == 0:
        return
    con.execute(
        "CREATE TABLE IF NOT EXISTS fx_rates_v43 ("
        "rate_date TEXT PRIMARY KEY, usd_buy REAL NOT NULL, usd_sell REAL, "
        "unit INTEGER NOT NULL DEFAULT 1, bulletin_no TEXT, "
        "source TEXT NOT NULL DEFAULT 'CBRT', source_url TEXT, "
        "retrieved_at TEXT NOT NULL)"
    )
    con.execute("DELETE FROM fx_rates_v43")
    con.execute(
        "INSERT INTO fx_rates_v43(rate_date,usd_buy,usd_sell,unit,"
        "bulletin_no,source,source_url,retrieved_at) "
        "SELECT rate_date, COALESCE(usd_buy, usd_sell), usd_sell, unit, "
        "bulletin_no, source, source_url, retrieved_at FROM fx_rates"
    )
    con.execute("DROP TABLE fx_rates")
    con.execute("ALTER TABLE fx_rates_v43 RENAME TO fx_rates")
    con.execute("CREATE INDEX IF NOT EXISTS idx_fx_date ON fx_rates(rate_date DESC)")


def _migrate_v33_nav_caliber(con):
    """One-time audit fix for Atlas BRE's mixed-caliber official series.

    The official `fiyat[]` array starts at 1000 and decays to 0.76 before
    2025-04-04, then continues as the real unit price (matching "Son Fiyat"
    and the published 1-year return). Walking backwards from the newest point,
    the first >20% single-day jump marks the caliber break. Older rows are
    MARKED, not deleted: history stays append-only, but the chart must never
    mix the two calibers.
    """
    if get_setting(con, "v33_nav_caliber_fixed"):
        return
    row = con.execute("SELECT id FROM funds WHERE code='BRE'").fetchone()
    if not row:
        set_setting(con, "v33_nav_caliber_fixed", utcnow_iso())
        return
    rows = [dict(r) for r in con.execute(
        "SELECT id,nav_value FROM nav_history WHERE fund_id=? ORDER BY nav_date",
        (row["id"],),
    )]
    cut = 0
    for i in range(len(rows) - 1, 0, -1):
        prev, cur = rows[i - 1]["nav_value"], rows[i]["nav_value"]
        if prev and abs(cur - prev) / prev > C.NAV_CALIBER_BREAK_THRESHOLD:
            cut = i
            break
    marked = 0
    for r in rows[:cut]:
        cur = con.execute(
            "UPDATE nav_history SET caliber='legacy_non_nav' WHERE id=? "
            "AND caliber<>'legacy_non_nav'", (r["id"],))
        marked += cur.rowcount
    con.execute(
        "UPDATE nav_history SET caliber='unit_nav' WHERE fund_id=? AND caliber IS NULL",
        (row["id"],),
    )
    set_setting(con, "v33_nav_caliber_fixed", utcnow_iso())
    set_setting(con, "v33_nav_caliber_excluded", str(marked))


MASTER_COLUMNS = [
    "name", "display_name", "official_name", "management_company", "display_order",
    "primary_source", "nav_source", "manager_code", "manager_url", "fund_url",
    "tefas_url", "kap_url", "tefas_status", "is_active", "updated_at",
]


def _apply_fund_master(con, *, force=False):
    """Keep code / official name / management company / display alias in
    separate columns. Applied once so later manual edits are not overwritten.

    The registered fund name lives in `name`/`official_name`; the short alias
    shown on the dashboard lives ONLY in `display_name`.
    """
    if get_setting(con, "v31_master_applied") and not force:
        return
    now = utcnow_iso()
    for code, cfg in C.MANAGER_URLS.items():
        vals = (
            cfg["official_name"], cfg["display_name"], cfg["official_name"],
            cfg["manager"], cfg["order"], cfg["nav_source"], cfg["nav_source"],
            cfg["nav_source"], cfg["manager_url"], cfg["fund_url"],
            cfg["tefas_url"], cfg["kap_url"], cfg["tefas_status"], 1, now,
        )
        row = con.execute("SELECT id FROM funds WHERE code=?", (code,)).fetchone()
        if row:
            con.execute(
                "UPDATE funds SET " + ",".join(c + "=?" for c in MASTER_COLUMNS) +
                " WHERE id=?",
                (*vals, row["id"]),
            )
        else:
            con.execute(
                "INSERT INTO funds(code," + ",".join(MASTER_COLUMNS) + ",created_at) "
                "VALUES(" + ",".join(["?"] * (len(MASTER_COLUMNS) + 2)) + ")",
                (code, *vals, now),
            )
    set_setting(con, "v31_master_applied", now)


def _dedup_nav(con):
    """One NAV value per fund per valuation date.

    V3.1 initially wrote two spellings of the same manager name (e.g.
    'Rota Portfoy' from the collector and 'Rota Portföy' from the seed),
    which slipped past UNIQUE(fund_id, nav_date, source). Normalise the label,
    remove the duplicates and enforce a stronger constraint from now on.
    """
    con.execute(
        "DELETE FROM nav_history WHERE id NOT IN "
        "(SELECT MIN(id) FROM nav_history GROUP BY fund_id, nav_date)"
    )
    for code, label in C.NAV_SOURCE_LABELS.items():
        con.execute(
            "UPDATE nav_history SET source=? WHERE fund_id="
            "(SELECT id FROM funds WHERE code=?)", (label, code),
        )
    con.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_nav_fund_date "
        "ON nav_history(fund_id, nav_date)"
    )


def _apply_official_links(con):
    """One-time correction of verified official entry URLs. Runs once so a
    user's later manual edits in Data Management are never overwritten."""
    if get_setting(con, "v31_links_verified"):
        return
    now = utcnow_iso()
    for code, cfg in C.MANAGER_URLS.items():
        con.execute(
            "UPDATE funds SET manager_url=?,fund_url=?,tefas_url=?,kap_url=?,"
            "tefas_status=?,updated_at=? WHERE code=?",
            (cfg["manager_url"], cfg["fund_url"], cfg["tefas_url"],
             cfg["kap_url"], cfg["tefas_status"], now, code),
        )
    set_setting(con, "v31_links_verified", now)


def _migrate_v32(con):
    """V3.2: separate 'official page read OK' from 'database really changed'.

    V3.1 wrote `settings.last_success_at` from `fresh = ok - no_data`, so a run
    that read three official pages but inserted ZERO rows still advanced the
    system update clock. That produced exactly the reported symptom: the date
    changed while fund values did not.

    One-time repair, derived only from the existing real run logs (no invented
    timestamps): clear the inflated clock, then backfill per-fund collection
    state from what those runs actually recorded.
    """
    if get_setting(con, "v32_time_semantics"):
        return
    now = utcnow_iso()

    # Seed loading is initialisation, NOT a successful automatic collection.
    seeded_at = get_setting(con, "v31_seeded")
    if seeded_at and not get_setting(con, "seed_loaded_at"):
        set_setting(con, "seed_loaded_at", seeded_at)

    last_write_at = None
    for run in con.execute(
        "SELECT id,finished_at,details FROM update_runs ORDER BY rowid"
    ):
        finished = run["finished_at"]
        if not finished:
            continue
        try:
            payload = json.loads(run["details"] or "{}")
        except (ValueError, TypeError):
            continue
        # V3.0 stored a bare list; V3.1+ stores {"results": [...]}.
        items = payload.get("results", []) if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict) or not item.get("code"):
                continue
            row = con.execute("SELECT id FROM funds WHERE code=?",
                              (item["code"],)).fetchone()
            if not row:
                continue
            fid = row["id"]
            status = item.get("status") or ("failed" if not item.get("ok") else "unchanged")
            attempt = {
                "updated": "updated", "unchanged": "unchanged",
                "no_data": "not_published", "failed": "failed",
            }.get(status, "failed")
            wrote = bool(item.get("new_snapshot")) or (item.get("nav_added") or 0) > 0
            con.execute(
                "INSERT INTO fund_collection_status(fund_id,total_attempts) VALUES(?,0) "
                "ON CONFLICT(fund_id) DO NOTHING", (fid,),
            )
            con.execute(
                "UPDATE fund_collection_status SET "
                "last_attempt_at=?,last_attempt_status=?,last_attempt_run_id=?,"
                "total_attempts=total_attempts+1,"
                "total_successes=total_successes+?,total_failures=total_failures+?,"
                "total_writes=total_writes+?,"
                "last_success_at=COALESCE(?,last_success_at),"
                "last_write_at=COALESCE(?,last_write_at),"
                "last_data_date=COALESCE(?,last_data_date),"
                "written_nav_points=written_nav_points+?,"
                "last_message=? WHERE fund_id=?",
                (finished, attempt, run["id"],
                 1 if item.get("ok") else 0, 0 if item.get("ok") else 1,
                 1 if wrote else 0,
                 finished if item.get("ok") and attempt in ("updated", "unchanged") else None,
                 finished if wrote else None,
                 item.get("data_date") if wrote else None,
                 item.get("nav_added") or 0,
                 "由 V3.1 真实运行日志回填（" + attempt + "）", fid),
            )
            if wrote:
                last_write_at = finished

    # The only honest value for the global clock is the last run that REALLY
    # wrote business data. If no such run exists, it stays absent -> "—".
    con.execute("DELETE FROM settings WHERE key='last_success_at'")
    if last_write_at:
        set_setting(con, "last_success_at", last_write_at)
    set_setting(con, "v32_time_semantics", now)


def init_db(force: bool = False) -> dict:
    """Create/migrate the schema and load the V3.1 verified official snapshot.

    Existing history is NEVER deleted unless force=True is explicitly passed.
    """
    with db() as con:
        con.executescript(C.SCHEMA_PATH.read_text(encoding="utf-8"))
        _ensure_columns(con)
        _migrate_fx_caliber(con)

        if force:
            for table in ("snapshots", "nav_history", "overrides", "field_locks",
                          "field_meta", "funds", "update_runs", "settings",
                          "fund_collection_status", "history_archive",
                          "collection_events", "field_meta_history"):
                con.execute(f"DELETE FROM {table}")

        _apply_fund_master(con, force=force)
        _apply_official_links(con)
        _dedup_nav(con)
        _migrate_v33_nav_caliber(con)
        _migrate_v32(con)

        if get_setting(con, "v31_seeded") and not force:
            from app.archive import backfill_archive
            archive_stats = backfill_archive(con)
            return {"created": False, "funds": len(C.MANAGER_URLS),
                    "nav_rows": 0, "db": str(C.DB_PATH), "version": "4.3",
                    "archive": archive_stats}

        seed = json.loads(C.SEED_PATH.read_text(encoding="utf-8"))
        stamp = normalize_utc(seed["retrieved_at"])
        nav_rows = 0
        for f in seed["funds"]:
            row = con.execute("SELECT id FROM funds WHERE code=?", (f["code"],)).fetchone()
            if not row:
                continue
            fid = row["id"]
            sid = insert_snapshot(
                con, fid, f, data_date=f["data_date"], source=f["source"],
                origin="seed", retrieved_at=stamp,
            )
            insert_allocations(con, sid, f.get("allocation", []))
            write_field_meta(con, fid, f.get("field_meta", {}), stamp)

        if C.SEED_NAV_PATH.exists():
            nav = json.loads(C.SEED_NAV_PATH.read_text(encoding="utf-8"))
            for code, rows in nav.get("series", {}).items():
                row = con.execute("SELECT id FROM funds WHERE code=?", (code,)).fetchone()
                if not row:
                    continue
                src = C.MANAGER_URLS[code]["manager"]
                for r in rows:
                    cur = con.execute(
                        "INSERT OR IGNORE INTO nav_history(fund_id,nav_date,nav_value,"
                        "source,origin,retrieved_at) VALUES(?,?,?,?,?,?)",
                        (row["id"], r["date"], r["value"], src, "seed", stamp),
                    )
                    nav_rows += cur.rowcount

        set_setting(con, "v31_seeded", stamp)
        # V3.2: loading seed data is NOT a successful collection. The global
        # update clock is only advanced by run_update() after a real DB write.
        if not get_setting(con, "seed_loaded_at"):
            set_setting(con, "seed_loaded_at", stamp)
        con.execute(
            "INSERT INTO update_runs(id,started_at,finished_at,status,trigger,funds_ok,"
            "funds_failed,message,details) VALUES(?,?,?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), stamp, stamp, "seed", "init", len(seed["funds"]), 0,
             "V3.1 初始化：四家管理公司官网实际核查录入；TEFAS 仅保留入口，未确认为有效来源",
             json.dumps({"note": "v31 seed", "nav_rows": nav_rows}, ensure_ascii=False)),
        )
        from app.archive import backfill_archive
        archive_stats = backfill_archive(con)
        return {"created": True, "funds": len(seed["funds"]),
                "nav_rows": nav_rows, "db": str(C.DB_PATH), "version": "4.3",
                "archive": archive_stats}

-- Turkey Fund Monitor V3.2 — SQLite schema
-- Monetary values are REAL numbers, never formatted strings.
-- Return values are percentage numbers, e.g. -0.0061 means -0,0061%.
-- NULL means "not available" and is rendered as an em dash on the page.
PRAGMA foreign_keys = ON;

-- V3.1: code / official name / management company / display short name are
-- stored in separate columns. A display alias NEVER overwrites the official
-- registered fund name.
CREATE TABLE IF NOT EXISTS funds (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL,        -- official registered fund name
    display_name        TEXT,                 -- short name used on the dashboard
    official_name       TEXT,                 -- explicit copy of the full name
    management_company  TEXT,
    display_order       INTEGER NOT NULL DEFAULT 0,
    primary_source      TEXT NOT NULL DEFAULT 'tefas',
    nav_source          TEXT NOT NULL DEFAULT 'tefas',
    manager_code        TEXT,                 -- rota | anatolia | atlas | qinvest
    manager_url         TEXT,                 -- official company site
    fund_url            TEXT,                 -- official fund page
    tefas_url           TEXT,                 -- TEFAS entry (NOT a confirmed source)
    kap_url             TEXT,                 -- KAP fund or company disclosure page
    tefas_status        TEXT,                 -- honest availability note
    is_active           INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

-- Pure append-only snapshots. A new day NEVER overwrites an older row.
CREATE TABLE IF NOT EXISTS snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_id         INTEGER NOT NULL REFERENCES funds(id) ON DELETE CASCADE,
    data_date       TEXT NOT NULL,        -- fund's own valuation date YYYY-MM-DD
    retrieved_at    TEXT NOT NULL,        -- when the system obtained it (ISO8601 UTC)
    run_id          TEXT,
    source          TEXT NOT NULL,
    origin          TEXT NOT NULL DEFAULT 'auto',  -- auto | manual | import | seed
    last_price      REAL,
    shares          REAL,
    total_value     REAL,
    investors       INTEGER,
    market_share    REAL,
    category_degree TEXT,
    daily_return    REAL,
    monthly_return  REAL,
    ytd_return      REAL,
    yearly_return   REAL,
    qc_flags        TEXT,
    -- V4.2: append-only versioning. A same-day official correction is written
    -- as a NEW row with version+1; the old row stays and is marked
    -- is_current=0 / superseded. Nothing is ever overwritten or deleted.
    version         INTEGER NOT NULL DEFAULT 1,
    is_current      INTEGER NOT NULL DEFAULT 1,
    supersedes_id   INTEGER
);
CREATE INDEX IF NOT EXISTS idx_snap_fund_date
    ON snapshots(fund_id, data_date DESC, id DESC);

CREATE TABLE IF NOT EXISTS allocations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id  INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    asset_class  TEXT NOT NULL,           -- exact wording from the source site
    percentage   REAL NOT NULL,
    color        TEXT,
    sort_order   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_alloc_snapshot ON allocations(snapshot_id);

-- Historical NAV: one row per (fund, valuation date); INSERT OR IGNORE only.
-- nav_date is the valuation date of that price, never the collection time.
-- init_db() additionally enforces UNIQUE(fund_id, nav_date) after normalising
-- the source label, so two spellings of one manager cannot duplicate a day.
CREATE TABLE IF NOT EXISTS nav_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_id       INTEGER NOT NULL REFERENCES funds(id) ON DELETE CASCADE,
    nav_date      TEXT NOT NULL,
    nav_value     REAL NOT NULL,
    source        TEXT NOT NULL,
    origin        TEXT NOT NULL DEFAULT 'auto',
    retrieved_at  TEXT NOT NULL,
    -- V3.3: 'unit_nav' = genuine unit price (only these are charted);
    -- 'legacy_non_nav' = older official rows in a DIFFERENT caliber, kept
    -- for audit but never mixed into the unit-NAV curve.
    caliber       TEXT NOT NULL DEFAULT 'unit_nav',
    UNIQUE(fund_id, nav_date, source)
);
CREATE INDEX IF NOT EXISTS idx_nav_fund_date ON nav_history(fund_id, nav_date DESC);

-- V3.1: per-field provenance. Every displayed field records its own source,
-- source URL, original label/wording, valuation date, collection time and
-- status. Two sources with different periods are NEVER merged silently.
CREATE TABLE IF NOT EXISTS field_meta (
    fund_id       INTEGER NOT NULL REFERENCES funds(id) ON DELETE CASCADE,
    field_key     TEXT NOT NULL,
    source        TEXT,
    source_url    TEXT,
    source_label  TEXT,                   -- original wording, e.g. "Son 1 Ay Getirisi"
    data_date     TEXT,                   -- valuation date of THIS field
    retrieved_at  TEXT,                   -- collection time (UTC ISO)
    status        TEXT NOT NULL DEFAULT 'unverified',
    -- ok | not_disclosed | unavailable | manual | import | unverified
    note          TEXT,
    -- V3.3: every collected field records its ORIGINAL wording, value, unit
    -- and calculation caliber so it can be reconciled against the official page.
    raw_value     TEXT,                   -- verbatim string from the official site
    unit          TEXT,                   -- TL | % | 份 | 人 | ...
    caliber       TEXT,                   -- official label / period / basis
    PRIMARY KEY(fund_id, field_key)
);

CREATE TABLE IF NOT EXISTS overrides (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_id     INTEGER NOT NULL REFERENCES funds(id) ON DELETE CASCADE,
    field_key   TEXT NOT NULL,
    value       TEXT,
    updated_at  TEXT NOT NULL,
    note        TEXT,
    UNIQUE(fund_id, field_key)
);

CREATE TABLE IF NOT EXISTS field_locks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_id     INTEGER NOT NULL REFERENCES funds(id) ON DELETE CASCADE,
    field_key   TEXT NOT NULL,
    locked_at   TEXT NOT NULL,
    UNIQUE(fund_id, field_key)
);

CREATE TABLE IF NOT EXISTS update_runs (
    id            TEXT PRIMARY KEY,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL,
    trigger       TEXT NOT NULL,
    funds_ok      INTEGER NOT NULL DEFAULT 0,
    funds_failed  INTEGER NOT NULL DEFAULT 0,
    message       TEXT,
    details       TEXT
);

-- V3.2: collection truth, recorded PER FUND after every attempt.
-- last_success_at = last time the official site was actually read and a
--   verifiable valuation date was obtained (may still be `unchanged`).
-- last_write_at   = last time business data really changed in this database
--   (new snapshot, new allocation, or newly inserted NAV points).
-- These are deliberately separate: a successful page read with no new data
-- must NEVER advance the system update clock.
CREATE TABLE IF NOT EXISTS fund_collection_status (
    fund_id              INTEGER PRIMARY KEY REFERENCES funds(id) ON DELETE CASCADE,
    last_attempt_at      TEXT,          -- UTC ISO of the most recent attempt
    last_attempt_status  TEXT,          -- updated | unchanged | not_published | failed
    last_attempt_run_id  TEXT,
    last_success_at      TEXT,          -- UTC ISO of last successful official read
    last_write_at        TEXT,          -- UTC ISO of last real database write
    last_data_date       TEXT,          -- valuation date of the last WRITTEN snapshot
    last_source          TEXT,
    last_source_url      TEXT,
    last_error           TEXT,
    last_message         TEXT,
    written_snapshot_id  INTEGER,
    written_nav_points   INTEGER NOT NULL DEFAULT 0,
    total_attempts       INTEGER NOT NULL DEFAULT 0,
    total_successes      INTEGER NOT NULL DEFAULT 0,
    total_writes         INTEGER NOT NULL DEFAULT 0,
    total_failures       INTEGER NOT NULL DEFAULT 0
);

-- V3.4: CBRT official USD/TRY fixing, one row per published business day.
-- usd_sell = Döviz Satış (ForexSelling). usd_buy = Döviz Alış, kept only for
-- audit; the dashboard always uses the selling rate. rate_date is the CBRT
-- bulletin date (Istanbul), NEVER the Beijing calendar date.
CREATE TABLE IF NOT EXISTS fx_rates (
    rate_date    TEXT PRIMARY KEY,          -- YYYY-MM-DD, CBRT bulletin date
    usd_buy      REAL NOT NULL,             -- authoritative: ForexBuying (Döviz Alış)
    usd_sell     REAL,                      -- secondary audit only: ForexSelling
    unit         INTEGER NOT NULL DEFAULT 1,
    bulletin_no  TEXT,
    source       TEXT NOT NULL DEFAULT 'CBRT',
    source_url   TEXT,
    retrieved_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fx_date ON fx_rates(rate_date DESC);

CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- ============================================================================
-- V4.2 完整历史数据档案 / Append-only historical archive
-- ============================================================================
-- 1) Field-level archive: one row per fund / field / data_date / version.
--    - record_type = original   : first recorded value for this fund+field+date
--                    correction : value changed for the same fund+field+date
--                    recheck    : collection succeeded, value UNCHANGED (audit)
--    - is_current = 1           : the effective version for this fund+field+date
--    - status = effective | superseded | confirmed
--    Old versions are NEVER overwritten: a correction inserts a new row and
--    marks the previous current row superseded.
CREATE TABLE IF NOT EXISTS history_archive (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_id          INTEGER NOT NULL REFERENCES funds(id) ON DELETE CASCADE,
    fund_code        TEXT NOT NULL,
    field_key        TEXT NOT NULL,
    raw_value        TEXT,               -- verbatim string from official source
    normalized_value REAL,               -- parsed numeric value (TRUE number)
    text_value       TEXT,               -- text fields / allocation JSON
    unit             TEXT,               -- TL | % | 份 | 人 | ...
    data_date        TEXT,               -- valuation date of this value
    source           TEXT,               -- source institution / site
    source_label     TEXT,               -- official field wording
    caliber          TEXT,               -- official label / period / basis
    retrieved_at     TEXT NOT NULL,      -- actual collection time (UTC ISO)
    run_id           TEXT,
    origin           TEXT NOT NULL DEFAULT 'auto',   -- auto|manual|import|seed
    version          INTEGER NOT NULL DEFAULT 1,     -- per fund+field+data_date
    record_type      TEXT NOT NULL DEFAULT 'original', -- original|correction|recheck
    is_current       INTEGER NOT NULL DEFAULT 1,
    status           TEXT NOT NULL DEFAULT 'effective', -- effective|superseded|confirmed
    changed          INTEGER NOT NULL DEFAULT 0,     -- 1 when value differs from prev
    supersedes_id    INTEGER,            -- previous version row id
    note             TEXT,
    qc_flags         TEXT
);
CREATE INDEX IF NOT EXISTS idx_archive_fund_field_date
    ON history_archive(fund_id, field_key, data_date, version);
CREATE INDEX IF NOT EXISTS idx_archive_fund_date
    ON history_archive(fund_id, data_date DESC);
CREATE INDEX IF NOT EXISTS idx_archive_field
    ON history_archive(field_key, data_date DESC);
CREATE INDEX IF NOT EXISTS idx_archive_retrieved
    ON history_archive(retrieved_at DESC);
CREATE INDEX IF NOT EXISTS idx_archive_current
    ON history_archive(is_current, status);

-- 2) Collection event log: EVERY attempt leaves a trace, including successful
--    reads where values did not change and failures with the real reason.
--    A failure row NEVER contains fabricated business values.
CREATE TABLE IF NOT EXISTS collection_events (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           TEXT,
    module           TEXT NOT NULL DEFAULT 'funds',  -- funds|fx|news
    fund_id          INTEGER REFERENCES funds(id) ON DELETE SET NULL,
    fund_code        TEXT,
    attempt_at       TEXT NOT NULL,
    status           TEXT NOT NULL,   -- updated|unchanged|not_published|failed|ok
    data_date        TEXT,
    source           TEXT,
    source_url       TEXT,
    fields_collected INTEGER NOT NULL DEFAULT 0,
    fields_changed   INTEGER NOT NULL DEFAULT 0,
    nav_points_added INTEGER NOT NULL DEFAULT 0,
    snapshot_id      INTEGER,
    error            TEXT,
    message          TEXT,
    details          TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_fund_time
    ON collection_events(fund_code, attempt_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_run ON collection_events(run_id);
CREATE INDEX IF NOT EXISTS idx_events_module_time
    ON collection_events(module, attempt_at DESC);

-- 3) Provenance history: append-only record of every field_meta change.
--    Current provenance stays in field_meta; every change (including source
--    switches and corrections) is preserved here with before/after values.
CREATE TABLE IF NOT EXISTS field_meta_history (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_id        INTEGER NOT NULL REFERENCES funds(id) ON DELETE CASCADE,
    fund_code      TEXT,
    field_key      TEXT NOT NULL,
    source         TEXT,
    source_url     TEXT,
    source_label   TEXT,
    data_date      TEXT,
    retrieved_at   TEXT,
    status         TEXT,
    note           TEXT,
    raw_value      TEXT,
    unit           TEXT,
    caliber        TEXT,
    prev_source    TEXT,
    prev_source_url TEXT,
    prev_raw_value TEXT,
    prev_status    TEXT,
    changed        INTEGER NOT NULL DEFAULT 0,
    run_id         TEXT,
    recorded_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_meta_hist_fund_field
    ON field_meta_history(fund_id, field_key, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_meta_hist_time
    ON field_meta_history(recorded_at DESC);

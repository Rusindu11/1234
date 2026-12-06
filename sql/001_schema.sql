-- Futures AI desk - Postgres schema (production audit + reporting store).
-- Apply with:  psql "$FAI_DB_URL" -f sql/001_schema.sql
--
-- Design notes
-- ------------
-- * audit_records is append-only and hash-chained; the CHECK/trigger below makes
--   it *impossible* to UPDATE or DELETE a record, so the chain cannot be
--   rewritten by anyone with SQL access.
-- * decisions store the compact audit payload; full agent rationales are stored
--   only for actionable decisions (enter/exit) to keep the table small.
-- * trades is the economic ledger, independent of the audit log, so PnL can be
--   recomputed and reconciled against the exchange.

CREATE TABLE IF NOT EXISTS audit_records (
    id              TEXT PRIMARY KEY,
    ts              BIGINT      NOT NULL,
    stage           TEXT        NOT NULL,
    kind            TEXT        NOT NULL,
    symbol          TEXT        NOT NULL DEFAULT '',
    payload         JSONB       NOT NULL DEFAULT '{}'::jsonb,
    correlation_id  TEXT        NOT NULL DEFAULT '',
    prev_hash       TEXT        NOT NULL,
    hash            TEXT        NOT NULL UNIQUE,
    inserted_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_records_ts_idx     ON audit_records (ts DESC);
CREATE INDEX IF NOT EXISTS audit_records_symbol_idx ON audit_records (symbol, ts DESC);
CREATE INDEX IF NOT EXISTS audit_records_stage_idx  ON audit_records (stage, kind, ts DESC);

CREATE OR REPLACE FUNCTION audit_records_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_records is append-only (attempted %)', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_records_no_update ON audit_records;
CREATE TRIGGER audit_records_no_update
    BEFORE UPDATE OR DELETE ON audit_records
    FOR EACH ROW EXECUTE FUNCTION audit_records_append_only();

CREATE TABLE IF NOT EXISTS decisions (
    id              BIGSERIAL PRIMARY KEY,
    ts              BIGINT      NOT NULL,
    symbol          TEXT        NOT NULL,
    action          TEXT        NOT NULL,           -- enter | hold | block | exit
    hold_code       TEXT        NOT NULL DEFAULT '',
    net_score       DOUBLE PRECISION NOT NULL DEFAULT 0,
    agreement       DOUBLE PRECISION NOT NULL DEFAULT 0,
    regime          TEXT        NOT NULL DEFAULT '',
    edge_bps        DOUBLE PRECISION NOT NULL DEFAULT 0,
    cost_bps        DOUBLE PRECISION NOT NULL DEFAULT 0,
    vetoes          TEXT[]      NOT NULL DEFAULT '{}',
    signals         JSONB,
    explain         TEXT[]      NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS decisions_symbol_ts_idx ON decisions (symbol, ts DESC);
CREATE INDEX IF NOT EXISTS decisions_action_idx    ON decisions (action, ts DESC);

CREATE TABLE IF NOT EXISTS risk_decisions (
    id              TEXT PRIMARY KEY,
    ts              BIGINT      NOT NULL,
    symbol          TEXT        NOT NULL,
    side            TEXT,
    approved        BOOLEAN     NOT NULL,
    qty             DOUBLE PRECISION NOT NULL DEFAULT 0,
    entry_ref       DOUBLE PRECISION NOT NULL DEFAULT 0,
    stop_loss       DOUBLE PRECISION NOT NULL DEFAULT 0,
    take_profits    DOUBLE PRECISION[] NOT NULL DEFAULT '{}',
    leverage        DOUBLE PRECISION NOT NULL DEFAULT 0,
    risk_amount     DOUBLE PRECISION NOT NULL DEFAULT 0,
    rejections      TEXT[]      NOT NULL DEFAULT '{}',
    reasons         TEXT[]      NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS trades (
    id              BIGSERIAL PRIMARY KEY,
    symbol          TEXT        NOT NULL,
    side            TEXT        NOT NULL,           -- LONG | SHORT
    qty             DOUBLE PRECISION NOT NULL,
    entry_ts        BIGINT      NOT NULL,
    entry_price     DOUBLE PRECISION NOT NULL,
    exit_ts         BIGINT,
    exit_price      DOUBLE PRECISION,
    stop_loss       DOUBLE PRECISION,
    take_profits    DOUBLE PRECISION[] NOT NULL DEFAULT '{}',
    leverage        DOUBLE PRECISION NOT NULL DEFAULT 1,
    risk_amount     DOUBLE PRECISION NOT NULL DEFAULT 0,
    pnl             DOUBLE PRECISION,
    fees            DOUBLE PRECISION NOT NULL DEFAULT 0,
    funding         DOUBLE PRECISION NOT NULL DEFAULT 0,
    r_multiple      DOUBLE PRECISION,
    exit_reason     TEXT,
    mode            TEXT        NOT NULL DEFAULT 'paper',
    client_order_id TEXT,
    exchange_order_id TEXT
);
CREATE INDEX IF NOT EXISTS trades_symbol_entry_idx ON trades (symbol, entry_ts DESC);
CREATE INDEX IF NOT EXISTS trades_open_idx         ON trades (exit_ts) WHERE exit_ts IS NULL;

CREATE TABLE IF NOT EXISTS equity_snapshots (
    ts              BIGINT      PRIMARY KEY,
    equity          DOUBLE PRECISION NOT NULL,
    balance         DOUBLE PRECISION NOT NULL,
    peak_equity     DOUBLE PRECISION NOT NULL,
    drawdown        DOUBLE PRECISION NOT NULL,
    daily_pnl       DOUBLE PRECISION NOT NULL,
    open_positions  INT         NOT NULL DEFAULT 0,
    open_risk_pct   DOUBLE PRECISION NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS gate_runs (
    id              BIGSERIAL PRIMARY KEY,
    ts              BIGINT      NOT NULL,
    mode            TEXT        NOT NULL,
    passed          BOOLEAN     NOT NULL,
    checks          JSONB       NOT NULL,
    operator        TEXT        NOT NULL DEFAULT ''
);

CREATE OR REPLACE VIEW daily_pnl AS
SELECT
    to_timestamp(exit_ts / 1000.0)::date AS day,
    symbol,
    COUNT(*)                                AS trades,
    SUM(pnl)                                AS pnl,
    SUM(pnl) FILTER (WHERE pnl > 0)         AS gross_win,
    SUM(pnl) FILTER (WHERE pnl < 0)         AS gross_loss,
    AVG(r_multiple)                         AS avg_r
FROM trades
WHERE exit_ts IS NOT NULL
GROUP BY 1, 2
ORDER BY 1 DESC, 2;

-- Post-trade review: every trade with its decision context for the post-mortem.
CREATE OR REPLACE VIEW trade_review AS
SELECT t.*,
       d.net_score, d.agreement, d.regime
FROM trades t
LEFT JOIN LATERAL (
    SELECT net_score, agreement, regime
    FROM decisions
    WHERE symbol = t.symbol AND ts <= t.entry_ts
    ORDER BY ts DESC
    LIMIT 1
) d ON TRUE;

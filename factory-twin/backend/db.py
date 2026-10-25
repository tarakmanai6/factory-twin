"""PostgreSQL persistence (psycopg 3 + connection pool)."""
import os

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://twin:twin@localhost:5432/twin")

SCHEMA = """
CREATE TABLE IF NOT EXISTS scenarios (
    id          SERIAL PRIMARY KEY,
    key         TEXT UNIQUE,                  -- set for built-in scenarios
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    config      JSONB NOT NULL,
    builtin     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS live_runs (
    id          SERIAL PRIMARY KEY,
    scenario    TEXT NOT NULL,
    config      JSONB NOT NULL,
    seed        INTEGER NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at    TIMESTAMPTZ,
    final_kpis  JSONB
);

CREATE TABLE IF NOT EXISTS live_snapshots (      -- production history, one row per 10 simulated minutes
    run_id      INTEGER NOT NULL REFERENCES live_runs(id) ON DELETE CASCADE,
    sim_t       DOUBLE PRECISION NOT NULL,
    completed   INTEGER NOT NULL,
    throughput_h INTEGER NOT NULL,
    wip         INTEGER NOT NULL,
    energy_kwh  DOUBLE PRECISION NOT NULL,
    queues      JSONB NOT NULL,
    states      JSONB NOT NULL,
    availability JSONB NOT NULL,
    PRIMARY KEY (run_id, sim_t)
);

CREATE TABLE IF NOT EXISTS live_events (
    id          BIGSERIAL PRIMARY KEY,
    run_id      INTEGER NOT NULL REFERENCES live_runs(id) ON DELETE CASCADE,
    sim_t       DOUBLE PRECISION NOT NULL,
    kind        TEXT NOT NULL,                -- failure | repaired | maintenance | stopped | operator | anomaly
    machine     TEXT,
    message     TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_events_run ON live_events (run_id, id DESC);

CREATE TABLE IF NOT EXISTS experiments (
    id          SERIAL PRIMARY KEY,
    kind        TEXT NOT NULL,                -- compare | optimize | anomaly_eval
    title       TEXT NOT NULL,
    params      JSONB NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued',   -- queued | running | done | failed
    progress    REAL NOT NULL DEFAULT 0,
    result      JSONB,
    error       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);
"""

pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=8, open=False,
                      kwargs={"row_factory": dict_row, "autocommit": True})


def init_db():
    pool.open(wait=True, timeout=60)
    with pool.connection() as c:
        c.execute(SCHEMA)


def query(sql, args=None, one=False):
    with pool.connection() as c:
        cur = c.execute(sql, args)
        rows = cur.fetchall() if cur.description else []
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=None):
    with pool.connection() as c:
        c.execute(sql, args)


def executemany(sql, rows):
    if not rows:
        return
    with pool.connection() as c, c.cursor() as cur:
        cur.executemany(sql, rows)


__all__ = ["Jsonb", "init_db", "query", "execute", "executemany", "pool"]

"""
SQLite database layer for n8monitor.
WAL mode, busy_timeout, parameterized queries.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;

CREATE TABLE IF NOT EXISTS ping_samples (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           INTEGER NOT NULL,
    target_name  TEXT    NOT NULL,
    target_host  TEXT    NOT NULL,
    success      INTEGER NOT NULL,
    sent         INTEGER NOT NULL,
    received     INTEGER NOT NULL,
    loss_pct     REAL    NOT NULL,
    rtt_min_ms   REAL,
    rtt_avg_ms   REAL,
    rtt_max_ms   REAL,
    error        TEXT,
    raw_text     TEXT
);

CREATE INDEX IF NOT EXISTS idx_ping_target_ts ON ping_samples (target_name, ts);
CREATE INDEX IF NOT EXISTS idx_ping_ts        ON ping_samples (ts);

CREATE TABLE IF NOT EXISTS alert_state (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    target_name          TEXT    NOT NULL,
    rule_name            TEXT    NOT NULL,
    is_active            INTEGER NOT NULL DEFAULT 0,
    last_change_ts       INTEGER,
    last_sent_ts         INTEGER,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    UNIQUE (target_name, rule_name)
);

CREATE TABLE IF NOT EXISTS alert_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           INTEGER NOT NULL,
    target_name  TEXT    NOT NULL,
    rule_name    TEXT    NOT NULL,
    event_type   TEXT    NOT NULL,
    details_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_alert_target_ts ON alert_events (target_name, ts);
CREATE INDEX IF NOT EXISTS idx_alert_ts        ON alert_events (ts);
"""


def init_db(db_path: str) -> None:
    """Initialize the database schema."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        logger.info("Database initialized at %s", db_path)
    finally:
        conn.close()


@contextmanager
def get_conn(db_path: str) -> Generator[sqlite3.Connection, None, None]:
    """Context manager providing a WAL-enabled connection."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def insert_ping_sample(db_path: str, sample: dict) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ping_samples
                (ts, target_name, target_host, success, sent, received,
                 loss_pct, rtt_min_ms, rtt_avg_ms, rtt_max_ms, error, raw_text)
            VALUES
                (:ts, :target_name, :target_host, :success, :sent, :received,
                 :loss_pct, :rtt_min_ms, :rtt_avg_ms, :rtt_max_ms, :error, :raw_text)
            """,
            sample,
        )


def get_latest_per_target(db_path: str) -> list[dict]:
    """Return the most recent ping sample for each target."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT p.*
            FROM ping_samples p
            INNER JOIN (
                SELECT target_name, MAX(ts) AS max_ts
                FROM ping_samples
                GROUP BY target_name
            ) latest ON p.target_name = latest.target_name AND p.ts = latest.max_ts
            ORDER BY p.target_name
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_ping_history(
    db_path: str,
    target: Optional[str] = None,
    from_ts: Optional[int] = None,
    to_ts: Optional[int] = None,
    failures_only: bool = False,
    limit: int = 1000,
) -> list[dict]:
    query = "SELECT * FROM ping_samples WHERE 1=1"
    params: list = []
    if target:
        query += " AND target_name = ?"
        params.append(target)
    if from_ts is not None:
        query += " AND ts >= ?"
        params.append(from_ts)
    if to_ts is not None:
        query += " AND ts <= ?"
        params.append(to_ts)
    if failures_only:
        query += " AND success = 0"
    query += " ORDER BY ts DESC LIMIT ?"
    params.append(limit)
    with get_conn(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def get_ping_series(
    db_path: str,
    target: Optional[str] = None,
    from_ts: Optional[int] = None,
    to_ts: Optional[int] = None,
    bucket_seconds: int = 60,
) -> list[dict]:
    """Return downsampled time-series aggregated by bucket_seconds."""
    query = """
        SELECT
            (ts / ?) * ? AS bucket_ts,
            target_name,
            COUNT(*) AS total,
            SUM(success) AS successes,
            AVG(loss_pct) AS avg_loss_pct,
            AVG(rtt_avg_ms) AS avg_rtt_ms,
            MIN(rtt_min_ms) AS min_rtt_ms,
            MAX(rtt_max_ms) AS max_rtt_ms
        FROM ping_samples
        WHERE 1=1
    """
    params: list = [bucket_seconds, bucket_seconds]
    if target:
        query += " AND target_name = ?"
        params.append(target)
    if from_ts is not None:
        query += " AND ts >= ?"
        params.append(from_ts)
    if to_ts is not None:
        query += " AND ts <= ?"
        params.append(to_ts)
    query += " GROUP BY bucket_ts, target_name ORDER BY bucket_ts ASC"
    with get_conn(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def get_alert_events(
    db_path: str,
    target: Optional[str] = None,
    from_ts: Optional[int] = None,
    to_ts: Optional[int] = None,
    limit: int = 500,
) -> list[dict]:
    query = "SELECT * FROM alert_events WHERE 1=1"
    params: list = []
    if target:
        query += " AND target_name = ?"
        params.append(target)
    if from_ts is not None:
        query += " AND ts >= ?"
        params.append(from_ts)
    if to_ts is not None:
        query += " AND ts <= ?"
        params.append(to_ts)
    query += " ORDER BY ts DESC LIMIT ?"
    params.append(limit)
    with get_conn(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def get_active_alerts(db_path: str) -> list[dict]:
    """Return all currently active alert states."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM alert_state WHERE is_active = 1"
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_alert_state(db_path: str, state: dict) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO alert_state
                (target_name, rule_name, is_active, last_change_ts, last_sent_ts, consecutive_failures)
            VALUES
                (:target_name, :rule_name, :is_active, :last_change_ts, :last_sent_ts, :consecutive_failures)
            ON CONFLICT(target_name, rule_name) DO UPDATE SET
                is_active            = excluded.is_active,
                last_change_ts       = excluded.last_change_ts,
                last_sent_ts         = excluded.last_sent_ts,
                consecutive_failures = excluded.consecutive_failures
            """,
            state,
        )


def get_alert_state(db_path: str, target_name: str, rule_name: str) -> Optional[dict]:
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM alert_state WHERE target_name = ? AND rule_name = ?",
            (target_name, rule_name),
        ).fetchone()
    return dict(row) if row else None


def insert_alert_event(db_path: str, event: dict) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO alert_events (ts, target_name, rule_name, event_type, details_json)
            VALUES (:ts, :target_name, :rule_name, :event_type, :details_json)
            """,
            event,
        )


def delete_old_ping_samples(db_path: str, retention_days: int) -> int:
    cutoff = int(time.time()) - retention_days * 86400
    with get_conn(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM ping_samples WHERE ts < ?", (cutoff,)
        )
        deleted = cursor.rowcount
    if deleted:
        logger.info("Deleted %d old ping samples (retention %d days)", deleted, retention_days)
    return deleted

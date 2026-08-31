"""A minimal SQLite record of every triage, for the 'tickets processed' view.

Design rule: logging must never be able to fail a triage. Every function here
swallows its own errors and reports them to the log, because a locked or
unwritable database is not a reason to drop a customer's support request.
"""

import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .models import TicketIn, TriageOut

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = "./triage_log.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS triage_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at     TEXT    NOT NULL,
    customer_email TEXT    NOT NULL,
    company        TEXT,
    instrument_type TEXT,
    category       TEXT    NOT NULL,
    urgency        TEXT    NOT NULL,
    confidence     REAL    NOT NULL,
    latency_ms     INTEGER,
    summary        TEXT
);
CREATE INDEX IF NOT EXISTS idx_triage_log_created_at ON triage_log (created_at);
"""


def db_path() -> str:
    return os.getenv("TRIAGE_DB_PATH") or DEFAULT_DB_PATH


@contextmanager
def _connect():
    conn = sqlite3.connect(db_path(), timeout=5.0)
    try:
        conn.row_factory = sqlite3.Row
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Create the table if it does not exist. Safe to call repeatedly."""
    try:
        with _connect() as conn:
            conn.executescript(_SCHEMA)
            conn.commit()
    except Exception as exc:
        logger.warning("Could not initialise triage log at %s: %s", db_path(), exc)


def log_triage(
    ticket: TicketIn, result: TriageOut, latency_ms: Optional[int] = None
) -> None:
    """Append one processed ticket. Never raises."""
    try:
        with _connect() as conn:
            conn.execute(
                """INSERT INTO triage_log
                   (created_at, customer_email, company, instrument_type,
                    category, urgency, confidence, latency_ms, summary)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    datetime.now(timezone.utc).isoformat(),
                    str(ticket.customer_email),
                    ticket.company,
                    ticket.instrument_type,
                    result.category,
                    result.urgency,
                    result.confidence,
                    latency_ms,
                    result.summary,
                ),
            )
            conn.commit()
    except Exception as exc:
        logger.warning("Could not write triage log entry: %s", exc)


def get_stats() -> Dict[str, Any]:
    """Aggregate counts for the demo's 'tickets processed' view."""
    empty: Dict[str, Any] = {
        "total": 0,
        "by_category": {},
        "by_urgency": {},
        "avg_confidence": None,
        "avg_latency_ms": None,
        "last_processed_at": None,
    }
    try:
        with _connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM triage_log").fetchone()["c"]
            if not total:
                return empty
            by_cat = {
                r["category"]: r["c"]
                for r in conn.execute(
                    "SELECT category, COUNT(*) AS c FROM triage_log GROUP BY category ORDER BY c DESC"
                )
            }
            by_urg = {
                r["urgency"]: r["c"]
                for r in conn.execute(
                    "SELECT urgency, COUNT(*) AS c FROM triage_log GROUP BY urgency"
                )
            }
            agg = conn.execute(
                """SELECT AVG(confidence) AS conf, AVG(latency_ms) AS lat,
                          MAX(created_at) AS last FROM triage_log"""
            ).fetchone()
            return {
                "total": total,
                "by_category": by_cat,
                "by_urgency": by_urg,
                "avg_confidence": round(agg["conf"], 3) if agg["conf"] is not None else None,
                "avg_latency_ms": int(agg["lat"]) if agg["lat"] is not None else None,
                "last_processed_at": agg["last"],
            }
    except Exception as exc:
        logger.warning("Could not read triage stats: %s", exc)
        return empty

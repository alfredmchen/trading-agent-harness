"""DecisionLogger — async SQLite writer for agent decision cycles (AGENT-04, D-15, D-16).

Persists one row per LangGraph cycle. Phase 4 (Observability) reads from this store.
Persistent connection pattern (Pattern 6, Pitfall 6): open in start(), close in stop().

Security (T-03-12): _validate_db_path() resolves the path and rejects anything outside
Path.cwd(). This prevents path traversal via AGENT__REASONING_DB env var.

Notes:
- DecisionLogger does NOT subscribe to the event bus — called inline by AgentLoop.
- WAL journal mode is enabled on connect to allow concurrent reads in Phase 4 (Pitfall 6).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

import aiosqlite
import structlog

from trading_harness.core.events import FillEvent, TradeSignal

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# SQL definitions
# ---------------------------------------------------------------------------

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS decisions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    agent_id     TEXT NOT NULL,
    snapshot     TEXT NOT NULL,
    prompt       TEXT NOT NULL,
    llm_response TEXT NOT NULL,
    signal       TEXT NOT NULL,
    risk_outcome TEXT NOT NULL,
    fill_outcome TEXT
)
"""

CREATE_TS_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_decisions_ts ON decisions(ts)"
)
CREATE_SYMBOL_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_decisions_symbol ON decisions(symbol)"
)
CREATE_AGENT_ID_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_decisions_agent_id ON decisions(agent_id)"
)


# ---------------------------------------------------------------------------
# DecisionRow dataclass
# ---------------------------------------------------------------------------

@dataclass
class DecisionRow:
    """One row of data for a single agent decision cycle (D-15)."""

    ts: datetime
    symbol: str
    agent_id: str
    snapshot: dict           # serialized to JSON in write()
    prompt: str
    llm_response: str
    signal: TradeSignal
    risk_outcome: str        # "approved" | "rejected: <reason>"
    fill_outcome: Optional[FillEvent]  # None for HOLD or rejected


# ---------------------------------------------------------------------------
# Path validation (T-03-12: prevent path traversal)
# ---------------------------------------------------------------------------

def _validate_db_path(db_path: str) -> Path:
    """Resolve and validate the SQLite path — prevent path traversal (T-03-12).

    Raises:
        ValueError: if the resolved path is outside the project root (Path.cwd()).

    Special case: ":memory:" is accepted as-is for in-process tests.
    """
    path = Path(db_path).resolve()
    project_root = Path.cwd().resolve()
    if not path.is_relative_to(project_root):
        raise ValueError(
            f"reasoning_db path {db_path!r} resolves outside project root {project_root}"
        )
    return path


# ---------------------------------------------------------------------------
# DecisionLogger
# ---------------------------------------------------------------------------

class DecisionLogger:
    """Async SQLite writer for agent decisions (D-15).

    Lifecycle:
        await logger.start()   # open connection, create table, enable WAL
        await logger.write(row)  # INSERT one row per decision cycle
        await logger.stop()    # close connection (idempotent)

    Must be started before write() is called. Persistent connection pattern
    (Pattern 6): one connection opened in start(), closed in stop() — NOT
    per-row open/close.
    """

    def __init__(self, db_path: str) -> None:
        self._db_path_str = db_path
        # Validate at construction for early error detection; :memory: is exempt
        if db_path != ":memory:":
            self._db_path: Optional[Path] = _validate_db_path(db_path)
        else:
            self._db_path = None
        self._conn: Optional[aiosqlite.Connection] = None

    async def start(self) -> None:
        """Open persistent connection, create table, enable WAL (Pitfall 6)."""
        target = ":memory:" if self._db_path is None else str(self._db_path)
        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(target)
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute(CREATE_TABLE_SQL)
        await self._conn.execute(CREATE_TS_INDEX_SQL)
        await self._conn.execute(CREATE_SYMBOL_INDEX_SQL)
        await self._conn.execute(CREATE_AGENT_ID_INDEX_SQL)
        await self._conn.commit()
        logger.info("decision_logger_started", db_path=self._db_path_str)

    async def write(self, row: DecisionRow) -> None:
        """INSERT one decision row and commit.

        Raises:
            RuntimeError: if start() has not been called first.
        """
        if self._conn is None:
            raise RuntimeError("DecisionLogger.start() must be called before write()")
        fill_json = row.fill_outcome.model_dump_json() if row.fill_outcome else None
        await self._conn.execute(
            """INSERT INTO decisions
               (ts, symbol, agent_id, snapshot, prompt, llm_response,
                signal, risk_outcome, fill_outcome)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                row.ts.isoformat(),
                row.symbol,
                row.agent_id,
                json.dumps(row.snapshot, default=str),
                row.prompt,
                row.llm_response,
                row.signal.model_dump_json(),
                row.risk_outcome,
                fill_json,
            ),
        )
        await self._conn.commit()

    async def stop(self) -> None:
        """Close the connection. Idempotent — safe to call multiple times."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            logger.info("decision_logger_stopped")

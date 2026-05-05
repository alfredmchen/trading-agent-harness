"""OrdersTable — async SQLite writer for order idempotency (Phase 5: RISK-03, D-10).

Persists in-flight order IDs so retries-on-crash can query the exchange before
re-submitting. Survives process restart (D-11).

Schema (D-10):
    order_id TEXT PRIMARY KEY,
    symbol   TEXT NOT NULL,
    side     TEXT NOT NULL,
    quantity REAL NOT NULL,
    status   TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    exchange TEXT NOT NULL

Threat mitigations:
    - T-5-03: All queries use ? placeholders (no SQL injection)
    - T-03-12 (carryover): _validate_db_path() resolves and rejects paths outside Path.cwd()
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import aiosqlite
import structlog

logger = structlog.get_logger(__name__)


CREATE_ORDERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    order_id     TEXT PRIMARY KEY,
    symbol       TEXT NOT NULL,
    side         TEXT NOT NULL,
    quantity     REAL NOT NULL,
    status       TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    exchange     TEXT NOT NULL
)
"""


def _validate_db_path(db_path: str) -> Path:
    """Resolve and validate the SQLite path — prevent path traversal (T-03-12)."""
    path = Path(db_path).resolve()
    project_root = Path.cwd().resolve()
    if not path.is_relative_to(project_root):
        raise ValueError(
            f"orders db path {db_path!r} resolves outside project root {project_root}"
        )
    return path


class OrdersTable:
    """Async SQLite writer for order idempotency (D-10, D-11)."""

    def __init__(self, db_path: str) -> None:
        self._db_path_str = db_path
        if db_path != ":memory:":
            self._db_path: Optional[Path] = _validate_db_path(db_path)
        else:
            self._db_path = None
        self._conn: Optional[aiosqlite.Connection] = None

    async def start(self) -> None:
        """Open persistent connection, enable WAL, create table if not exists."""
        target = ":memory:" if self._db_path is None else str(self._db_path)
        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(target)
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute(CREATE_ORDERS_TABLE_SQL)
        await self._conn.commit()
        logger.info("orders_table_started", db_path=self._db_path_str)

    async def upsert(
        self,
        order_id: str,
        symbol: str,
        side: str,
        quantity: float,
        status: str,
        exchange: str,
    ) -> None:
        """Upsert one order row (idempotent for retries, D-11).

        CR-04: Use INSERT ... ON CONFLICT(order_id) DO UPDATE SET instead of
        INSERT OR REPLACE. SQLite's INSERT OR REPLACE is implemented as DELETE + INSERT,
        which rewrites submitted_at on every status update and destroys the original
        submission timestamp (audit trail integrity failure). ON CONFLICT preserves
        submitted_at from the first insert and only updates mutable fields.
        """
        if self._conn is None:
            raise RuntimeError("OrdersTable.start() must be called before upsert()")
        await self._conn.execute(
            "INSERT INTO orders "
            "(order_id, symbol, side, quantity, status, submitted_at, exchange) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(order_id) DO UPDATE SET "
            "  status=excluded.status, "
            "  quantity=excluded.quantity",
            (
                order_id,
                symbol,
                side,
                quantity,
                status,
                datetime.now(tz=timezone.utc).isoformat(),
                exchange,
            ),
        )
        await self._conn.commit()

    async def exists(self, order_id: str) -> bool:
        """Return True if order_id is already persisted."""
        if self._conn is None:
            raise RuntimeError("OrdersTable.start() must be called before exists()")
        async with self._conn.execute(
            "SELECT 1 FROM orders WHERE order_id = ?", (order_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return row is not None

    async def stop(self) -> None:
        """Close the connection. Idempotent — safe to call multiple times."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            logger.info("orders_table_stopped")

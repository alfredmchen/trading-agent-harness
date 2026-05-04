"""QueryEngine — async read interface for the decisions SQLite table (Phase 4, D-05).

Reads from the table written by `trading_harness.agents.logger.DecisionLogger`. WAL mode
(enabled by the writer) allows this reader to operate concurrently without locking.

Security (T-4-09): All WHERE clauses use aiosqlite `?` parameterized placeholders. Filter
inputs are NEVER interpolated via f-string into the SQL — the only f-string is the
WHERE-clause assembly itself, which only assembles fixed column-name fragments.
"""
from __future__ import annotations

from typing import Optional

import aiosqlite
import structlog

logger = structlog.get_logger(__name__)


class QueryEngine:
    """Async read interface for the decisions SQLite table (D-05, OBS-01, OBS-02).

    Lifecycle (mirrors DecisionLogger):
        engine = QueryEngine("data/reasoning.db")
        await engine.start()
        rows = await engine.list_decisions(symbol="BTC/USDT", limit=10)
        row = await engine.get_decision(42)
        await engine.stop()
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn: Optional[aiosqlite.Connection] = None

    async def start(self) -> None:
        """Open persistent read connection. WAL mode set by the writer enables concurrent reads."""
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row
        logger.info("query_engine_started", db_path=self._db_path)

    async def stop(self) -> None:
        """Close the connection. Idempotent — safe to call multiple times."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            logger.info("query_engine_stopped")

    async def list_decisions(
        self,
        agent_id: Optional[str] = None,
        symbol: Optional[str] = None,
        from_dt: Optional[str] = None,
        to_dt: Optional[str] = None,
        limit: int = 20,
    ) -> list[aiosqlite.Row]:
        """List decision rows filtered by optional kwargs, ordered by ts DESC.

        Security (T-4-09): All values pass via ? placeholders. The only f-string in the
        SQL is the WHERE clause skeleton, which assembles fixed column-name fragments.
        """
        if self._conn is None:
            raise RuntimeError("QueryEngine.start() must be called before list_decisions()")

        clauses: list[str] = []
        params: list = []
        if agent_id is not None:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        if symbol is not None:
            clauses.append("symbol = ?")
            params.append(symbol)
        if from_dt is not None:
            clauses.append("ts >= ?")
            params.append(from_dt)
        if to_dt is not None:
            clauses.append("ts <= ?")
            params.append(to_dt)

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM decisions {where} ORDER BY ts DESC LIMIT ?"
        params.append(limit)

        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchall()

    async def get_decision(self, row_id: int) -> Optional[aiosqlite.Row]:
        """Fetch a single decision row by id. Returns None if not found."""
        if self._conn is None:
            raise RuntimeError("QueryEngine.start() must be called before get_decision()")

        async with self._conn.execute(
            "SELECT * FROM decisions WHERE id = ?", (row_id,)
        ) as cursor:
            return await cursor.fetchone()

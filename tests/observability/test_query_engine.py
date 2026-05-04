"""Phase 4 tests for QueryEngine — async read interface for the decisions SQLite table.

Tests cover (Wave 1 Plan 03 will make these pass):
- start() opens connection and sets row_factory
- list_decisions() returns rows ordered by ts DESC with default limit
- list_decisions() filters by agent_id, symbol, from_dt, to_dt parameters
- get_decision() returns a single row by id
- get_decision() returns None for a missing id
- stop() is idempotent
- All WHERE clauses use parameterized placeholders (T-4-03 mitigation)
"""
from __future__ import annotations

from datetime import datetime, timezone

import aiosqlite
import pytest


@pytest.mark.asyncio
async def test_query_engine_imports() -> None:
    """Sanity: QueryEngine class is importable from observability.query."""
    from trading_harness.observability.query import QueryEngine  # noqa: F401


@pytest.mark.asyncio
async def test_list_decisions_filters_by_symbol() -> None:
    """list_decisions(symbol='BTC/USDT') returns only matching rows."""
    from trading_harness.observability.query import QueryEngine
    from trading_harness.agents.logger import CREATE_TABLE_SQL

    # Seed an in-memory DB with two rows (different symbols) using the production schema
    conn = await aiosqlite.connect(":memory:")
    await conn.execute(CREATE_TABLE_SQL)
    ts = datetime(2024, 1, 1, tzinfo=timezone.utc).isoformat()
    await conn.execute(
        "INSERT INTO decisions (ts, symbol, agent_id, snapshot, prompt, llm_response, signal, risk_outcome, fill_outcome) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (ts, "BTC/USDT", "a1", "{}", "p", "r", "{}", "approved", None),
    )
    await conn.execute(
        "INSERT INTO decisions (ts, symbol, agent_id, snapshot, prompt, llm_response, signal, risk_outcome, fill_outcome) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (ts, "AAPL", "a1", "{}", "p", "r", "{}", "approved", None),
    )
    await conn.commit()
    await conn.close()

    # Wave 1 Plan 03 implements QueryEngine — until then, this test fails (NotImplementedError or ImportError)
    raise NotImplementedError("Wave 1 Plan 03 must implement QueryEngine.list_decisions")


@pytest.mark.asyncio
async def test_list_decisions_orders_by_ts_desc_with_limit() -> None:
    """list_decisions(limit=2) returns at most 2 rows in descending ts order."""
    raise NotImplementedError("Wave 1 Plan 03 must implement QueryEngine.list_decisions")


@pytest.mark.asyncio
async def test_get_decision_returns_row_by_id() -> None:
    """get_decision(id=1) returns the row with id=1."""
    raise NotImplementedError("Wave 1 Plan 03 must implement QueryEngine.get_decision")


@pytest.mark.asyncio
async def test_get_decision_returns_none_for_missing_id() -> None:
    """get_decision(id=99999) returns None, does not raise."""
    raise NotImplementedError("Wave 1 Plan 03 must implement QueryEngine.get_decision")


@pytest.mark.asyncio
async def test_stop_is_idempotent() -> None:
    """stop() can be called twice without error."""
    raise NotImplementedError("Wave 1 Plan 03 must implement QueryEngine.stop")

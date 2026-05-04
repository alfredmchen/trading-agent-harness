"""Phase 4 GREEN tests for QueryEngine — async read interface for the decisions SQLite table."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiosqlite
import pytest

from trading_harness.agents.logger import CREATE_TABLE_SQL
from trading_harness.observability.query import QueryEngine


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _seed_db(db_path: str, rows: list[dict]) -> None:
    """Create the decisions schema and insert the given rows (dicts)."""
    conn = await aiosqlite.connect(db_path)
    try:
        await conn.execute(CREATE_TABLE_SQL)
        for r in rows:
            await conn.execute(
                """INSERT INTO decisions
                   (ts, symbol, agent_id, snapshot, prompt, llm_response,
                    signal, risk_outcome, fill_outcome)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    r["ts"], r["symbol"], r["agent_id"], r.get("snapshot", "{}"),
                    r.get("prompt", "p"), r.get("llm_response", "r"),
                    r.get("signal", "{}"), r.get("risk_outcome", "approved"),
                    r.get("fill_outcome", None),
                ),
            )
        await conn.commit()
    finally:
        await conn.close()


def _iso(year: int, month: int, day: int, hour: int = 0) -> str:
    return datetime(year, month, day, hour, tzinfo=timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_query_engine_imports() -> None:
    """Sanity: QueryEngine class is importable."""
    assert QueryEngine is not None


@pytest.mark.asyncio
async def test_list_decisions_filters_by_symbol(tmp_path: Path) -> None:
    """list_decisions(symbol='BTC/USDT') returns only matching rows."""
    db = str(tmp_path / "test.db")
    await _seed_db(db, [
        {"ts": _iso(2024, 1, 1), "symbol": "BTC/USDT", "agent_id": "a1"},
        {"ts": _iso(2024, 1, 1, 1), "symbol": "AAPL", "agent_id": "a1"},
    ])
    engine = QueryEngine(db)
    await engine.start()
    try:
        rows = await engine.list_decisions(symbol="BTC/USDT")
        assert len(rows) == 1
        assert rows[0]["symbol"] == "BTC/USDT"
    finally:
        await engine.stop()


@pytest.mark.asyncio
async def test_list_decisions_orders_by_ts_desc_with_limit(tmp_path: Path) -> None:
    """list_decisions(limit=2) returns 2 rows in descending ts order."""
    db = str(tmp_path / "test.db")
    await _seed_db(db, [
        {"ts": _iso(2024, 1, 1), "symbol": "BTC/USDT", "agent_id": "a1"},
        {"ts": _iso(2024, 1, 2), "symbol": "BTC/USDT", "agent_id": "a1"},
        {"ts": _iso(2024, 1, 3), "symbol": "BTC/USDT", "agent_id": "a1"},
    ])
    engine = QueryEngine(db)
    await engine.start()
    try:
        rows = await engine.list_decisions(limit=2)
        assert len(rows) == 2
        # Descending order
        assert rows[0]["ts"] > rows[1]["ts"]
        assert rows[0]["ts"] == _iso(2024, 1, 3)
    finally:
        await engine.stop()


@pytest.mark.asyncio
async def test_get_decision_returns_row_by_id(tmp_path: Path) -> None:
    """get_decision(id=1) returns the inserted row."""
    db = str(tmp_path / "test.db")
    await _seed_db(db, [
        {"ts": _iso(2024, 1, 1), "symbol": "BTC/USDT", "agent_id": "a1"},
    ])
    engine = QueryEngine(db)
    await engine.start()
    try:
        row = await engine.get_decision(1)
        assert row is not None
        assert row["id"] == 1
        assert row["symbol"] == "BTC/USDT"
    finally:
        await engine.stop()


@pytest.mark.asyncio
async def test_get_decision_returns_none_for_missing_id(tmp_path: Path) -> None:
    """get_decision(99999) returns None, does not raise."""
    db = str(tmp_path / "test.db")
    await _seed_db(db, [
        {"ts": _iso(2024, 1, 1), "symbol": "BTC/USDT", "agent_id": "a1"},
    ])
    engine = QueryEngine(db)
    await engine.start()
    try:
        row = await engine.get_decision(99999)
        assert row is None
    finally:
        await engine.stop()


@pytest.mark.asyncio
async def test_stop_is_idempotent(tmp_path: Path) -> None:
    """stop() can be called twice without error."""
    db = str(tmp_path / "test.db")
    await _seed_db(db, [])
    engine = QueryEngine(db)
    await engine.start()
    await engine.stop()
    await engine.stop()  # second call must not raise


@pytest.mark.asyncio
async def test_list_decisions_filters_by_agent_and_time_range(tmp_path: Path) -> None:
    """Combined filters: agent_id + from_dt + to_dt restrict results correctly."""
    db = str(tmp_path / "test.db")
    await _seed_db(db, [
        {"ts": _iso(2024, 1, 1), "symbol": "BTC/USDT", "agent_id": "agent-A"},
        {"ts": _iso(2024, 1, 2), "symbol": "BTC/USDT", "agent_id": "agent-A"},
        {"ts": _iso(2024, 1, 3), "symbol": "BTC/USDT", "agent_id": "agent-B"},
        {"ts": _iso(2024, 1, 4), "symbol": "BTC/USDT", "agent_id": "agent-A"},
    ])
    engine = QueryEngine(db)
    await engine.start()
    try:
        rows = await engine.list_decisions(
            agent_id="agent-A",
            from_dt=_iso(2024, 1, 2),
            to_dt=_iso(2024, 1, 3),
        )
        # Only agent-A rows in [2024-01-02, 2024-01-03] inclusive
        assert len(rows) == 1
        assert rows[0]["agent_id"] == "agent-A"
        assert rows[0]["ts"] == _iso(2024, 1, 2)
    finally:
        await engine.stop()


@pytest.mark.asyncio
async def test_list_decisions_no_filters_returns_all_within_limit(tmp_path: Path) -> None:
    """list_decisions() with no kwargs returns rows ordered by ts DESC up to default limit=20."""
    db = str(tmp_path / "test.db")
    rows_to_insert = [
        {"ts": _iso(2024, 1, day if day <= 28 else 28), "symbol": "BTC/USDT", "agent_id": "a1"}
        for day in range(1, 26)  # 25 rows
    ]
    await _seed_db(db, rows_to_insert)
    engine = QueryEngine(db)
    await engine.start()
    try:
        rows = await engine.list_decisions()
        assert len(rows) == 20  # default limit
    finally:
        await engine.stop()

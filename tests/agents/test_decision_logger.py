"""AGENT-04 tests for DecisionLogger — async SQLite writer for agent decision cycles.

Tests cover:
- start() creates table and enables WAL mode
- write() persists rows correctly
- write() before start() raises AssertionError
- HOLD signal / rejected risk outcome stores NULL fill_outcome
- stop() is idempotent
- Path traversal rejected

Uses tmp_path for filesystem isolation; ":memory:" for fast tests where path doesn't matter.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite
import pytest

from trading_harness.agents.logger import DecisionLogger, DecisionRow, _validate_db_path
from trading_harness.core.events import FillEvent, TradeSignal


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _make_signal(direction: str = "BUY") -> TradeSignal:
    return TradeSignal(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol="BTC/USDT",
        direction=direction,
        size=0.1,
        rationale="test rationale",
        confidence=0.75,
        agent_id="test-agent",
    )


def _make_fill() -> FillEvent:
    return FillEvent(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol="BTC/USDT",
        direction="BUY",
        quantity=0.01,
        fill_price=50000.0,
    )


def _make_row(
    signal: TradeSignal | None = None,
    fill: FillEvent | None = None,
    risk_outcome: str = "approved",
) -> DecisionRow:
    if signal is None:
        signal = _make_signal()
    return DecisionRow(
        ts=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol="BTC/USDT",
        agent_id="test-agent",
        snapshot={"bars": [{"close": 50000.0}], "news": []},
        prompt="What should I trade?",
        llm_response='{"direction": "BUY", "size": 0.1}',
        signal=signal,
        risk_outcome=risk_outcome,
        fill_outcome=fill,
    )


# ---------------------------------------------------------------------------
# Test: start() creates table and enables WAL
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_start_creates_table_and_enables_wal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """start() must create the decisions table and set PRAGMA journal_mode=WAL.

    Uses monkeypatch to move cwd to tmp_path so the db path is within project root.
    """
    monkeypatch.chdir(tmp_path)
    db_path = tmp_path / "test.db"
    logger = DecisionLogger(str(db_path))
    await logger.start()
    try:
        async with aiosqlite.connect(str(db_path)) as conn:
            # Verify WAL mode
            async with conn.execute("PRAGMA journal_mode") as cursor:
                row = await cursor.fetchone()
            assert row is not None
            assert row[0].lower() == "wal"

            # Verify table exists with required columns
            async with conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='decisions'"
            ) as cursor:
                table_row = await cursor.fetchone()
            assert table_row is not None, "decisions table should exist after start()"
    finally:
        await logger.stop()


# ---------------------------------------------------------------------------
# Test: write() persists one row
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_write_persists_row() -> None:
    """write() should insert one row into decisions table."""
    logger = DecisionLogger(":memory:")
    await logger.start()
    try:
        row = _make_row(fill=_make_fill())
        await logger.write(row)

        async with logger._conn.execute("SELECT COUNT(*) FROM decisions") as cursor:
            result = await cursor.fetchone()
        assert result[0] == 1
    finally:
        await logger.stop()


# ---------------------------------------------------------------------------
# Test: write() three rows, count = 3
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_write_persists_three_rows() -> None:
    """write() three times should produce 3 rows."""
    logger = DecisionLogger(":memory:")
    await logger.start()
    try:
        for _ in range(3):
            await logger.write(_make_row(fill=_make_fill()))

        async with logger._conn.execute("SELECT COUNT(*) FROM decisions") as cursor:
            result = await cursor.fetchone()
        assert result[0] == 3
    finally:
        await logger.stop()


# ---------------------------------------------------------------------------
# Test: write() before start() raises AssertionError
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_write_before_start_raises_assertion() -> None:
    """write() before start() must raise RuntimeError (WR-03: assert replaced with explicit guard)."""
    logger = DecisionLogger(":memory:")
    with pytest.raises(RuntimeError, match="start\\(\\)"):
        await logger.write(_make_row())


# ---------------------------------------------------------------------------
# Test: HOLD signal stores NULL fill_outcome
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_write_with_hold_signal_stores_null_fill() -> None:
    """HOLD signal with fill_outcome=None should store NULL in fill_outcome column."""
    logger = DecisionLogger(":memory:")
    await logger.start()
    try:
        hold_signal = _make_signal(direction="HOLD")
        row = _make_row(signal=hold_signal, fill=None, risk_outcome="approved")
        await logger.write(row)

        async with logger._conn.execute("SELECT fill_outcome FROM decisions") as cursor:
            result = await cursor.fetchone()
        assert result[0] is None, "HOLD signal should store NULL fill_outcome"
    finally:
        await logger.stop()


# ---------------------------------------------------------------------------
# Test: rejected risk outcome stores NULL fill_outcome
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_write_with_rejected_outcome_stores_null_fill() -> None:
    """Rejected risk outcome with fill_outcome=None should store NULL in fill_outcome column."""
    logger = DecisionLogger(":memory:")
    await logger.start()
    try:
        row = _make_row(fill=None, risk_outcome="rejected: per-trade cap")
        await logger.write(row)

        async with logger._conn.execute(
            "SELECT fill_outcome, risk_outcome FROM decisions"
        ) as cursor:
            result = await cursor.fetchone()
        assert result[0] is None, "rejected outcome should store NULL fill_outcome"
        assert result[1] == "rejected: per-trade cap"
    finally:
        await logger.stop()


# ---------------------------------------------------------------------------
# Test: stop() is idempotent
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stop_is_idempotent() -> None:
    """stop() should be safe to call twice (no error on second call)."""
    logger = DecisionLogger(":memory:")
    await logger.start()
    await logger.stop()
    # Should not raise
    await logger.stop()


# ---------------------------------------------------------------------------
# Test: path traversal rejected
# ---------------------------------------------------------------------------

def test_path_traversal_rejected() -> None:
    """db_path resolving outside project root should raise ValueError."""
    with pytest.raises(ValueError, match="outside project root"):
        _validate_db_path("/etc/passwd")


# ---------------------------------------------------------------------------
# Test: schema includes all required columns
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_schema_has_required_columns() -> None:
    """decisions table must have ts, symbol, agent_id, snapshot, prompt,
    llm_response, signal, risk_outcome, fill_outcome columns."""
    logger = DecisionLogger(":memory:")
    await logger.start()
    try:
        async with logger._conn.execute("PRAGMA table_info(decisions)") as cursor:
            cols = {row[1] for row in await cursor.fetchall()}
        required = {
            "id", "ts", "symbol", "agent_id", "snapshot",
            "prompt", "llm_response", "signal", "risk_outcome", "fill_outcome",
        }
        assert required.issubset(cols), f"Missing columns: {required - cols}"
    finally:
        await logger.stop()

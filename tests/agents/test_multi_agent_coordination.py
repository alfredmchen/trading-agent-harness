"""Tests for multi-agent coordination — PeerSignalEvent validation and inter-agent behavior.

Tests 1-6: PeerSignalEvent unit tests — validate event schema and field constraints.
Tests 7-9: Multi-agent integration tests — verify self-exclusion, symbol filtering, and peer context.
Test 10: Decision rows queryable by agent_id (AGENT-03 success criterion 3).

Phase 6: AGENT-03 — multiple agents sharing signals and reasoning via the event bus.
"""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from trading_harness.core.events import (
    EventType,
    FillEvent,
    IndicatorEvent,
    NewsEvent,
    PeerSignalEvent,
    TradeSignal,
)


# ---------------------------------------------------------------------------
# Helpers (copied from test_agent_loop.py, extended for multi-agent)
# ---------------------------------------------------------------------------

def _make_indicator(symbol="BTC/USDT", offset_minutes=0):
    return IndicatorEvent(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol=symbol,
        interval="1m",
        source="test",
        bar_start_time=datetime(2024, 1, 1, 0, offset_minutes, 0, tzinfo=timezone.utc),
        values={"sma": 42000.0, "rsi": 55.0, "vwap": 41900.0},
    )


def _make_news(symbol="BTC/USDT", headline="Test news"):
    return NewsEvent(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol=symbol,
        headline=headline,
        published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source="test",
    )


def _make_trade_signal(direction="BUY", size=0.1, symbol="BTC/USDT"):
    return TradeSignal(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol=symbol,
        direction=direction,
        size=size,
        rationale="test rationale",
        confidence=0.75,
        agent_id="test-agent",
    )


def _make_fill(symbol="BTC/USDT"):
    return FillEvent(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol=symbol,
        direction="BUY",
        quantity=10.0,
        fill_price=42100.0,
    )


def _make_settings(context_bars=3, observability_enabled=False):
    """Create minimal settings-like object for AgentLoop.

    observability_enabled=False by default to avoid Langfuse init in existing tests.
    """
    return SimpleNamespace(
        agent=SimpleNamespace(
            context_bars=context_bars,
            reasoning_db=":memory:",
        ),
        observability=SimpleNamespace(
            enabled=observability_enabled,
            langfuse_public_key=None,
            langfuse_secret_key=None,
            langfuse_host="https://cloud.langfuse.com",
        ),
    )


def _make_peer_signal(agent_id="agent-A", symbol="AAPL", direction="BUY",
                      confidence=0.8, rationale="Momentum breakout"):
    return PeerSignalEvent(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        agent_id=agent_id, symbol=symbol, direction=direction,
        confidence=confidence, rationale=rationale,
    )


async def _build_agent_loop(
    bus,
    sim_clock,
    settings=None,
    mock_llm=None,
    mock_risk=None,
    mock_broker=None,
    mock_logger=None,
    quality_monitor=None,
    agent_id="test-agent",
    symbols=None,          # Plan 02 surface — used when unskipping AgentLoop tests
    system_prompt=None,    # Plan 02 surface — used when unskipping AgentLoop tests
):
    """Helper to construct AgentLoop with mocked dependencies."""
    from trading_harness.agents.loop import AgentLoop
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.risk.engine import RiskEngine
    from trading_harness.execution.paper_broker import PaperBroker
    from trading_harness.agents.logger import DecisionLogger

    if settings is None:
        settings = _make_settings()
    if mock_llm is None:
        mock_llm = MagicMock(spec=LLMProvider)
        mock_llm.invoke = AsyncMock(return_value=_make_trade_signal())
    if mock_risk is None:
        mock_risk = MagicMock(spec=RiskEngine)
        mock_risk.check = MagicMock(return_value=None)
    if mock_broker is None:
        mock_broker = MagicMock(spec=PaperBroker)
        mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())
        mock_broker.get_latest_price = MagicMock(return_value=42000.0)
        mock_broker.fill = AsyncMock(return_value=_make_fill())
    if mock_logger is None:
        mock_logger = MagicMock(spec=DecisionLogger)
        mock_logger.start = AsyncMock()
        mock_logger.stop = AsyncMock()
        mock_logger.write = AsyncMock()

    kwargs = dict(
        bus=bus,
        clock=sim_clock,
        settings=settings,
        llm_provider=mock_llm,
        risk_engine=mock_risk,
        paper_broker=mock_broker,
        decision_logger=mock_logger,
        quality_monitor=quality_monitor,
        agent_id=agent_id,
    )
    # Plan 02 surface: pass through if provided
    if symbols is not None:
        kwargs["symbols"] = symbols
    if system_prompt is not None:
        kwargs["system_prompt"] = system_prompt

    loop = AgentLoop(**kwargs)
    return loop, mock_logger


# ---------------------------------------------------------------------------
# PeerSignalEvent unit tests (Tests 1-6) — active, all GREEN after events.py edit
# ---------------------------------------------------------------------------

def test_peer_signal_event_constructs():
    """PeerSignalEvent with all required fields constructs and has correct event_type."""
    ev = _make_peer_signal()
    assert ev.event_type == EventType.PEER_SIGNAL
    assert ev.agent_id == "agent-A"
    assert ev.symbol == "AAPL"
    assert ev.direction == "BUY"
    assert ev.confidence == pytest.approx(0.8)
    assert ev.rationale == "Momentum breakout"


def test_peer_signal_event_is_frozen():
    """PeerSignalEvent inherits frozen=True from Event base — mutation raises ValidationError."""
    ev = _make_peer_signal()
    with pytest.raises(ValidationError):
        ev.agent_id = "other"  # frozen=True from Event base


def test_peer_signal_event_rejects_empty_agent_id():
    """PeerSignalEvent rejects agent_id='' due to min_length=1."""
    with pytest.raises(ValidationError):
        PeerSignalEvent(
            timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
            agent_id="",
            symbol="AAPL",
            direction="BUY",
            rationale="some rationale",
        )


def test_peer_signal_event_rejects_empty_rationale():
    """PeerSignalEvent rejects rationale='' due to min_length=1."""
    with pytest.raises(ValidationError):
        PeerSignalEvent(
            timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
            agent_id="agent-A",
            symbol="AAPL",
            direction="BUY",
            rationale="",
        )


def test_peer_signal_event_clamps_confidence():
    """PeerSignalEvent rejects confidence outside [0.0, 1.0]."""
    with pytest.raises(ValidationError):
        PeerSignalEvent(
            timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
            agent_id="agent-A",
            symbol="AAPL",
            direction="BUY",
            rationale="rationale",
            confidence=1.5,
        )
    with pytest.raises(ValidationError):
        PeerSignalEvent(
            timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
            agent_id="agent-A",
            symbol="AAPL",
            direction="BUY",
            rationale="rationale",
            confidence=-0.1,
        )


def test_peer_signal_event_direction_literal():
    """PeerSignalEvent rejects direction values outside Literal['BUY', 'SELL', 'HOLD']."""
    with pytest.raises(ValidationError):
        PeerSignalEvent(
            timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
            agent_id="agent-A",
            symbol="AAPL",
            direction="MAYBE",
            rationale="rationale",
        )


# ---------------------------------------------------------------------------
# Multi-agent integration tests (Tests 7-9) — active, fully implemented
# ---------------------------------------------------------------------------

async def test_peer_signal_received_by_other_agent_not_self(bus, sim_clock):
    """Agent B receives Agent A's PeerSignalEvent; Agent A does not receive its own (D-04, Pitfall 4)."""
    loop_a, _ = await _build_agent_loop(bus, sim_clock, agent_id="agent-A")
    loop_b, _ = await _build_agent_loop(bus, sim_clock, agent_id="agent-B")

    await loop_a.start()
    await loop_b.start()
    await bus.start()

    await bus.publish(_make_peer_signal(agent_id="agent-A", symbol="AAPL"))
    await asyncio.sleep(0.1)

    assert len(loop_a._peer_signal_buffer) == 0, "Agent A must NOT receive its own signal"
    assert len(loop_b._peer_signal_buffer) == 1, "Agent B must receive Agent A's signal"
    assert loop_b._peer_signal_buffer[0].agent_id == "agent-A"


async def test_two_agent_loops_run_independently(bus, sim_clock):
    """Two AgentLoops with disjoint symbol sets process only their own symbols (D-05)."""
    loop_a, logger_a = await _build_agent_loop(bus, sim_clock, agent_id="agent-A", symbols={"AAPL"})
    loop_b, logger_b = await _build_agent_loop(bus, sim_clock, agent_id="agent-B", symbols={"BTC/USDT"})

    await loop_a.start()
    await loop_b.start()
    await bus.start()

    await bus.publish(_make_indicator(symbol="AAPL"))
    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.2)

    logger_a.write.assert_called_once()
    logger_b.write.assert_called_once()
    row_a = logger_a.write.call_args[0][0]
    row_b = logger_b.write.call_args[0][0]
    assert row_a.symbol == "AAPL" and row_a.agent_id == "agent-A"
    assert row_b.symbol == "BTC/USDT" and row_b.agent_id == "agent-B"


async def test_peer_context_in_prompt(bus, sim_clock):
    """compose_snapshot injects peer signals as labeled non-instructional prompt section (D-02)."""
    from trading_harness.agents.llm_provider import LLMProvider
    captured_messages = []

    mock_llm = MagicMock(spec=LLMProvider)
    async def capture(messages):
        captured_messages.append(messages)
        return _make_trade_signal()
    mock_llm.invoke = AsyncMock(side_effect=capture)

    loop, _ = await _build_agent_loop(bus, sim_clock, mock_llm=mock_llm, agent_id="agent-self")
    # Manually populate peer buffer (Plan 02 introduces _peer_signal_buffer attribute)
    loop._peer_signal_buffer = [
        _make_peer_signal(agent_id="agent-A", symbol="AAPL", direction="BUY", rationale="Strong momentum"),
        _make_peer_signal(agent_id="agent-B", symbol="AAPL", direction="SELL", rationale="Reversal forming"),
    ]
    await loop.start()
    await bus.start()

    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    assert len(captured_messages) >= 1
    user_content = captured_messages[0][1]["content"]
    assert "Peer signals (context only" in user_content
    assert "agent-A" in user_content
    assert "Strong momentum" in user_content
    assert "agent-B" in user_content
    assert "Reversal forming" in user_content


async def test_compose_snapshot_no_peer_signals_omits_section(bus, sim_clock):
    """When peer_signals is empty (or absent), the prompt does NOT contain 'Peer signals' (D-02)."""
    from trading_harness.agents.llm_provider import LLMProvider
    captured = []
    mock_llm = MagicMock(spec=LLMProvider)
    async def capture(messages):
        captured.append(messages)
        return _make_trade_signal()
    mock_llm.invoke = AsyncMock(side_effect=capture)

    loop, _ = await _build_agent_loop(bus, sim_clock, mock_llm=mock_llm)
    await loop.start()
    await bus.start()
    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    assert "Peer signals" not in captured[0][1]["content"]


async def test_per_agent_system_prompt_used_when_provided(bus, sim_clock):
    """AgentLoop with system_prompt argument propagates it to the LLM messages."""
    from trading_harness.agents.llm_provider import LLMProvider
    captured = []
    mock_llm = MagicMock(spec=LLMProvider)
    async def capture(messages):
        captured.append(messages)
        return _make_trade_signal()
    mock_llm.invoke = AsyncMock(side_effect=capture)

    loop, _ = await _build_agent_loop(
        bus, sim_clock, mock_llm=mock_llm, system_prompt="CUSTOM_PROMPT_XYZ_PLAN_06_02",
    )
    await loop.start()
    await bus.start()
    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    assert captured[0][0]["role"] == "system"
    assert captured[0][0]["content"] == "CUSTOM_PROMPT_XYZ_PLAN_06_02"


async def test_default_system_prompt_used_when_none(bus, sim_clock):
    """When system_prompt is None, the module-level SYSTEM_PROMPT is used (Pitfall 3 regression guard)."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.agents.snapshot import SYSTEM_PROMPT
    captured = []
    mock_llm = MagicMock(spec=LLMProvider)
    async def capture(messages):
        captured.append(messages)
        return _make_trade_signal()
    mock_llm.invoke = AsyncMock(side_effect=capture)

    loop, _ = await _build_agent_loop(bus, sim_clock, mock_llm=mock_llm)
    await loop.start()
    await bus.start()
    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    assert captured[0][0]["content"] == SYSTEM_PROMPT


async def test_module_level_system_prompt_not_mutated(bus, sim_clock):
    """Constructing AgentLoops with custom system prompts must NOT mutate the module SYSTEM_PROMPT (Pitfall 3)."""
    from trading_harness.agents import snapshot as snapshot_module
    original = snapshot_module.SYSTEM_PROMPT

    from trading_harness.agents.llm_provider import LLMProvider
    mock_llm = MagicMock(spec=LLMProvider)
    mock_llm.invoke = AsyncMock(return_value=_make_trade_signal())

    loop_a, _ = await _build_agent_loop(bus, sim_clock, mock_llm=mock_llm, system_prompt="A_PROMPT", agent_id="agent-A")
    loop_b, _ = await _build_agent_loop(bus, sim_clock, mock_llm=mock_llm, system_prompt="B_PROMPT", agent_id="agent-B")
    await loop_a.start()
    await loop_b.start()
    await bus.start()
    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    assert snapshot_module.SYSTEM_PROMPT == original, "module-level SYSTEM_PROMPT was mutated"


async def test_symbol_filter_skips_unowned_symbol(bus, sim_clock):
    """AgentLoop ignores IndicatorEvent for symbols not in its configured set (D-05)."""
    loop, mock_logger = await _build_agent_loop(bus, sim_clock, symbols={"AAPL"})
    await loop.start()
    await bus.start()

    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    mock_logger.write.assert_not_called()


async def test_empty_symbol_set_accepts_all_symbols(bus, sim_clock):
    """Backward compatibility (D-11): when symbols is None, accept all symbols."""
    loop, mock_logger = await _build_agent_loop(bus, sim_clock, symbols=None)
    await loop.start()
    await bus.start()

    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    mock_logger.write.assert_called_once()


async def test_peer_signal_published_after_decide(bus, sim_clock):
    """AgentLoop publishes PeerSignalEvent after every successful _decide (D-01)."""
    received = []

    @bus.subscribe(PeerSignalEvent)
    async def _sniffer(event: PeerSignalEvent) -> None:
        received.append(event)

    loop, _ = await _build_agent_loop(bus, sim_clock, agent_id="agent-X")
    await loop.start()
    await bus.start()

    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.2)

    assert len(received) == 1
    assert received[0].agent_id == "agent-X"
    assert received[0].symbol == "BTC/USDT"
    assert received[0].direction == "BUY"
    assert received[0].rationale == "test rationale"


async def test_peer_signal_publish_failure_does_not_block_decision_log(bus, sim_clock):
    """A PeerSignalEvent publish failure must NOT prevent DecisionRow logging (resilience invariant)."""
    loop, mock_logger = await _build_agent_loop(bus, sim_clock, agent_id="agent-Y")

    # Wrap bus.publish so PeerSignalEvent publish raises, others succeed
    original_publish = bus.publish
    async def selective_publish(event):
        if isinstance(event, PeerSignalEvent):
            raise RuntimeError("simulated publish failure")
        await original_publish(event)
    bus.publish = selective_publish  # type: ignore

    await loop.start()
    await bus.start()
    await original_publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.2)

    # DecisionRow must still be logged despite peer publish failure
    mock_logger.write.assert_called_once()


async def test_peer_buffer_cleared_at_start_of_decide(bus, sim_clock):
    """Peer buffer snapshot + clear at start of _decide (Pitfall 6 bounded buffer)."""
    loop, _ = await _build_agent_loop(bus, sim_clock, agent_id="agent-Z")
    # Pre-populate buffer
    loop._peer_signal_buffer = [
        _make_peer_signal(agent_id="other", symbol="X", rationale="r1"),
        _make_peer_signal(agent_id="other", symbol="X", rationale="r2"),
    ]
    await loop.start()
    await bus.start()
    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.2)

    assert len(loop._peer_signal_buffer) == 0, "Buffer must be cleared after _decide"


async def test_hold_signal_still_publishes_peer_event(bus, sim_clock):
    """HOLD signal still triggers peer broadcast (peer-share is decision-scoped, not fill-scoped)."""
    from trading_harness.agents.llm_provider import LLMProvider
    mock_llm = MagicMock(spec=LLMProvider)
    mock_llm.invoke = AsyncMock(return_value=_make_trade_signal(direction="HOLD", size=0.0))

    received = []
    @bus.subscribe(PeerSignalEvent)
    async def _sniffer(event: PeerSignalEvent) -> None:
        received.append(event)

    loop, _ = await _build_agent_loop(bus, sim_clock, mock_llm=mock_llm, agent_id="agent-H")
    await loop.start()
    await bus.start()
    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.2)

    assert len(received) == 1
    assert received[0].direction == "HOLD"


# ---------------------------------------------------------------------------
# Plan 03: Test 10 — decision rows queryable by agent_id (AGENT-03 success criterion 3)
# ---------------------------------------------------------------------------

async def test_decision_rows_queryable_by_agent_id(tmp_path, sim_clock, monkeypatch):
    """Each agent's decision rows are independently queryable by agent_id (AGENT-03 success criterion 3)."""
    import aiosqlite
    from trading_harness.agents.logger import DecisionLogger, DecisionRow

    monkeypatch.chdir(tmp_path)
    db_path = tmp_path / "rows.db"
    # Two separate DecisionLogger instances writing to the same DB
    logger_a = DecisionLogger(db_path=str(db_path))
    logger_b = DecisionLogger(db_path=str(db_path))
    await logger_a.start()
    await logger_b.start()

    sig_a = _make_trade_signal(symbol="AAPL", direction="BUY")
    sig_b = _make_trade_signal(symbol="BTC/USDT", direction="SELL")
    row_a = DecisionRow(
        ts=sim_clock.now(), symbol="AAPL", agent_id="agent-A",
        snapshot={}, prompt="p", llm_response="r", signal=sig_a,
        risk_outcome="approved", fill_outcome=None,
    )
    row_b = DecisionRow(
        ts=sim_clock.now(), symbol="BTC/USDT", agent_id="agent-B",
        snapshot={}, prompt="p", llm_response="r", signal=sig_b,
        risk_outcome="approved", fill_outcome=None,
    )
    await logger_a.write(row_a)
    await logger_b.write(row_b)
    await logger_a.stop()
    await logger_b.stop()

    # Query directly — verify per-agent isolation
    async with aiosqlite.connect(str(db_path)) as conn:
        cur = await conn.execute("SELECT agent_id, symbol FROM decisions WHERE agent_id = ?", ("agent-A",))
        rows = await cur.fetchall()
        assert len(rows) == 1
        assert rows[0] == ("agent-A", "AAPL")

        cur = await conn.execute("SELECT agent_id, symbol FROM decisions WHERE agent_id = ?", ("agent-B",))
        rows = await cur.fetchall()
        assert len(rows) == 1
        assert rows[0] == ("agent-B", "BTC/USDT")

        # Verify agent_id index exists for performant queries
        cur = await conn.execute("PRAGMA index_list('decisions')")
        idx_rows = await cur.fetchall()
        idx_names = {row[1] for row in idx_rows}
        assert "idx_decisions_agent_id" in idx_names

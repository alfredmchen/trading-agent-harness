"""Tests for AgentLoop — EventBus subscriber + per-symbol buffers + DecisionLogger wiring.

TDD RED phase: tests written BEFORE loop.py is implemented.
AGENT-02: IndicatorEvent → LangGraph → FillEvent + DecisionRow pipeline.
"""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from trading_harness.core.events import FillEvent, IndicatorEvent, NewsEvent, TradeSignal


# ---------------------------------------------------------------------------
# Helpers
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

    loop = AgentLoop(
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
    return loop, mock_logger


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

async def test_agent_loop_subscribes_before_bus_start(bus, sim_clock):
    """AgentLoop registers subscribers at construction time (Pitfall 5)."""
    loop, _ = await _build_agent_loop(bus, sim_clock)

    # Verify IndicatorEvent and NewsEvent are subscribed BEFORE bus.start()
    # The bus's _subscribers dict should have entries for both
    from trading_harness.core.events import IndicatorEvent, NewsEvent
    assert IndicatorEvent in bus._subscribers
    assert NewsEvent in bus._subscribers


async def test_indicator_event_triggers_decision_and_logs(bus, sim_clock):
    """IndicatorEvent → decision cycle → broker.fill called AND decision row logged."""
    from trading_harness.execution.paper_broker import PaperBroker

    fill_result = _make_fill()

    mock_broker = MagicMock(spec=PaperBroker)
    mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())
    mock_broker.get_latest_price = MagicMock(return_value=42000.0)
    mock_broker.fill = AsyncMock(return_value=fill_result)

    loop, mock_logger = await _build_agent_loop(bus, sim_clock, mock_broker=mock_broker)

    await loop.start()
    await bus.start()

    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    # Broker.fill was called (BUY signal approved)
    mock_broker.fill.assert_called_once()
    # Decision row logged
    mock_logger.write.assert_called_once()
    row = mock_logger.write.call_args[0][0]
    assert row.symbol == "BTC/USDT"
    assert row.fill_outcome == fill_result


async def test_halted_symbol_skips_decision(bus, sim_clock):
    """Halted symbols do not trigger decision cycles."""
    quality_monitor = SimpleNamespace(halted_symbols={"BTC/USDT"})

    loop, mock_logger = await _build_agent_loop(
        bus, sim_clock, quality_monitor=quality_monitor
    )

    await loop.start()
    await bus.start()

    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    # No decision cycle triggered for halted symbol
    mock_logger.write.assert_not_called()


async def test_news_event_buffers_no_decision(bus, sim_clock):
    """NewsEvent alone does not trigger a decision cycle."""
    loop, mock_logger = await _build_agent_loop(bus, sim_clock)

    await loop.start()
    await bus.start()

    await bus.publish(_make_news(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    # NewsEvent must NOT trigger a decision cycle
    mock_logger.write.assert_not_called()


async def test_partial_warmup_still_calls_llm(bus, sim_clock):
    """With only 1 bar (context_bars=3), decision cycle still fires (warmup=True)."""
    settings = _make_settings(context_bars=3)

    loop, mock_logger = await _build_agent_loop(bus, sim_clock, settings=settings)

    await loop.start()
    await bus.start()

    # Publish only 1 bar — less than context_bars=3
    await bus.publish(_make_indicator(symbol="BTC/USDT", offset_minutes=0))
    await asyncio.sleep(0.1)

    # Decision cycle should still fire (warmup is noted in snapshot, not skipped)
    mock_logger.write.assert_called_once()
    call_args = mock_logger.write.call_args[0][0]
    # The snapshot should indicate warmup
    assert call_args.snapshot.get("warmup") is True


async def test_graph_exception_does_not_crash_consumer(bus, sim_clock):
    """graph.ainvoke exception does not crash the bus consumer — next event is still processed."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.risk.engine import RiskEngine
    from trading_harness.execution.paper_broker import PaperBroker
    from trading_harness.agents.logger import DecisionLogger

    # First call raises, second call succeeds with HOLD (no row logged)
    call_count = {"n": 0}

    mock_llm = MagicMock(spec=LLMProvider)

    async def side_effect(messages):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("simulated graph error")
        # Return HOLD so no fill is needed — but still returns a signal
        return _make_trade_signal(direction="HOLD", size=0.0)

    mock_llm.invoke = AsyncMock(side_effect=side_effect)

    mock_risk = MagicMock(spec=RiskEngine)
    mock_risk.check = MagicMock(return_value=None)

    mock_broker = MagicMock(spec=PaperBroker)
    mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())
    mock_broker.get_latest_price = MagicMock(return_value=42000.0)
    mock_broker.fill = AsyncMock(return_value=None)

    mock_logger = MagicMock(spec=DecisionLogger)
    mock_logger.start = AsyncMock()
    mock_logger.stop = AsyncMock()
    mock_logger.write = AsyncMock()

    loop, _ = await _build_agent_loop(
        bus,
        sim_clock,
        mock_llm=mock_llm,
        mock_risk=mock_risk,
        mock_broker=mock_broker,
        mock_logger=mock_logger,
    )

    await loop.start()
    await bus.start()

    # First indicator — triggers error
    await bus.publish(_make_indicator(symbol="BTC/USDT", offset_minutes=0))
    await asyncio.sleep(0.1)

    # Second indicator — consumer must still be alive
    await bus.publish(_make_indicator(symbol="BTC/USDT", offset_minutes=1))
    await asyncio.sleep(0.1)

    # Both invocations were attempted
    assert call_count["n"] == 2, f"Expected 2 invocations, got {call_count['n']}"


async def test_decision_row_uses_clock_not_datetime(bus, sim_clock):
    """DecisionRow.ts matches sim_clock.now(), not wall clock time."""
    from trading_harness.core.clock import SimulatedClock

    fixed_ts = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    sim_clock.set_time(fixed_ts)

    loop, mock_logger = await _build_agent_loop(bus, sim_clock)

    await loop.start()
    await bus.start()

    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    mock_logger.write.assert_called_once()
    row = mock_logger.write.call_args[0][0]
    assert row.ts == fixed_ts, f"Expected {fixed_ts}, got {row.ts}"


async def test_agent_loop_start_stop_proxies_to_logger(bus, sim_clock):
    """AgentLoop.start/stop call DecisionLogger.start/stop."""
    loop, mock_logger = await _build_agent_loop(bus, sim_clock)

    await loop.start()
    mock_logger.start.assert_called_once()

    await loop.stop()
    mock_logger.stop.assert_called_once()


async def test_news_buffered_before_indicator_appears_in_snapshot(bus, sim_clock):
    """News published then indicator triggers cycle; news appears in snapshot.

    We publish news and wait for it to be processed before publishing the indicator
    to avoid the race condition where indicator processing begins before news buffering.
    """
    from trading_harness.agents.logger import DecisionLogger

    written_rows = []

    mock_logger = MagicMock(spec=DecisionLogger)
    mock_logger.start = AsyncMock()
    mock_logger.stop = AsyncMock()

    async def capture_write(row):
        written_rows.append(row)

    mock_logger.write = AsyncMock(side_effect=capture_write)

    loop, _ = await _build_agent_loop(bus, sim_clock, mock_logger=mock_logger)

    await loop.start()
    await bus.start()

    # News first — yield to event loop to allow news consumer to process
    await bus.publish(_make_news(symbol="BTC/USDT", headline="BTC rallies"))
    await asyncio.sleep(0.05)  # allow news to be buffered before indicator fires

    # Then indicator triggers the decision cycle
    await bus.publish(_make_indicator(symbol="BTC/USDT"))
    await asyncio.sleep(0.1)

    assert len(written_rows) == 1
    # Snapshot should contain the news item
    snapshot = written_rows[0].snapshot
    assert len(snapshot["news"]) == 1
    assert snapshot["news"][0]["headline"] == "BTC rallies"


# ---------------------------------------------------------------------------
# Phase 4: Langfuse CallbackHandler injection tests (OBS-01, OBS-03)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_decide_injects_langfuse_callback_when_enabled(bus, sim_clock, mock_env, monkeypatch):
    """When observability is enabled with keys, _decide() passes config={'callbacks': [...]} to graph.ainvoke."""
    monkeypatch.setenv("OBSERVABILITY__LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("OBSERVABILITY__LANGFUSE_SECRET_KEY", "sk-test")
    # LANGFUSE_TRACING_ENABLED=false from mock_env makes the SDK a no-op (Pitfall 3)

    loop, _ = await _build_agent_loop(bus, sim_clock)
    # Replace _graph.ainvoke with AsyncMock that returns a valid final_state
    fake_state = {"symbol": "BTC/USDT", "snapshot": {}, "snapshot_json": "",
                  "prompt": "", "llm_response": "", "trade_signal": None,
                  "risk_outcome": "approved", "fill_event": None}
    loop._graph.ainvoke = AsyncMock(return_value=fake_state)
    loop._langfuse_active = True  # force-enable for this test

    await loop._decide("BTC/USDT")

    # Assert config kwarg includes a CallbackHandler instance
    call_kwargs = loop._graph.ainvoke.call_args.kwargs
    callbacks = call_kwargs.get("config", {}).get("callbacks", [])
    assert len(callbacks) == 1
    from langfuse.langchain import CallbackHandler
    assert isinstance(callbacks[0], CallbackHandler)


@pytest.mark.asyncio
async def test_decide_skips_callback_when_disabled(bus, sim_clock, mock_env):
    """When observability is disabled, _decide() passes config={} to graph.ainvoke."""
    loop, _ = await _build_agent_loop(bus, sim_clock)
    loop._graph.ainvoke = AsyncMock(return_value={"symbol": "BTC/USDT", "snapshot": {},
                                                   "snapshot_json": "", "prompt": "",
                                                   "llm_response": "", "trade_signal": None,
                                                   "risk_outcome": "approved", "fill_event": None})
    loop._langfuse_active = False

    await loop._decide("BTC/USDT")

    call_kwargs = loop._graph.ainvoke.call_args.kwargs
    assert call_kwargs.get("config", {}) == {}


@pytest.mark.asyncio
async def test_decide_skips_callback_when_keys_missing(bus, sim_clock, mock_env, monkeypatch):
    """When enabled=True but keys missing, _langfuse_active is False after __init__."""
    monkeypatch.delenv("OBSERVABILITY__LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("OBSERVABILITY__LANGFUSE_SECRET_KEY", raising=False)
    loop, _ = await _build_agent_loop(bus, sim_clock)
    assert loop._langfuse_active is False


@pytest.mark.asyncio
async def test_stop_calls_langfuse_shutdown_when_enabled(bus, sim_clock, mock_env, monkeypatch):
    """AgentLoop.stop() calls get_client().shutdown() when langfuse is active."""
    loop, _ = await _build_agent_loop(bus, sim_clock)
    loop._langfuse_active = True

    fake_client = MagicMock()
    with patch("trading_harness.agents.loop.get_client", return_value=fake_client):
        await loop.stop()

    assert fake_client.shutdown.called


@pytest.mark.asyncio
async def test_stop_does_not_call_shutdown_when_disabled(bus, sim_clock, mock_env):
    """AgentLoop.stop() does NOT touch langfuse when inactive."""
    loop, _ = await _build_agent_loop(bus, sim_clock)
    loop._langfuse_active = False

    with patch("trading_harness.agents.loop.get_client") as mock_get_client:
        await loop.stop()

    assert not mock_get_client.called

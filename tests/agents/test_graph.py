"""Tests for graph.py — 4-node LangGraph StateGraph.

TDD RED phase: these tests are written BEFORE graph.py exists.
"""
import asyncio
from datetime import datetime, timezone
from typing import Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

from trading_harness.core.events import FillEvent, TradeSignal


# --- Factory helpers ---

def _make_trade_signal(
    direction="BUY",
    size=0.1,
    symbol="BTC/USDT",
    agent_id="test-agent",
    ts=None,
):
    ts = ts or datetime(2024, 1, 1, tzinfo=timezone.utc)
    return TradeSignal(
        timestamp=ts,
        symbol=symbol,
        direction=direction,
        size=size,
        rationale="test rationale",
        confidence=0.75,
        agent_id=agent_id,
    )


def _make_fill_event(symbol="BTC/USDT", direction="BUY", quantity=10.0, fill_price=42100.0):
    return FillEvent(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol=symbol,
        direction=direction,
        quantity=quantity,
        fill_price=fill_price,
    )


def _make_snapshot():
    return {
        "symbol": "BTC/USDT",
        "available_bars": 3,
        "context_bars_target": 3,
        "warmup": False,
        "indicators": [
            {"ts": "2024-01-01T00:00:00", "sma": 42000.0, "rsi": 55.0, "vwap": 41900.0}
        ],
        "news": [],
    }


def _build_graph(
    mock_llm_provider,
    mock_risk_engine,
    mock_paper_broker,
    mock_bus=None,
    mock_clock=None,
    agent_id="test-agent",
):
    from trading_harness.agents.graph import build_agent_graph
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock

    if mock_bus is None:
        mock_bus = MagicMock(spec=EventBus)
        mock_bus.publish = AsyncMock()
    if mock_clock is None:
        mock_clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    return build_agent_graph(
        llm_provider=mock_llm_provider,
        risk_engine=mock_risk_engine,
        paper_broker=mock_paper_broker,
        bus=mock_bus,
        clock=mock_clock,
        agent_id=agent_id,
    )


# --- Tests ---

def test_build_agent_graph_returns_compiled_graph():
    """build_agent_graph returns a compiled LangGraph object (has ainvoke method)."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.risk.engine import RiskEngine
    from trading_harness.execution.paper_broker import PaperBroker

    mock_llm = MagicMock(spec=LLMProvider)
    mock_risk = MagicMock(spec=RiskEngine)
    mock_broker = MagicMock(spec=PaperBroker)

    graph = _build_graph(mock_llm, mock_risk, mock_broker)

    assert hasattr(graph, "ainvoke"), "compiled graph must have ainvoke"


async def test_full_cycle_buy_signal_produces_fill():
    """BUY signal with risk approval produces fill_event in final state."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.risk.engine import RiskEngine
    from trading_harness.execution.paper_broker import PaperBroker

    buy_signal = _make_trade_signal(direction="BUY", size=0.1)
    fill = _make_fill_event()

    mock_llm = MagicMock(spec=LLMProvider)
    mock_llm.invoke = AsyncMock(return_value=buy_signal)

    mock_risk = MagicMock(spec=RiskEngine)
    mock_risk.check = MagicMock(return_value=None)  # no exception = approved

    mock_broker = MagicMock(spec=PaperBroker)
    mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())
    mock_broker.get_latest_price = MagicMock(return_value=42000.0)
    mock_broker.fill = AsyncMock(return_value=fill)

    graph = _build_graph(mock_llm, mock_risk, mock_broker)

    initial_state = {
        "symbol": "BTC/USDT",
        "snapshot": _make_snapshot(),
    }
    final_state = await graph.ainvoke(initial_state)

    assert final_state["risk_outcome"] == "approved"
    assert final_state["fill_event"] is not None
    assert final_state["fill_event"].direction == "BUY"


async def test_risk_rejection_no_fill():
    """Risk rejection produces rejected risk_outcome and None fill_event."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.risk.engine import RiskEngine, RiskViolationError
    from trading_harness.execution.paper_broker import PaperBroker

    big_signal = _make_trade_signal(direction="BUY", size=0.5)

    mock_llm = MagicMock(spec=LLMProvider)
    mock_llm.invoke = AsyncMock(return_value=big_signal)

    mock_risk = MagicMock(spec=RiskEngine)
    mock_risk.check = MagicMock(
        side_effect=RiskViolationError("per-trade cap: size=50.00% > limit=25.00%")
    )

    mock_broker = MagicMock(spec=PaperBroker)
    mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())
    mock_broker.get_latest_price = MagicMock(return_value=42000.0)
    mock_broker.fill = AsyncMock(return_value=None)

    mock_bus = MagicMock()
    mock_bus.publish = AsyncMock()

    graph = _build_graph(mock_llm, mock_risk, mock_broker, mock_bus=mock_bus)

    initial_state = {
        "symbol": "BTC/USDT",
        "snapshot": _make_snapshot(),
    }
    final_state = await graph.ainvoke(initial_state)

    assert final_state["risk_outcome"].startswith("rejected")
    assert final_state["fill_event"] is None
    # broker.fill must NOT have been called
    mock_broker.fill.assert_not_called()


async def test_hold_signal_no_fill():
    """HOLD signal: risk approves but no fill produced."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.risk.engine import RiskEngine
    from trading_harness.execution.paper_broker import PaperBroker

    hold_signal = _make_trade_signal(direction="HOLD", size=0.0)

    mock_llm = MagicMock(spec=LLMProvider)
    mock_llm.invoke = AsyncMock(return_value=hold_signal)

    mock_risk = MagicMock(spec=RiskEngine)
    mock_risk.check = MagicMock(return_value=None)

    mock_broker = MagicMock(spec=PaperBroker)
    mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())
    mock_broker.get_latest_price = MagicMock(return_value=42000.0)
    mock_broker.fill = AsyncMock(return_value=None)

    graph = _build_graph(mock_llm, mock_risk, mock_broker)

    initial_state = {
        "symbol": "BTC/USDT",
        "snapshot": _make_snapshot(),
    }
    final_state = await graph.ainvoke(initial_state)

    assert final_state["risk_outcome"] == "approved"
    assert final_state["fill_event"] is None


async def test_llm_error_short_circuits():
    """LLMOutputError from invoke sets error field and skips risk/fill nodes."""
    from trading_harness.agents.llm_provider import LLMProvider, LLMOutputError
    from trading_harness.risk.engine import RiskEngine
    from trading_harness.execution.paper_broker import PaperBroker

    mock_llm = MagicMock(spec=LLMProvider)
    mock_llm.invoke = AsyncMock(side_effect=LLMOutputError("bad output"))

    mock_risk = MagicMock(spec=RiskEngine)
    mock_broker = MagicMock(spec=PaperBroker)
    mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())
    mock_broker.fill = AsyncMock(return_value=None)

    graph = _build_graph(mock_llm, mock_risk, mock_broker)

    initial_state = {
        "symbol": "BTC/USDT",
        "snapshot": _make_snapshot(),
    }
    final_state = await graph.ainvoke(initial_state)

    assert final_state.get("error") is not None
    assert final_state.get("fill_event") is None
    # Risk engine should NOT have been called
    mock_risk.check.assert_not_called()


async def test_timestamp_stamped_by_clock_not_llm():
    """TradeSignal.timestamp is stamped by clock.now(), not taken from LLM output."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.risk.engine import RiskEngine
    from trading_harness.execution.paper_broker import PaperBroker
    from trading_harness.core.clock import SimulatedClock

    fixed_ts = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    sim_clock = SimulatedClock(start=fixed_ts)

    # LLM returns signal with a DIFFERENT timestamp (e.g., epoch)
    llm_ts = datetime(2020, 1, 1, tzinfo=timezone.utc)
    buy_signal = _make_trade_signal(direction="BUY", size=0.1, ts=llm_ts)
    fill = _make_fill_event()

    mock_llm = MagicMock(spec=LLMProvider)
    mock_llm.invoke = AsyncMock(return_value=buy_signal)

    mock_risk = MagicMock(spec=RiskEngine)
    mock_risk.check = MagicMock(return_value=None)

    mock_broker = MagicMock(spec=PaperBroker)
    mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())
    mock_broker.get_latest_price = MagicMock(return_value=42000.0)
    mock_broker.fill = AsyncMock(return_value=fill)

    graph = _build_graph(mock_llm, mock_risk, mock_broker, mock_clock=sim_clock)

    initial_state = {
        "symbol": "BTC/USDT",
        "snapshot": _make_snapshot(),
    }
    final_state = await graph.ainvoke(initial_state)

    # The stamped timestamp must be clock.now() = fixed_ts, NOT the LLM's timestamp
    assert final_state["trade_signal"].timestamp == fixed_ts


async def test_risk_violation_publishes_system_event():
    """Risk violation publishes SystemEvent(RISK_VIOLATION) to bus."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.risk.engine import RiskEngine, RiskViolationError
    from trading_harness.execution.paper_broker import PaperBroker
    from trading_harness.core.events import SystemEvent, SystemEventKind

    big_signal = _make_trade_signal(direction="BUY", size=0.5)

    mock_llm = MagicMock(spec=LLMProvider)
    mock_llm.invoke = AsyncMock(return_value=big_signal)

    mock_risk = MagicMock(spec=RiskEngine)
    mock_risk.check = MagicMock(
        side_effect=RiskViolationError("per-trade cap exceeded")
    )

    mock_broker = MagicMock(spec=PaperBroker)
    mock_broker.get_portfolio_state = MagicMock(return_value=MagicMock())

    published = []
    mock_bus = MagicMock()
    mock_bus.publish = AsyncMock(side_effect=lambda e: published.append(e))

    graph = _build_graph(mock_llm, mock_risk, mock_broker, mock_bus=mock_bus)

    initial_state = {
        "symbol": "BTC/USDT",
        "snapshot": _make_snapshot(),
    }
    await graph.ainvoke(initial_state)

    system_events = [e for e in published if isinstance(e, SystemEvent)]
    assert len(system_events) == 1
    assert system_events[0].kind == SystemEventKind.RISK_VIOLATION

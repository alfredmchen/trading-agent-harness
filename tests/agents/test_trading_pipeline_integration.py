"""Integration tests for TradingPipeline — end-to-end Phase 3 composition.

TDD RED phase: tests written BEFORE pipeline.py is implemented.
Covers ROADMAP Phase 3 success criteria 1-5.

Success criteria tested:
  1. Provider swap: config change only — no code change (test_provider_swap_no_code_change)
  2. Structured trade signal from market context (test_full_loop_bar_to_fill_to_decision_row)
  3. Risk rejection: RISK_VIOLATION published, no fill (test_risk_rejection_publishes_system_event_no_fill)
  4. Paper broker fill with position tracking (test_full_loop_bar_to_fill_to_decision_row)
  5. Structured JSON decision log entry (test_full_loop_bar_to_fill_to_decision_row)
"""
import asyncio
import sqlite3
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from trading_harness.core.events import BarEvent, FillEvent, SystemEvent, SystemEventKind, TradeSignal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_bar(symbol="BTC/USDT", close=100.0, offset_minutes=0):
    return BarEvent(
        timestamp=datetime(2024, 1, 1, 0, offset_minutes, 0, tzinfo=timezone.utc),
        symbol=symbol,
        interval="1m",
        source="test",
        open=close - 0.5,
        high=close + 1.0,
        low=close - 1.0,
        close=close,
        volume=1000.0,
        bar_start_time=datetime(2024, 1, 1, 0, offset_minutes, 0, tzinfo=timezone.utc),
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


def _make_risk_violation_signal(symbol="BTC/USDT"):
    """Signal that will violate the per-trade cap (size > max_trade_size=0.25)."""
    return TradeSignal(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol=symbol,
        direction="BUY",
        size=0.5,  # exceeds max_trade_size=0.25
        rationale="oversized test",
        confidence=0.5,
        agent_id="test-agent",
    )


async def _build_pipeline(
    bus,
    sim_clock,
    settings,
    mock_llm_provider,
    tmp_path,
    monkeypatch,
):
    """Build TradingPipeline with mock LLMProvider and tmp_path SQLite."""
    from trading_harness.agents.pipeline import TradingPipeline

    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))

    # Reload settings with updated env var
    from trading_harness.config.settings import Settings
    new_settings = Settings(
        _env_file="/nonexistent/.env",
    )

    pipeline = TradingPipeline(
        bus=bus,
        clock=sim_clock,
        settings=new_settings,
        llm_provider_override=mock_llm_provider,
    )
    return pipeline


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

async def test_full_loop_bar_to_fill_to_decision_row(
    bus, sim_clock, mock_env, tmp_path, monkeypatch
):
    """End-to-end: 5 BarEvents → IndicatorEvent → AgentLoop → BUY → Fill + DecisionRow.

    Covers ROADMAP Phase 3 success criteria 2, 4, 5.
    Uses short indicator periods (SMA=2, RSI=2) so warmup completes quickly.
    """
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.config.settings import Settings

    # monkeypatch.chdir so _validate_db_path treats tmp_path as project root
    monkeypatch.chdir(tmp_path)
    db_path = str(tmp_path / "test.db")
    monkeypatch.setenv("AGENT__REASONING_DB", db_path)
    # Use short indicator periods so warmup completes after 3 bars (SMA=2, RSI=2 needs 3 bars)
    monkeypatch.setenv("INDICATORS__SMA_PERIOD", "2")
    monkeypatch.setenv("INDICATORS__RSI_PERIOD", "2")
    settings = Settings(_env_file="/nonexistent/.env")

    # Mock LLMProvider to return BUY signal without real LLM calls
    mock_llm = MagicMock()
    mock_llm.invoke = AsyncMock(return_value=_make_trade_signal(direction="BUY", size=0.1))

    pipeline = TradingPipeline(
        bus=bus,
        clock=sim_clock,
        settings=settings,
        llm_provider_override=mock_llm,
    )

    fill_events = []

    @bus.subscribe(FillEvent)
    async def _capture_fill(event: FillEvent) -> None:
        fill_events.append(event)

    await pipeline.start(run_adapters=False)

    # Publish 5 BarEvents with increasing close prices to warm up indicators
    for i, close in enumerate([100.0, 101.0, 102.0, 103.0, 104.0]):
        await bus.publish(_make_bar(symbol="BTC/USDT", close=close, offset_minutes=i))
        await asyncio.sleep(0.05)

    # Allow indicator engine + agent loop to process
    await asyncio.sleep(0.3)

    await pipeline.stop()

    # Success criterion 2: at least 1 FillEvent on bus
    assert len(fill_events) >= 1, (
        f"Expected at least 1 FillEvent, got {len(fill_events)}"
    )

    # Success criteria 4 & 5: at least 1 DecisionRow in SQLite
    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.execute("SELECT COUNT(*) FROM decisions")
        count = cursor.fetchone()[0]
    finally:
        conn.close()

    assert count >= 1, f"Expected >= 1 decision row, got {count}"


async def test_risk_rejection_publishes_system_event_no_fill(
    bus, sim_clock, mock_env, tmp_path, monkeypatch
):
    """Risk violation: SystemEvent(RISK_VIOLATION) on bus, NO FillEvent.

    Covers ROADMAP Phase 3 success criterion 3.
    """
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.config.settings import Settings

    monkeypatch.chdir(tmp_path)
    db_path = str(tmp_path / "test.db")
    monkeypatch.setenv("AGENT__REASONING_DB", db_path)
    # Set max_trade_size low to guarantee rejection
    monkeypatch.setenv("RISK__MAX_TRADE_SIZE", "0.25")
    # Use short indicator periods so warmup completes quickly
    monkeypatch.setenv("INDICATORS__SMA_PERIOD", "2")
    monkeypatch.setenv("INDICATORS__RSI_PERIOD", "2")
    settings = Settings(_env_file="/nonexistent/.env")

    # Mock LLM returning a signal with size=0.5 (exceeds max_trade_size=0.25)
    mock_llm = MagicMock()
    mock_llm.invoke = AsyncMock(
        return_value=_make_risk_violation_signal()
    )

    pipeline = TradingPipeline(
        bus=bus,
        clock=sim_clock,
        settings=settings,
        llm_provider_override=mock_llm,
    )

    fill_events = []
    system_events = []

    @bus.subscribe(FillEvent)
    async def _capture_fill(event: FillEvent) -> None:
        fill_events.append(event)

    @bus.subscribe(SystemEvent)
    async def _capture_system(event: SystemEvent) -> None:
        system_events.append(event)

    await pipeline.start(run_adapters=False)

    # Publish bars to trigger indicator + decision
    for i, close in enumerate([100.0, 101.0, 102.0, 103.0, 104.0]):
        await bus.publish(_make_bar(symbol="BTC/USDT", close=close, offset_minutes=i))
        await asyncio.sleep(0.05)

    await asyncio.sleep(0.3)

    await pipeline.stop()

    # Success criterion 3: at least one RISK_VIOLATION system event
    risk_violations = [
        e for e in system_events
        if e.kind == SystemEventKind.RISK_VIOLATION
    ]
    assert len(risk_violations) >= 1, (
        f"Expected >= 1 RISK_VIOLATION SystemEvent, got {len(system_events)} total system events"
    )

    # No FillEvent should have been published
    assert len(fill_events) == 0, (
        f"Expected 0 FillEvents after risk rejection, got {len(fill_events)}"
    )


async def test_provider_swap_no_code_change(
    bus, sim_clock, mock_env, tmp_path, monkeypatch
):
    """Swapping LLM provider requires only config change — no code changes.

    Covers ROADMAP Phase 3 success criterion 1 (AGENT-01).
    Verifies TradingPipeline constructs with openai provider via llm_provider_override.
    """
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.config.settings import Settings, AgentSettings

    monkeypatch.chdir(tmp_path)
    db_path = str(tmp_path / "test.db")
    monkeypatch.setenv("AGENT__REASONING_DB", db_path)
    # Switch to OpenAI — only config change needed
    monkeypatch.setenv("AGENT__LLM_PROVIDER", "openai")
    monkeypatch.setenv("AGENT__LLM_MODEL", "gpt-4o")
    settings = Settings(_env_file="/nonexistent/.env")

    # Patch init_chat_model to avoid real API calls during construction
    with patch("trading_harness.agents.llm_provider.init_chat_model") as mock_init:
        mock_model = MagicMock()
        mock_model.with_structured_output = MagicMock(return_value=MagicMock())
        mock_init.return_value = mock_model

        openai_provider = LLMProvider(settings=settings.agent)

    pipeline = TradingPipeline(
        bus=bus,
        clock=sim_clock,
        settings=settings,
        llm_provider_override=openai_provider,
    )

    # TradingPipeline must construct successfully with the openai provider
    assert pipeline.agent_loop is not None
    assert pipeline.data_pipeline is not None
    assert pipeline.risk_engine is not None
    assert pipeline.paper_broker is not None
    assert pipeline.decision_logger is not None


async def test_halted_symbol_no_decision(
    bus, sim_clock, mock_env, tmp_path, monkeypatch
):
    """Halted symbol (quality_monitor gate): bars published but no decision row logged."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.config.settings import Settings

    monkeypatch.chdir(tmp_path)
    db_path = str(tmp_path / "test.db")
    monkeypatch.setenv("AGENT__REASONING_DB", db_path)
    # Use short indicator periods so warmup completes quickly
    monkeypatch.setenv("INDICATORS__SMA_PERIOD", "2")
    monkeypatch.setenv("INDICATORS__RSI_PERIOD", "2")
    settings = Settings(_env_file="/nonexistent/.env")

    mock_llm = MagicMock()
    mock_llm.invoke = AsyncMock(return_value=_make_trade_signal())

    pipeline = TradingPipeline(
        bus=bus,
        clock=sim_clock,
        settings=settings,
        llm_provider_override=mock_llm,
    )

    # Force halt on the symbol BEFORE starting by adding to internal mutable set
    # (halted_symbols property returns an immutable frozenset copy)
    pipeline.data_pipeline.quality_monitor._halted_symbols.add("BTC/USDT")

    await pipeline.start(run_adapters=False)

    for i, close in enumerate([100.0, 101.0, 102.0, 103.0, 104.0]):
        await bus.publish(_make_bar(symbol="BTC/USDT", close=close, offset_minutes=i))
        await asyncio.sleep(0.05)

    await asyncio.sleep(0.3)
    await pipeline.stop()

    # No decision rows should be in SQLite (halted symbol skipped)
    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.execute("SELECT COUNT(*) FROM decisions")
        count = cursor.fetchone()[0]
    except sqlite3.OperationalError:
        # Table may not exist if no decisions were written — that's a pass too
        count = 0
    finally:
        conn.close()

    assert count == 0, f"Expected 0 decision rows for halted symbol, got {count}"


async def test_trading_pipeline_construction_order(
    bus, sim_clock, mock_env, tmp_path, monkeypatch
):
    """TradingPipeline components are constructed before bus.start() — Pitfall 5.

    Verifies subscriber registration order: all subscribers registered at construction
    time before any start() call.
    """
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.config.settings import Settings
    from trading_harness.core.events import BarEvent, IndicatorEvent, NewsEvent

    monkeypatch.chdir(tmp_path)
    db_path = str(tmp_path / "test.db")
    monkeypatch.setenv("AGENT__REASONING_DB", db_path)
    settings = Settings(_env_file="/nonexistent/.env")

    mock_llm = MagicMock()
    mock_llm.invoke = AsyncMock(return_value=_make_trade_signal())

    # Construct pipeline — bus not started yet
    pipeline = TradingPipeline(
        bus=bus,
        clock=sim_clock,
        settings=settings,
        llm_provider_override=mock_llm,
    )

    # All bus subscribers must be registered at construction time (Pitfall 5)
    assert BarEvent in bus._subscribers, "PaperBroker must subscribe to BarEvent at __init__"
    assert IndicatorEvent in bus._subscribers, "AgentLoop must subscribe to IndicatorEvent at __init__"
    assert NewsEvent in bus._subscribers, "AgentLoop must subscribe to NewsEvent at __init__"

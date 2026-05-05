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


# ===========================================================================
# Phase 5: Live mode integration tests (RISK-03)
# ===========================================================================


@pytest.fixture
def live_settings(mock_env, monkeypatch):
    """Settings configured for execution_mode=live with a kill switch token."""
    monkeypatch.setenv("EXECUTION_MODE", "live")
    monkeypatch.setenv("LIVE_BROKER__KILL_SWITCH_TOKEN", "live-test-token-with-sufficient-entropy")
    monkeypatch.setenv("LIVE_BROKER__KILL_SWITCH_HOST", "127.0.0.1")
    monkeypatch.setenv("LIVE_BROKER__KILL_SWITCH_PORT", "0")  # OS-assigned
    monkeypatch.setenv("LIVE_BROKER__RECONCILIATION_TIMEOUT_SECONDS", "5")
    from trading_harness.config.settings import load_settings
    return load_settings()


def _make_alpaca_mock():
    """Mock alpaca TradingClient — no positions, no orders."""
    mock_client = MagicMock()
    mock_client.get_all_positions.return_value = []
    return mock_client


def _make_ccxt_mock():
    """Mock ccxt.async_support.binance — empty balance, no orders."""
    mock_exchange = AsyncMock()
    mock_exchange.fetch_balance.return_value = {}
    mock_exchange.close = AsyncMock()
    return mock_exchange


async def test_pipeline_paper_mode_no_live_components(bus, sim_clock, mock_env):
    """Paper mode: alpaca_broker, binance_broker, _orders_table, _kill_server all None."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.config.settings import load_settings

    settings = load_settings()
    assert settings.execution_mode == "paper"

    mock_llm = MagicMock(spec=LLMProvider)
    pipeline = TradingPipeline(
        bus=bus, clock=sim_clock, settings=settings,
        llm_provider_override=mock_llm,
    )
    assert pipeline.alpaca_broker is None
    assert pipeline.binance_broker is None
    assert pipeline._orders_table is None
    assert pipeline._kill_server is None
    assert pipeline._reconciler is None


async def test_pipeline_live_mode_constructs_all_components(
    bus, sim_clock, live_settings, monkeypatch
):
    """Live mode: alpaca_broker, binance_broker, _orders_table, _kill_server, _reconciler all set."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.agents.pipeline import TradingPipeline

    mock_llm = MagicMock(spec=LLMProvider)
    monkeypatch.setenv("AGENT__REASONING_DB", ":memory:")
    # Reload settings so AGENT__REASONING_DB takes effect
    from trading_harness.config.settings import load_settings
    settings = load_settings()
    assert settings.execution_mode == "live"

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=_make_alpaca_mock()):
        with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=_make_ccxt_mock()):
            pipeline = TradingPipeline(
                bus=bus, clock=sim_clock, settings=settings,
                llm_provider_override=mock_llm,
            )

    assert pipeline.alpaca_broker is not None
    assert pipeline.binance_broker is not None
    assert pipeline._orders_table is not None
    assert pipeline._kill_server is not None
    assert pipeline._reconciler is not None
    # paper_broker keyword for AgentLoop wiring is the alpaca broker in live mode
    assert pipeline.paper_broker is pipeline.alpaca_broker


async def test_pipeline_live_mode_start_stop_lifecycle(
    bus, sim_clock, live_settings, monkeypatch
):
    """start() runs reconcile + kill server; stop() tears down cleanly."""
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.agents.pipeline import TradingPipeline

    mock_llm = MagicMock(spec=LLMProvider)
    monkeypatch.setenv("AGENT__REASONING_DB", ":memory:")
    from trading_harness.config.settings import load_settings
    settings = load_settings()

    alpaca_mock = _make_alpaca_mock()
    ccxt_mock = _make_ccxt_mock()

    # Patch asyncio.to_thread inside alpaca_broker so reconcile() can run synchronously
    async def fake_to_thread(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=alpaca_mock):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=fake_to_thread):
            with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=ccxt_mock):
                pipeline = TradingPipeline(
                    bus=bus, clock=sim_clock, settings=settings,
                    llm_provider_override=mock_llm,
                )
                await pipeline.start(run_adapters=False)
                try:
                    # Reconcile fetched both brokers' positions
                    assert alpaca_mock.get_all_positions.call_count >= 1
                    assert ccxt_mock.fetch_balance.call_count >= 1
                    # Kill server task created
                    assert pipeline._kill_server_task is not None
                finally:
                    await pipeline.stop()
                # ccxt exchange closed on stop (T-5-11)
                assert ccxt_mock.close.call_count >= 1


async def test_pipeline_live_mode_without_token_skips_kill_server(
    bus, sim_clock, mock_env, monkeypatch
):
    """If LIVE_BROKER__KILL_SWITCH_TOKEN is unset, _kill_server stays None."""
    monkeypatch.setenv("EXECUTION_MODE", "live")
    monkeypatch.delenv("LIVE_BROKER__KILL_SWITCH_TOKEN", raising=False)
    monkeypatch.setenv("AGENT__REASONING_DB", ":memory:")
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.config.settings import load_settings

    settings = load_settings()
    mock_llm = MagicMock(spec=LLMProvider)

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=_make_alpaca_mock()):
        with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=_make_ccxt_mock()):
            pipeline = TradingPipeline(
                bus=bus, clock=sim_clock, settings=settings,
                llm_provider_override=mock_llm,
            )
    assert pipeline._kill_server is None
    # Other live components still present
    assert pipeline.alpaca_broker is not None
    assert pipeline._reconciler is not None


async def test_pipeline_live_mode_binance_not_wired_to_agent_loop(
    bus, sim_clock, mock_env, monkeypatch
):
    """WR-07: BinanceLiveBroker is NOT wired into AgentLoop by design.

    All fills from the agent loop are routed through AlpacaLiveBroker (paper_broker).
    BinanceLiveBroker participates only in reconciliation and price tracking.
    This test documents and asserts the known architectural limitation.
    """
    monkeypatch.setenv("EXECUTION_MODE", "live")
    monkeypatch.setenv("LIVE_BROKER__KILL_SWITCH_TOKEN", "live-test-token-with-sufficient-entropy")
    monkeypatch.setenv("AGENT__REASONING_DB", ":memory:")
    from trading_harness.agents.llm_provider import LLMProvider
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.config.settings import load_settings

    settings = load_settings()
    mock_llm = MagicMock(spec=LLMProvider)

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=_make_alpaca_mock()):
        with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=_make_ccxt_mock()):
            pipeline = TradingPipeline(
                bus=bus, clock=sim_clock, settings=settings,
                llm_provider_override=mock_llm,
            )

    # By design: AgentLoop is wired to alpaca_broker (paper_broker), not binance_broker
    assert pipeline.paper_broker is pipeline.alpaca_broker
    # BinanceLiveBroker is constructed but not used as the fill broker for the agent loop
    assert pipeline.binance_broker is not None
    assert pipeline.paper_broker is not pipeline.binance_broker

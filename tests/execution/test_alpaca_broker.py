"""Tests for AlpacaLiveBroker (Phase 5: RISK-03, D-02, D-11, D-12).

Mocking strategy:
- TradingClient is patched at module path `trading_harness.execution.alpaca_broker.TradingClient`
- asyncio.to_thread is patched to call the wrapped function synchronously
- OrdersTable uses :memory: SQLite for real upsert/exists semantics
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

# Module-level skip if alpaca-py not installed
pytest.importorskip("alpaca")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_signal(direction="BUY", size=0.10, symbol="AAPL"):
    from trading_harness.core.events import TradeSignal
    return TradeSignal(
        symbol=symbol,
        direction=direction,
        size=size,
        rationale="test",
        agent_id="test-agent",
        timestamp=datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
    )


async def _fake_to_thread(fn, *args, **kwargs):
    """Patch target for asyncio.to_thread that calls the sync function inline."""
    return fn(*args, **kwargs)


def _make_mock_order(*, status="filled", filled_qty="10", filled_avg_price="150.25", qty="10"):
    order = MagicMock()
    order.id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    order.status = status
    order.filled_qty = filled_qty
    order.filled_avg_price = filled_avg_price
    order.qty = qty
    return order


def _make_api_error(status_code: int) -> "APIError":
    """Create an APIError with the given HTTP status_code via mock http_error."""
    from alpaca.common.exceptions import APIError
    mock_http_error = MagicMock()
    mock_http_error.response.status_code = status_code
    return APIError("test error", http_error=mock_http_error)


@pytest.fixture
async def orders_table():
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    await table.start()
    yield table
    await table.stop()


@pytest.fixture
def settings_with_alpaca(mock_env):
    from trading_harness.config.settings import load_settings
    return load_settings()


# ---------------------------------------------------------------------------
# Construction guard (T-5-01)
# ---------------------------------------------------------------------------

async def test_alpaca_init_missing_keys_raises(bus, sim_clock, monkeypatch):
    """INFRA-04 guard: missing ALPACA_API_KEY raises ValueError before constructing TradingClient."""
    monkeypatch.setenv("BINANCE_API_KEY", "x")
    monkeypatch.setenv("BINANCE_API_SECRET", "x")
    monkeypatch.delenv("ALPACA_API_KEY", raising=False)
    monkeypatch.delenv("ALPACA_API_SECRET", raising=False)
    from trading_harness.config.settings import load_settings
    settings = load_settings()
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    await table.start()
    try:
        with pytest.raises(ValueError, match="ALPACA_API_KEY"):
            AlpacaLiveBroker(bus=bus, clock=sim_clock, settings=settings, orders_table=table)
    finally:
        await table.stop()


# ---------------------------------------------------------------------------
# Idempotency (D-11, T-5-04)
# ---------------------------------------------------------------------------

async def test_alpaca_idempotency_existing_order_not_resubmitted(
    bus, sim_clock, settings_with_alpaca, orders_table
):
    """D-11: when get_order_by_client_id returns an existing filled order, submit_order is NOT called."""
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker

    mock_client = MagicMock()
    mock_client.get_order_by_client_id.return_value = _make_mock_order()
    mock_client.submit_order.side_effect = AssertionError("submit_order MUST NOT be called")

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=_fake_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            fill = await broker.fill(_make_signal(), mid_price=150.0)

    assert fill is not None
    assert fill.symbol == "AAPL"
    assert fill.fill_price == 150.25
    assert mock_client.submit_order.call_count == 0


# ---------------------------------------------------------------------------
# Fresh submission (T-5-05)
# ---------------------------------------------------------------------------

async def test_alpaca_fresh_submit_uses_asyncio_to_thread(
    bus, sim_clock, settings_with_alpaca, orders_table
):
    """T-5-05: submit_order is invoked via asyncio.to_thread when no existing order exists."""
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker

    mock_client = MagicMock()
    mock_client.get_order_by_client_id.side_effect = _make_api_error(404)
    mock_client.submit_order.return_value = _make_mock_order()

    to_thread_calls = []

    async def tracking_to_thread(fn, *args, **kwargs):
        to_thread_calls.append(getattr(fn, "__name__", str(fn)))
        return fn(*args, **kwargs)

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=tracking_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            fill = await broker.fill(_make_signal(), mid_price=150.0)

    assert fill is not None
    assert mock_client.submit_order.call_count == 1
    # Both lookup and submit went through asyncio.to_thread
    assert any("get_order_by_client_id" in c for c in to_thread_calls)
    assert any("submit_order" in c for c in to_thread_calls)
    # OrdersTable upserted the str(order.id)
    assert await orders_table.exists("12345678-1234-5678-1234-567812345678") is True


# ---------------------------------------------------------------------------
# 404 vs other APIError (Pitfall 5)
# ---------------------------------------------------------------------------

async def test_alpaca_get_order_422_propagates(
    bus, sim_clock, settings_with_alpaca, orders_table
):
    """Pitfall 5: only 404 returns None; 422 (validation) and other codes propagate.

    AlpacaLiveBroker catches ALL exceptions in fill() at the outer try/except (returns None).
    But the lookup exception itself should NOT be silently swallowed before that point —
    we verify by asserting submit_order is NOT called when lookup raises a non-404 APIError
    and that no FillEvent is returned.
    """
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker

    mock_client = MagicMock()
    mock_client.get_order_by_client_id.side_effect = _make_api_error(422)
    mock_client.submit_order.side_effect = AssertionError("must not submit on lookup error")

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=_fake_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            fill = await broker.fill(_make_signal(), mid_price=150.0)

    assert fill is None
    assert mock_client.submit_order.call_count == 0


# ---------------------------------------------------------------------------
# HOLD signal short-circuit
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Position guard for SELL (WR-02)
# ---------------------------------------------------------------------------

async def test_alpaca_sell_without_position_rejected(
    bus, sim_clock, settings_with_alpaca, orders_table
):
    """WR-02: SELL with no open position returns None without querying the exchange."""
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker

    mock_client = MagicMock()
    mock_client.get_order_by_client_id.side_effect = AssertionError("SELL guard must fire first")
    mock_client.submit_order.side_effect = AssertionError("submit_order must not be called")

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=_fake_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            # No position has been opened — SELL must be rejected
            fill = await broker.fill(_make_signal(direction="SELL"), mid_price=150.0)

    assert fill is None
    assert mock_client.submit_order.call_count == 0


async def test_alpaca_hold_returns_none_no_calls(
    bus, sim_clock, settings_with_alpaca, orders_table
):
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker

    mock_client = MagicMock()
    mock_client.get_order_by_client_id.side_effect = AssertionError("HOLD must not query exchange")

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=_fake_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            fill = await broker.fill(_make_signal(direction="HOLD"), mid_price=150.0)
    assert fill is None
    assert mock_client.get_order_by_client_id.call_count == 0


# ---------------------------------------------------------------------------
# Reconciliation (D-12)
# ---------------------------------------------------------------------------

async def test_alpaca_reconcile_adopts_exchange_state(
    bus, sim_clock, settings_with_alpaca, orders_table
):
    """D-12: reconcile() replaces _positions with exchange data and emits SystemEvent(POSITION_RECONCILIATION)."""
    from trading_harness.core.events import SystemEvent, SystemEventKind
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker

    received_events = []
    @bus.subscribe(SystemEvent)
    async def _capture(event):
        received_events.append(event)

    mock_position = MagicMock()
    mock_position.symbol = "AAPL"
    mock_position.qty = "12.5"
    mock_position.avg_entry_price = "100.00"
    mock_position.current_price = "105.00"

    mock_client = MagicMock()
    mock_client.get_all_positions.return_value = [mock_position]

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=_fake_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            await bus.start()
            try:
                await broker.reconcile()
                # Allow the bus consumer task to deliver the SystemEvent
                import asyncio
                for _ in range(20):
                    await asyncio.sleep(0.01)
                    if received_events:
                        break
            finally:
                bus.halt()

    # _positions adopted from exchange
    positions = broker.get_positions()
    assert "AAPL" in positions
    assert positions["AAPL"].quantity == 12.5
    assert positions["AAPL"].avg_entry_price == 100.0
    # Reconciliation event published (was empty locally → "AAPL" added)
    assert any(e.kind == SystemEventKind.POSITION_RECONCILIATION for e in received_events)


# ---------------------------------------------------------------------------
# Credential redaction (T-5-01)
# ---------------------------------------------------------------------------

async def test_alpaca_api_key_not_in_logs(
    bus, sim_clock, settings_with_alpaca, orders_table, caplog
):
    """T-5-01: structlog must never log API key/secret values."""
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker

    mock_client = MagicMock()
    mock_client.get_order_by_client_id.side_effect = _make_api_error(404)
    mock_client.submit_order.return_value = _make_mock_order()
    mock_client.get_all_positions.return_value = []

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=_fake_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            await broker.start()
            await broker.fill(_make_signal(), mid_price=150.0)
            await broker.reconcile()
            await broker.stop()

    full_log_text = "\n".join(record.message for record in caplog.records)
    full_log_text += "\n" + "\n".join(str(record.args) for record in caplog.records if record.args)
    assert "test-alpaca-key" not in full_log_text
    assert "test-alpaca-secret" not in full_log_text


# ---------------------------------------------------------------------------
# Portfolio state update after fill (CR-02)
# ---------------------------------------------------------------------------

async def test_alpaca_buy_fill_updates_cash_and_position(
    bus, sim_clock, settings_with_alpaca, orders_table
):
    """CR-02: after a BUY fill, _cash decreases and _positions contains the symbol."""
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker
    from trading_harness.execution.paper_broker import INITIAL_CAPITAL

    mock_client = MagicMock()
    mock_client.get_order_by_client_id.side_effect = _make_api_error(404)
    mock_client.submit_order.return_value = _make_mock_order(
        filled_qty="10", filled_avg_price="150.0"
    )

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=_fake_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            fill = await broker.fill(_make_signal(direction="BUY", size=0.10), mid_price=150.0)

    assert fill is not None
    # Cash must have decreased by notional (10 * 150.0 = 1500)
    assert broker._cash < INITIAL_CAPITAL
    assert abs(broker._cash - (INITIAL_CAPITAL - 1500.0)) < 0.01
    # Position must exist
    assert "AAPL" in broker._positions
    assert abs(broker._positions["AAPL"].quantity - 10.0) < 0.01


async def test_alpaca_sell_fill_updates_cash_and_removes_position(
    bus, sim_clock, settings_with_alpaca, orders_table
):
    """CR-02: after BUY then SELL fill, position is removed and cash restored."""
    from trading_harness.execution.alpaca_broker import AlpacaLiveBroker
    from trading_harness.execution.paper_broker import INITIAL_CAPITAL

    mock_client = MagicMock()
    mock_client.get_order_by_client_id.side_effect = _make_api_error(404)
    mock_client.submit_order.return_value = _make_mock_order(
        filled_qty="10", filled_avg_price="150.0"
    )

    with patch("trading_harness.execution.alpaca_broker.TradingClient", return_value=mock_client):
        with patch("trading_harness.execution.alpaca_broker.asyncio.to_thread", side_effect=_fake_to_thread):
            broker = AlpacaLiveBroker(
                bus=bus, clock=sim_clock,
                settings=settings_with_alpaca, orders_table=orders_table,
            )
            # First BUY to establish a position
            await broker.fill(_make_signal(direction="BUY", size=0.10), mid_price=150.0)
            assert "AAPL" in broker._positions
            cash_after_buy = broker._cash

            # Now SELL — should remove position and restore cash
            mock_client.submit_order.return_value = _make_mock_order(
                filled_qty="10", filled_avg_price="155.0"
            )
            await broker.fill(_make_signal(direction="SELL", size=0.10), mid_price=155.0)

    assert "AAPL" not in broker._positions
    assert broker._cash > cash_after_buy  # cash recovered after sell
    assert broker._realized_pnl_today > 0  # profit on sell

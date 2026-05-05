"""Tests for BinanceLiveBroker (Phase 5: RISK-03, D-02, D-03, D-11, D-12).

Mocking strategy:
- ccxt.async_support.binance is patched at `trading_harness.execution.binance_broker.ccxt.binance`
- Each method (fetch_order, create_order, fetch_balance, close) is an AsyncMock
- OrdersTable uses :memory: SQLite for real upsert/exists semantics
"""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("ccxt")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT"):
    from trading_harness.core.events import TradeSignal
    return TradeSignal(
        symbol=symbol,
        direction=direction,
        size=size,
        rationale="test",
        agent_id="test-agent",
        timestamp=datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
    )


def _make_mock_exchange(*, fetch_order_result=None, fetch_order_raises=None,
                       create_order_result=None, balance_result=None,
                       ticker_result=None):
    import ccxt.async_support as ccxt
    ex = AsyncMock()
    if fetch_order_raises is not None:
        ex.fetch_order.side_effect = fetch_order_raises
    else:
        ex.fetch_order.return_value = fetch_order_result
    if create_order_result is not None:
        ex.create_order.return_value = create_order_result
    if balance_result is not None:
        ex.fetch_balance.return_value = balance_result
    # WR-01: fetch_ticker is called after reconcile() to populate latest_price.
    # Default returns a realistic ticker dict; callers may override via ticker_result.
    ex.fetch_ticker.return_value = ticker_result if ticker_result is not None else {"last": 50000.0}
    ex.close = AsyncMock()
    return ex


@pytest.fixture
async def orders_table():
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    await table.start()
    yield table
    await table.stop()


@pytest.fixture
def settings_with_binance(mock_env):
    from trading_harness.config.settings import load_settings
    return load_settings()


# ---------------------------------------------------------------------------
# Construction guard (T-5-01)
# ---------------------------------------------------------------------------

async def test_binance_init_missing_keys_raises(bus, sim_clock, monkeypatch, orders_table):
    """INFRA-04 guard: empty BINANCE_API_KEY raises ValueError."""
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    fake_settings = type("S", (), {
        "binance_api_key": "",
        "binance_api_secret": "secret",
    })()
    with pytest.raises(ValueError, match="BINANCE_API_KEY"):
        BinanceLiveBroker(bus=bus, clock=sim_clock, settings=fake_settings,
                          orders_table=orders_table)


# ---------------------------------------------------------------------------
# Idempotency (D-11, T-5-04, Pitfall 4)
# ---------------------------------------------------------------------------

async def test_binance_order_not_found_triggers_fresh_submit(
    bus, sim_clock, settings_with_binance, orders_table
):
    """D-11: fetch_order raising ccxt.OrderNotFound triggers create_order."""
    import ccxt.async_support as ccxt
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    mock_exchange = _make_mock_exchange(
        fetch_order_raises=ccxt.OrderNotFound("nope"),
        create_order_result={
            "id": "binance-12345",
            "status": "closed",
            "filled": 0.001,
            "average": 50000.0,
            "symbol": "BTC/USDT",
        },
    )
    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        fill = await broker.fill(_make_signal(), mid_price=50000.0)

    assert fill is not None
    assert mock_exchange.create_order.call_count == 1
    assert mock_exchange.fetch_order.call_count == 1
    # OrdersTable received the id
    assert await orders_table.exists("binance-12345") is True


async def test_binance_existing_order_not_resubmitted(
    bus, sim_clock, settings_with_binance, orders_table
):
    """D-11: fetch_order returns an existing closed order; create_order is NOT called."""
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    mock_exchange = _make_mock_exchange(
        fetch_order_result={
            "id": "existing-1",
            "status": "closed",
            "filled": 0.001,
            "average": 50000.0,
            "symbol": "BTC/USDT",
        },
    )
    mock_exchange.create_order.side_effect = AssertionError("create_order MUST NOT be called")

    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        fill = await broker.fill(_make_signal(), mid_price=50000.0)

    assert fill is not None
    assert fill.fill_price == 50000.0
    assert fill.quantity == 0.001
    assert mock_exchange.create_order.call_count == 0


async def test_binance_other_ccxt_errors_propagate_from_fetch(
    bus, sim_clock, settings_with_binance, orders_table
):
    """Pitfall 4: ccxt.ExchangeError (auth/network/rate-limit) is NOT caught as 'not found'.

    The outer fill() catches everything generically and returns None; the test verifies
    that create_order is NOT called when fetch_order raises a non-OrderNotFound exception.
    """
    import ccxt.async_support as ccxt
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    mock_exchange = _make_mock_exchange(
        fetch_order_raises=ccxt.AuthenticationError("bad key"),
    )
    mock_exchange.create_order.side_effect = AssertionError("must not submit on auth error")

    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        fill = await broker.fill(_make_signal(), mid_price=50000.0)

    assert fill is None
    assert mock_exchange.create_order.call_count == 0


# ---------------------------------------------------------------------------
# HOLD short-circuit
# ---------------------------------------------------------------------------

async def test_binance_hold_returns_none_no_calls(
    bus, sim_clock, settings_with_binance, orders_table
):
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    mock_exchange = _make_mock_exchange()
    mock_exchange.fetch_order.side_effect = AssertionError("HOLD must not query exchange")
    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        fill = await broker.fill(_make_signal(direction="HOLD"), mid_price=50000.0)
    assert fill is None
    assert mock_exchange.fetch_order.call_count == 0


# ---------------------------------------------------------------------------
# Reconciliation (D-12, Pitfall 6)
# ---------------------------------------------------------------------------

async def test_binance_reconcile_adopts_balance_excludes_stablecoins(
    bus, sim_clock, settings_with_binance, orders_table
):
    """D-12 + Pitfall 6: non-zero base balances become Positions; quote/stable currencies skipped."""
    from trading_harness.core.events import SystemEvent, SystemEventKind
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    received_events = []
    @bus.subscribe(SystemEvent)
    async def _capture(event):
        received_events.append(event)

    balance_result = {
        # Base assets — should become positions
        "BTC": {"free": 0.5, "used": 0.0, "total": 0.5},
        "ETH": {"free": 2.0, "used": 0.0, "total": 2.0},
        # Stable / quote — should be excluded
        "USDT": {"free": 1000.0, "used": 0.0, "total": 1000.0},
        "BUSD": {"free": 0.0, "used": 0.0, "total": 0.0},
        # Reserved keys ccxt sometimes returns
        "free": {}, "used": {}, "total": {}, "info": {}, "timestamp": None, "datetime": None,
    }

    mock_exchange = _make_mock_exchange(balance_result=balance_result)
    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        await bus.start()
        try:
            await broker.reconcile()
            import asyncio
            for _ in range(20):
                await asyncio.sleep(0.01)
                if len(received_events) >= 2:
                    break
        finally:
            bus.halt()

    positions = broker.get_positions()
    assert "BTC/USDT" in positions
    assert "ETH/USDT" in positions
    assert "USDT/USDT" not in positions
    assert "BUSD/USDT" not in positions
    assert positions["BTC/USDT"].quantity == 0.5
    # Pitfall 6: avg_entry_price unknown
    assert positions["BTC/USDT"].avg_entry_price == 0.0
    # WR-01: latest_price populated from fetch_ticker (mock returns {"last": 50000.0})
    assert positions["BTC/USDT"].latest_price == 50000.0
    # Reconciliation events emitted
    rec_events = [e for e in received_events if e.kind == SystemEventKind.POSITION_RECONCILIATION]
    assert len(rec_events) >= 2  # one for BTC, one for ETH


async def test_binance_reconcile_latest_price_falls_back_on_ticker_error(
    bus, sim_clock, settings_with_binance, orders_table
):
    """WR-01: if fetch_ticker raises, latest_price stays 0.0 and reconcile still completes."""
    import ccxt.async_support as ccxt
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    balance_result = {
        "BTC": {"free": 0.5, "used": 0.0, "total": 0.5},
    }
    mock_exchange = _make_mock_exchange(balance_result=balance_result)
    mock_exchange.fetch_ticker.side_effect = ccxt.ExchangeError("rate limit hit")

    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        await bus.start()
        try:
            await broker.reconcile()  # MUST NOT raise
        finally:
            bus.halt()

    positions = broker.get_positions()
    assert "BTC/USDT" in positions
    # Falls back to 0.0 when fetch_ticker raises
    assert positions["BTC/USDT"].latest_price == 0.0


# ---------------------------------------------------------------------------
# Lifecycle — exchange.close on stop (T-5-11)
# ---------------------------------------------------------------------------

async def test_binance_stop_closes_exchange(
    bus, sim_clock, settings_with_binance, orders_table
):
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    mock_exchange = _make_mock_exchange()
    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        await broker.start()
        await broker.stop()

    assert mock_exchange.close.call_count == 1


# ---------------------------------------------------------------------------
# Credential redaction (T-5-01)
# ---------------------------------------------------------------------------

async def test_binance_api_key_not_in_logs(
    bus, sim_clock, settings_with_binance, orders_table, caplog
):
    """T-5-01: structlog must never log BINANCE_API_KEY/SECRET values."""
    import ccxt.async_support as ccxt
    from trading_harness.execution.binance_broker import BinanceLiveBroker

    mock_exchange = _make_mock_exchange(
        fetch_order_raises=ccxt.OrderNotFound("none"),
        create_order_result={"id": "x1", "status": "closed", "filled": 0.001, "average": 50000.0},
        balance_result={},
    )
    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        await broker.start()
        await broker.fill(_make_signal(), mid_price=50000.0)
        await broker.reconcile()
        await broker.stop()

    full_log_text = "\n".join(record.message for record in caplog.records)
    full_log_text += "\n" + "\n".join(str(record.args) for record in caplog.records if record.args)
    # mock_env sets BINANCE_API_KEY=test-api-key, BINANCE_API_SECRET=test-api-secret
    assert "test-api-key" not in full_log_text
    assert "test-api-secret" not in full_log_text


# ---------------------------------------------------------------------------
# Portfolio state update after fill (CR-02)
# ---------------------------------------------------------------------------

async def test_binance_buy_fill_updates_cash_and_position(
    bus, sim_clock, settings_with_binance, orders_table
):
    """CR-02: after a BUY fill, _cash decreases and _positions contains the symbol."""
    import ccxt.async_support as ccxt
    from trading_harness.execution.binance_broker import BinanceLiveBroker
    from trading_harness.execution.paper_broker import INITIAL_CAPITAL

    mock_exchange = _make_mock_exchange(
        fetch_order_raises=ccxt.OrderNotFound("nope"),
        create_order_result={
            "id": "binance-buy-1",
            "status": "closed",
            "filled": 0.001,
            "average": 50000.0,
            "symbol": "BTC/USDT",
        },
    )
    with patch("trading_harness.execution.binance_broker.ccxt.binance", return_value=mock_exchange):
        broker = BinanceLiveBroker(
            bus=bus, clock=sim_clock,
            settings=settings_with_binance, orders_table=orders_table,
        )
        fill = await broker.fill(_make_signal(direction="BUY"), mid_price=50000.0)

    assert fill is not None
    # Notional = 0.001 * 50000 = 50.0
    assert broker._cash < INITIAL_CAPITAL
    assert abs(broker._cash - (INITIAL_CAPITAL - 50.0)) < 0.01
    assert "BTC/USDT" in broker._positions
    assert abs(broker._positions["BTC/USDT"].quantity - 0.001) < 1e-9

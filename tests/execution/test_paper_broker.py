"""Tests for RISK-02: PaperBroker with 5 bps slippage and FillEvent publishing (D-12, D-13, D-14)."""
import asyncio
from datetime import datetime, timezone

import pytest


# ---------------------------------------------------------------------------
# Factory helpers
# ---------------------------------------------------------------------------

def _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT"):
    from trading_harness.core.events import TradeSignal
    return TradeSignal(
        symbol=symbol,
        direction=direction,
        size=size,
        rationale="test signal",
        agent_id="test-agent",
    )


def _make_bar(symbol="BTC/USDT", close=100.0):
    from trading_harness.core.events import BarEvent
    return BarEvent(
        symbol=symbol,
        open=close,
        high=close + 1,
        low=close - 1,
        close=close,
        volume=1000.0,
        interval="1m",
        bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source="test",
    )


def _make_broker(bus, sim_clock):
    from trading_harness.execution.paper_broker import PaperBroker
    return PaperBroker(bus=bus, clock=sim_clock)


# ---------------------------------------------------------------------------
# RISK-02 tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_slippage_bps_constant_equals_5():
    """D-12: SLIPPAGE_BPS module constant must equal 5."""
    from trading_harness.execution.paper_broker import SLIPPAGE_BPS
    assert SLIPPAGE_BPS == 5


@pytest.mark.asyncio
async def test_buy_applies_5bps_slippage_upward(bus, sim_clock):
    """D-12: BUY fill price = mid * 1.0005 (5 bps upward slippage)."""
    broker = _make_broker(bus, sim_clock)
    signal = _make_signal(direction="BUY", size=0.10)
    fill = await broker.fill(signal, mid_price=100.0)
    assert fill is not None
    assert abs(fill.fill_price - 100.05) < 1e-9


@pytest.mark.asyncio
async def test_sell_applies_5bps_slippage_downward(bus, sim_clock):
    """D-12: SELL fill price = mid * 0.9995 (5 bps downward slippage).

    WR-02: Must BUY first — SELL without an open position is now rejected.
    """
    broker = _make_broker(bus, sim_clock)
    # Establish a position before selling
    await broker.fill(_make_signal(direction="BUY", size=0.10), mid_price=100.0)
    signal = _make_signal(direction="SELL", size=0.10)
    fill = await broker.fill(signal, mid_price=100.0)
    assert fill is not None
    assert abs(fill.fill_price - 99.95) < 1e-9


@pytest.mark.asyncio
async def test_hold_returns_none_no_publish(bus, sim_clock):
    """HOLD signal returns None and publishes no FillEvent."""
    from trading_harness.core.events import FillEvent
    broker = _make_broker(bus, sim_clock)
    fills = []

    @bus.subscribe(FillEvent)
    async def on_fill(event: FillEvent):
        fills.append(event)

    await bus.start()
    signal = _make_signal(direction="HOLD", size=0.0)
    result = await broker.fill(signal, mid_price=100.0)

    assert result is None
    await asyncio.sleep(0.05)
    assert len(fills) == 0


@pytest.mark.asyncio
async def test_first_buy_creates_position(bus, sim_clock):
    """D-13: First BUY creates a Position with qty > 0 and avg_entry_price = fill_price."""
    broker = _make_broker(bus, sim_clock)
    signal = _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT")
    fill = await broker.fill(signal, mid_price=100.0)
    assert fill is not None

    positions = broker._positions
    assert "BTC/USDT" in positions
    pos = positions["BTC/USDT"]
    assert pos.quantity > 0
    assert abs(pos.avg_entry_price - fill.fill_price) < 1e-9


@pytest.mark.asyncio
async def test_second_buy_updates_avg_entry(bus, sim_clock):
    """D-13: Second BUY for same symbol updates avg_entry_price as weighted average."""
    broker = _make_broker(bus, sim_clock)
    signal1 = _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT")
    fill1 = await broker.fill(signal1, mid_price=100.0)
    qty1 = broker._positions["BTC/USDT"].quantity
    price1 = fill1.fill_price  # 100.05

    signal2 = _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT")
    fill2 = await broker.fill(signal2, mid_price=110.0)
    qty2 = broker._positions["BTC/USDT"].quantity - qty1
    price2 = fill2.fill_price  # 110.055

    pos = broker._positions["BTC/USDT"]
    expected_avg = (qty1 * price1 + qty2 * price2) / (qty1 + qty2)
    assert abs(pos.avg_entry_price - expected_avg) < 1e-6


@pytest.mark.asyncio
async def test_fill_event_published_to_bus(bus, sim_clock):
    """D-14: FillEvent is published to bus after each fill."""
    from trading_harness.core.events import FillEvent
    broker = _make_broker(bus, sim_clock)
    fills = []

    @bus.subscribe(FillEvent)
    async def on_fill(event: FillEvent):
        fills.append(event)

    await bus.start()
    signal = _make_signal(direction="BUY", size=0.10)
    await broker.fill(signal, mid_price=100.0)
    await asyncio.sleep(0.05)

    assert len(fills) == 1
    assert fills[0].direction == "BUY"
    assert fills[0].symbol == "BTC/USDT"


@pytest.mark.asyncio
async def test_fill_event_uses_clock_not_datetime_now(bus, sim_clock):
    """D-13/INFRA-02: FillEvent.timestamp must come from injected clock, not datetime.now()."""
    broker = _make_broker(bus, sim_clock)
    expected_ts = sim_clock.now()
    signal = _make_signal(direction="BUY", size=0.10)
    fill = await broker.fill(signal, mid_price=100.0)
    assert fill is not None
    assert fill.timestamp == expected_ts


@pytest.mark.asyncio
async def test_paper_broker_subscribes_to_bar_event(bus, sim_clock):
    """D-13, Pitfall 5: PaperBroker subscribes to BarEvent; position.latest_price updated."""
    broker = _make_broker(bus, sim_clock)

    # Create a position first
    signal = _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT")
    await broker.fill(signal, mid_price=100.0)

    await bus.start()

    # Publish a BarEvent with updated close price
    bar = _make_bar(symbol="BTC/USDT", close=150.0)
    await bus.publish(bar)
    await asyncio.sleep(0.05)

    assert abs(broker._positions["BTC/USDT"].latest_price - 150.0) < 1e-9


@pytest.mark.asyncio
async def test_get_portfolio_state_satisfies_protocol(bus, sim_clock):
    """get_portfolio_state() returns object with daily_loss_pct and position_pct(symbol)."""
    broker = _make_broker(bus, sim_clock)
    signal = _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT")
    await broker.fill(signal, mid_price=100.0)

    state = broker.get_portfolio_state()
    # daily_loss_pct should be a float
    assert isinstance(state.daily_loss_pct, float)
    # position_pct returns a float for a known symbol
    pct = state.position_pct("BTC/USDT")
    assert isinstance(pct, float)
    assert pct >= 0.0
    # Unknown symbol returns 0.0
    assert state.position_pct("UNKNOWN") == 0.0

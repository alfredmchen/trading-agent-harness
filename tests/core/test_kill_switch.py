"""Tests for KillSwitch and CircuitBreakerMiddleware.

Covers INFRA-03: manual kill, max drawdown halt, daily loss limit.
All tests are async — kill switch must be tested inside a running event loop (Pitfall 3).
"""
import asyncio
import pytest
from datetime import date, datetime, timezone

from trading_harness.core.bus import EventBus
from trading_harness.core.events import BarEvent, EventType
from trading_harness.core.kill_switch import CircuitBreakerMiddleware, KillSwitch
from trading_harness.core.risk_state import RiskState


def _make_bar() -> BarEvent:
    return BarEvent(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol="BTC/USDT",
        open=50000.0,
        high=51000.0,
        low=49000.0,
        close=50500.0,
        volume=100.0,
        interval="1m",
        bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source="test",
    )


# ---------------------------------------------------------------------------
# RiskState
# ---------------------------------------------------------------------------

class TestRiskState:
    def test_initial_state_is_zero(self):
        rs = RiskState()
        assert rs.current_drawdown_pct == 0.0
        assert rs.daily_loss_usd == 0.0

    def test_reset_daily_does_not_reset_on_same_day(self):
        rs = RiskState()
        rs.daily_loss_usd = 500.0
        rs.reset_daily_if_new_day()  # same day
        assert rs.daily_loss_usd == 500.0

    def test_reset_daily_resets_on_new_day(self, monkeypatch):
        """Simulate a day change by patching the date."""
        from trading_harness.core import risk_state as rs_module
        rs = RiskState()
        rs.daily_loss_usd = 800.0
        # Force a "new day" by patching date.today
        future_date = date(2030, 1, 1)
        monkeypatch.setattr(rs_module, "_today", lambda: future_date)
        rs.reset_daily_if_new_day()
        assert rs.daily_loss_usd == 0.0

    def test_drawdown_can_be_updated(self):
        rs = RiskState()
        rs.current_drawdown_pct = 0.03
        assert rs.current_drawdown_pct == 0.03


# ---------------------------------------------------------------------------
# KillSwitch
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_manual_trigger_halts_bus():
    """INFRA-03: manual kill switch trigger halts the bus."""
    bus = EventBus()
    ks = KillSwitch(bus)
    await bus.start()

    assert not bus.is_halted
    ks.trigger("manual test trigger")
    assert bus.is_halted
    assert ks.is_triggered


@pytest.mark.asyncio
async def test_kill_switch_trigger_is_idempotent():
    """INFRA-03: calling trigger() multiple times must not raise."""
    bus = EventBus()
    ks = KillSwitch(bus)
    await bus.start()

    ks.trigger("first trigger")
    ks.trigger("second trigger — must not raise")
    assert ks.is_triggered


@pytest.mark.asyncio
async def test_kill_switch_halts_event_delivery():
    """INFRA-03: after trigger(), published events do not reach subscribers."""
    bus = EventBus()
    ks = KillSwitch(bus)
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    ks.trigger("halt before publish")
    await bus.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(received) == 0


@pytest.mark.asyncio
async def test_is_triggered_false_before_trigger():
    bus = EventBus()
    ks = KillSwitch(bus)
    assert not ks.is_triggered


# ---------------------------------------------------------------------------
# CircuitBreakerMiddleware
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_circuit_breaker_forwards_event_within_thresholds():
    """Normal operation: event reaches subscriber when no threshold is breached."""
    bus = EventBus()
    rs = RiskState()
    ks = KillSwitch(bus)
    cbm = CircuitBreakerMiddleware(
        bus=bus,
        risk_state=rs,
        kill_switch=ks,
        max_drawdown_pct=0.05,
        daily_loss_limit_usd=1000.0,
    )
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    rs.current_drawdown_pct = 0.01  # below threshold
    await cbm.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(received) == 1


@pytest.mark.asyncio
async def test_circuit_breaker_triggers_on_max_drawdown():
    """INFRA-03: drawdown >= max_drawdown_pct triggers kill switch."""
    bus = EventBus()
    rs = RiskState()
    ks = KillSwitch(bus)
    cbm = CircuitBreakerMiddleware(
        bus=bus,
        risk_state=rs,
        kill_switch=ks,
        max_drawdown_pct=0.05,
        daily_loss_limit_usd=1000.0,
    )
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    rs.current_drawdown_pct = 0.05  # at threshold (>= triggers)
    await cbm.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert ks.is_triggered
    assert len(received) == 0  # event was blocked


@pytest.mark.asyncio
async def test_circuit_breaker_triggers_on_daily_loss_limit():
    """INFRA-03: daily_loss >= daily_loss_limit triggers kill switch."""
    bus = EventBus()
    rs = RiskState()
    ks = KillSwitch(bus)
    cbm = CircuitBreakerMiddleware(
        bus=bus,
        risk_state=rs,
        kill_switch=ks,
        max_drawdown_pct=0.05,
        daily_loss_limit_usd=1000.0,
    )
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    rs.daily_loss_usd = 1000.0  # at threshold (>= triggers)
    await cbm.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert ks.is_triggered
    assert len(received) == 0


@pytest.mark.asyncio
async def test_circuit_breaker_subsequent_publishes_also_dropped_after_trigger():
    """After kill switch triggers, subsequent cbm.publish() calls also drop events."""
    bus = EventBus()
    rs = RiskState()
    ks = KillSwitch(bus)
    cbm = CircuitBreakerMiddleware(
        bus=bus,
        risk_state=rs,
        kill_switch=ks,
        max_drawdown_pct=0.05,
        daily_loss_limit_usd=1000.0,
    )
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    rs.current_drawdown_pct = 0.10  # breach
    await cbm.publish(_make_bar())
    rs.current_drawdown_pct = 0.01  # back to normal
    await cbm.publish(_make_bar())  # bus is halted — still dropped
    await asyncio.sleep(0.05)
    assert len(received) == 0

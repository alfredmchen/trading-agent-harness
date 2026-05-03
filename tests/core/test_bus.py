"""Tests for trading_harness.core.bus.EventBus.

Covers INFRA-01: typed event bus with fan-out, type routing, exception isolation, halt.
"""
import asyncio
import pytest
from datetime import datetime, timezone

from trading_harness.core.bus import EventBus
from trading_harness.core.events import BarEvent, EventType, SignalEvent, SignalDirection


def _make_bar(symbol: str = "BTC/USDT") -> BarEvent:
    return BarEvent(
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol=symbol,
        open=50000.0,
        high=51000.0,
        low=49000.0,
        close=50500.0,
        volume=100.0,
        interval="1m",
        bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source="test",
    )


def _make_signal() -> SignalEvent:
    return SignalEvent(
        symbol="BTC/USDT",
        direction=SignalDirection.LONG,
        size=0.1,
        rationale="RSI oversold",
        agent_id="agent-001",
    )


# ---------------------------------------------------------------------------
# Basic pub/sub
# ---------------------------------------------------------------------------

async def test_subscriber_receives_published_event():
    """INFRA-01: event published to bus is received by matching subscriber."""
    bus = EventBus()
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    await bus.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(received) == 1
    assert received[0].symbol == "BTC/USDT"


async def test_fanout_two_subscribers_same_type():
    """INFRA-01: two subscribers both receive the same event."""
    bus = EventBus()
    received_a, received_b = [], []

    @bus.subscribe(BarEvent)
    async def handler_a(event: BarEvent):
        received_a.append(event)

    @bus.subscribe(BarEvent)
    async def handler_b(event: BarEvent):
        received_b.append(event)

    await bus.start()
    await bus.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(received_a) == 1
    assert len(received_b) == 1


# ---------------------------------------------------------------------------
# Type routing
# ---------------------------------------------------------------------------

async def test_type_routing_bar_subscriber_does_not_receive_signal():
    """INFRA-01: BarEvent subscriber must NOT receive a SignalEvent."""
    bus = EventBus()
    bar_received = []

    @bus.subscribe(BarEvent)
    async def bar_handler(event: BarEvent):
        bar_received.append(event)

    await bus.start()
    await bus.publish(_make_signal())
    await asyncio.sleep(0.05)
    assert len(bar_received) == 0


async def test_type_routing_correct_handler_receives_event():
    """INFRA-01: each subscriber receives only events of its registered type."""
    bus = EventBus()
    bar_received, signal_received = [], []

    @bus.subscribe(BarEvent)
    async def bar_handler(event: BarEvent):
        bar_received.append(event)

    @bus.subscribe(SignalEvent)
    async def signal_handler(event: SignalEvent):
        signal_received.append(event)

    await bus.start()
    await bus.publish(_make_bar())
    await bus.publish(_make_signal())
    await asyncio.sleep(0.05)
    assert len(bar_received) == 1
    assert len(signal_received) == 1


# ---------------------------------------------------------------------------
# Exception isolation (D-07)
# ---------------------------------------------------------------------------

async def test_exception_in_one_handler_does_not_halt_other_handler():
    """D-07: bad handler must not stop good handler from receiving event."""
    bus = EventBus()
    good_received = []

    @bus.subscribe(BarEvent)
    async def bad_handler(event: BarEvent):
        raise RuntimeError("intentional failure — must not propagate")

    @bus.subscribe(BarEvent)
    async def good_handler(event: BarEvent):
        good_received.append(event)

    await bus.start()
    await bus.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(good_received) == 1


async def test_exception_does_not_crash_bus_on_subsequent_events():
    """D-07: bus continues delivering subsequent events after a handler exception."""
    bus = EventBus()
    call_count = [0]

    @bus.subscribe(BarEvent)
    async def flaky_handler(event: BarEvent):
        call_count[0] += 1
        if call_count[0] == 1:
            raise RuntimeError("first call fails")
        # second call succeeds — if bus is still alive

    await bus.start()
    await bus.publish(_make_bar("BTC/USDT"))
    await bus.publish(_make_bar("ETH/USDT"))
    await asyncio.sleep(0.1)
    assert call_count[0] == 2  # Both events were delivered despite first failure


# ---------------------------------------------------------------------------
# Kill switch halt (D-11)
# ---------------------------------------------------------------------------

async def test_halt_drops_new_events():
    """D-11: publish() after halt() drops event — handler is never called."""
    bus = EventBus()
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    bus.halt()
    await bus.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(received) == 0


async def test_is_halted_property():
    bus = EventBus()
    assert not bus.is_halted
    bus.halt()
    assert bus.is_halted


async def test_halt_is_idempotent():
    """Calling halt() twice must not raise."""
    bus = EventBus()
    bus.halt()
    bus.halt()  # must not raise
    assert bus.is_halted


async def test_resume_clears_halt_for_testing():
    """resume() is test-only; verifies halt can be cleared."""
    bus = EventBus()
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    bus.halt()
    bus.resume()
    await bus.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(received) == 1


# ---------------------------------------------------------------------------
# Start lifecycle
# ---------------------------------------------------------------------------

async def test_start_is_idempotent():
    """Calling start() twice must not spawn duplicate consumer tasks."""
    bus = EventBus()
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    await bus.start()  # second call must be a no-op
    await bus.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(received) == 1  # not 2

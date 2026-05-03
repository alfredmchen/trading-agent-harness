"""Tests for DataQualityMonitor — DATA-04 / D-13 / D-14.

Covers:
- Anomalous tick detection (high < low, high < open, low > close)
- Bar gap detection (strict equality on expected bar_start_time)
- Stale feed detection (asyncio.timeout — real asyncio, fast deadlines)
- Per-symbol halt isolation — global kill switch must NOT be triggered (D-13)
"""
import asyncio
import pytest
from datetime import datetime, timedelta, timezone

from trading_harness.core.bus import EventBus
from trading_harness.core.events import BarEvent, SystemEvent, SystemEventKind
from trading_harness.core.clock import SimulatedClock


def _make_bar(
    symbol="BTC/USDT",
    open=100.0,
    high=101.0,
    low=99.0,
    close=100.5,
    volume=10.0,
    interval="1m",
    source="binance",
    bar_start_time=None,
):
    return BarEvent(
        symbol=symbol,
        open=open,
        high=high,
        low=low,
        close=close,
        volume=volume,
        interval=interval,
        bar_start_time=bar_start_time or datetime(2024, 1, 1, tzinfo=timezone.utc),
        source=source,
    )


# ---------------------------------------------------------------------------
# Anomalous tick tests (D-14c: cross-field OHLCV validation)
# ---------------------------------------------------------------------------

async def test_anomalous_tick_high_below_low_emits_violation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()

    # high < low — anomalous (D-14c)
    await bus.publish(_make_bar(open=100.0, high=99.0, low=101.0, close=100.0))
    await asyncio.sleep(0.05)

    assert len(violations) == 1
    assert violations[0].kind == SystemEventKind.DATA_QUALITY_VIOLATION
    assert "anomalous_tick" in violations[0].message
    assert "BTC/USDT" in monitor.halted_symbols


async def test_anomalous_tick_high_below_open_emits_violation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()

    # high < open — anomalous
    await bus.publish(_make_bar(open=100.0, high=99.0, low=98.0, close=98.0))
    await asyncio.sleep(0.05)

    assert len(violations) == 1
    assert violations[0].kind == SystemEventKind.DATA_QUALITY_VIOLATION
    assert "anomalous_tick" in violations[0].message
    assert "BTC/USDT" in monitor.halted_symbols


async def test_anomalous_tick_low_above_close_emits_violation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()

    # low > close — anomalous (low=103 > close=102, high=105 >= everything else)
    await bus.publish(_make_bar(open=100.0, high=105.0, low=103.0, close=102.0))
    await asyncio.sleep(0.05)

    assert len(violations) == 1
    assert violations[0].kind == SystemEventKind.DATA_QUALITY_VIOLATION
    assert "anomalous_tick" in violations[0].message
    assert "BTC/USDT" in monitor.halted_symbols


async def test_valid_bar_emits_no_violation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()

    # Well-formed bar: high >= low, high >= open, high >= close, low <= open, low <= close, volume >= 0
    await bus.publish(_make_bar(open=100.0, high=101.0, low=99.0, close=100.5, volume=10.0))
    await asyncio.sleep(0.05)

    assert len(violations) == 0
    assert "BTC/USDT" not in monitor.halted_symbols


# ---------------------------------------------------------------------------
# Bar gap tests (D-14b)
# ---------------------------------------------------------------------------

async def test_bar_gap_emits_violation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)

    await bus.publish(_make_bar(bar_start_time=base, interval="1m"))
    await asyncio.sleep(0.02)
    # Skip the 00:01 bar — go straight to 00:02 (gap of 1 missing bar)
    await bus.publish(_make_bar(bar_start_time=base + timedelta(minutes=2), interval="1m"))
    await asyncio.sleep(0.05)

    assert len(violations) == 1
    assert "bar_gap" in violations[0].message


async def test_consecutive_bars_no_gap_no_violation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)

    # Consecutive bars at 00:00 and 00:01 (no gap)
    await bus.publish(_make_bar(bar_start_time=base, interval="1m"))
    await asyncio.sleep(0.02)
    await bus.publish(_make_bar(bar_start_time=base + timedelta(minutes=1), interval="1m"))
    await asyncio.sleep(0.05)

    assert len(violations) == 0


# ---------------------------------------------------------------------------
# Per-symbol halt isolation (D-13)
# ---------------------------------------------------------------------------

async def test_per_symbol_halt_isolation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()
    # BTC/USDT has anomalous bar
    await bus.publish(_make_bar(symbol="BTC/USDT", high=99.0, low=101.0, open=100.0, close=100.0))
    # ETH/USDT has valid bar
    await bus.publish(_make_bar(symbol="ETH/USDT"))
    await asyncio.sleep(0.05)

    assert "BTC/USDT" in monitor.halted_symbols
    assert "ETH/USDT" not in monitor.halted_symbols
    assert len(violations) == 1  # Only BTC/USDT violation
    assert not bus.is_halted  # D-13: global kill switch NOT triggered


# ---------------------------------------------------------------------------
# Stale feed tests (D-14a: asyncio.timeout at 2x interval_seconds)
# ---------------------------------------------------------------------------

async def test_stale_feed_emits_violation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()

    # Run stale monitor with 0.05s interval -> 0.1s deadline (2x interval)
    # Publish nothing — wait for stale violation
    task = asyncio.create_task(monitor._stale_monitor("BTC/USDT", interval_seconds=0.05))
    await asyncio.sleep(0.2)  # > 2x interval = 0.1s, allow time for violation
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    # Filter to stale_feed violations only
    stale_violations = [v for v in violations if "stale_feed" in v.message]
    assert len(stale_violations) >= 1


async def test_stale_feed_no_violation_when_bars_arrive(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()

    # Start stale monitor with 0.5s interval -> 1.0s deadline
    task = asyncio.create_task(monitor._stale_monitor("BTC/USDT", interval_seconds=0.5))
    # Publish a bar well within the deadline (0.05s << 1.0s)
    await asyncio.sleep(0.05)
    await bus.publish(_make_bar(symbol="BTC/USDT"))
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    # Filter to stale_feed violations only (no stale violations should exist)
    stale_violations = [v for v in violations if "stale_feed" in v.message]
    assert len(stale_violations) == 0

"""Tests for trading_harness.data.indicators.IndicatorEngine.

Covers DATA-03: technical indicators delivered via IndicatorEvent after each BarEvent.
Tests verify warmup suppression, post-warmup emission, VWAP daily reset, per-symbol
isolation, and the Pitfall 5 ordering constraint.
"""
import asyncio
import pytest
from datetime import datetime, timedelta, timezone

from trading_harness.core.bus import EventBus
from trading_harness.core.events import BarEvent, IndicatorEvent
from trading_harness.config.settings import IndicatorSettings


def _make_bar(symbol="BTC/USDT", close=100.0, bar_start_time=None,
              interval="1m", source="binance",
              open=None, high=None, low=None, volume=10.0):
    bst = bar_start_time or datetime(2024, 1, 1, tzinfo=timezone.utc)
    return BarEvent(
        symbol=symbol,
        open=open if open is not None else close,
        high=high if high is not None else close + 0.5,
        low=low if low is not None else close - 0.5,
        close=close,
        volume=volume,
        interval=interval,
        bar_start_time=bst,
        source=source,
    )


# ---------------------------------------------------------------------------
# Warmup suppression
# ---------------------------------------------------------------------------

async def test_no_emit_during_warmup(bus):
    """During warmup (bars < max(sma_period, rsi_period+1)), no IndicatorEvent emitted."""
    from trading_harness.data.indicators import IndicatorEngine
    settings = IndicatorSettings(sma_period=3, rsi_period=3)
    engine = IndicatorEngine(bus=bus, settings=settings)
    received: list[IndicatorEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def handler(event: IndicatorEvent):
        received.append(event)

    await bus.start()

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    # Publish 2 bars — fewer than sma_period=3 AND fewer than rsi_period+1=4
    for i in range(2):
        await bus.publish(_make_bar(close=100.0 + i, bar_start_time=base + timedelta(minutes=i)))
    await asyncio.sleep(0.1)

    assert len(received) == 0, f"Expected 0 IndicatorEvents during warmup, got {len(received)}"


# ---------------------------------------------------------------------------
# Post-warmup emission with correct values
# ---------------------------------------------------------------------------

async def test_indicator_values_after_warmup(bus):
    """After warmup completes, IndicatorEvent is emitted with sma_N, rsi_N, vwap keys."""
    from trading_harness.data.indicators import IndicatorEngine
    settings = IndicatorSettings(sma_period=3, rsi_period=3)
    engine = IndicatorEngine(bus=bus, settings=settings)  # MUST instantiate BEFORE bus.start
    received: list[IndicatorEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def handler(event: IndicatorEvent):
        received.append(event)

    await bus.start()  # Pitfall 5: only AFTER all subscribers exist

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    for i, close in enumerate([100.0, 101.0, 102.0, 103.0, 104.0]):
        await bus.publish(_make_bar(close=close, bar_start_time=base + timedelta(minutes=i)))
    await asyncio.sleep(0.1)

    assert len(received) > 0, "Expected at least 1 IndicatorEvent after warmup"
    last = received[-1]
    assert "sma_3" in last.values
    assert "rsi_3" in last.values
    assert "vwap" in last.values
    # SMA(3) of closes [102, 103, 104] = 103
    assert abs(last.values["sma_3"] - 103.0) < 1e-9, (
        f"Expected sma_3=103.0, got {last.values['sma_3']}"
    )


# ---------------------------------------------------------------------------
# Metadata propagation
# ---------------------------------------------------------------------------

async def test_indicator_event_metadata_matches_bar(bus):
    """IndicatorEvent fields match the originating BarEvent (symbol, interval, source, bar_start_time)."""
    from trading_harness.data.indicators import IndicatorEngine
    settings = IndicatorSettings(sma_period=3, rsi_period=3)
    engine = IndicatorEngine(bus=bus, settings=settings)
    received: list[IndicatorEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def handler(event: IndicatorEvent):
        received.append(event)

    await bus.start()

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    bar = _make_bar(
        symbol="ETH/USDT",
        close=104.0,
        bar_start_time=base + timedelta(minutes=4),
        interval="5m",
        source="alpaca",
    )
    # Publish 4 prior bars then 1 trigger bar (rsi_period=3 needs 4 bars total)
    for i in range(4):
        await bus.publish(_make_bar(
            symbol="ETH/USDT",
            close=100.0 + i,
            bar_start_time=base + timedelta(minutes=i),
            interval="5m",
            source="alpaca",
        ))
    await bus.publish(bar)
    await asyncio.sleep(0.1)

    assert len(received) > 0, "Expected at least 1 IndicatorEvent"
    # Get the last event which corresponds to the trigger bar
    last = received[-1]
    assert last.symbol == bar.symbol
    assert last.interval == bar.interval
    assert last.source == bar.source
    assert last.bar_start_time == bar.bar_start_time


# ---------------------------------------------------------------------------
# Per-symbol state isolation
# ---------------------------------------------------------------------------

async def test_per_symbol_state_isolation(bus):
    """Each symbol has independent SMA state — no cross-symbol contamination."""
    from trading_harness.data.indicators import IndicatorEngine
    settings = IndicatorSettings(sma_period=3, rsi_period=3)
    engine = IndicatorEngine(bus=bus, settings=settings)
    btc_received: list[IndicatorEvent] = []
    eth_received: list[IndicatorEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def handler(event: IndicatorEvent):
        if event.symbol == "BTC/USDT":
            btc_received.append(event)
        else:
            eth_received.append(event)

    await bus.start()

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    # Publish 5 bars for BTC (closes 100..104) and 5 bars for ETH (closes 200..204)
    for i in range(5):
        await bus.publish(_make_bar(
            symbol="BTC/USDT", close=100.0 + i,
            bar_start_time=base + timedelta(minutes=i),
        ))
        await bus.publish(_make_bar(
            symbol="ETH/USDT", close=200.0 + i,
            bar_start_time=base + timedelta(minutes=i),
        ))
    await asyncio.sleep(0.1)

    assert len(btc_received) > 0, "Expected BTC IndicatorEvents"
    assert len(eth_received) > 0, "Expected ETH IndicatorEvents"

    # SMA(3) of BTC closes [102, 103, 104] = 103.0
    assert abs(btc_received[-1].values["sma_3"] - 103.0) < 1e-9, (
        f"Expected BTC sma_3=103.0, got {btc_received[-1].values['sma_3']}"
    )
    # SMA(3) of ETH closes [202, 203, 204] = 203.0
    assert abs(eth_received[-1].values["sma_3"] - 203.0) < 1e-9, (
        f"Expected ETH sma_3=203.0, got {eth_received[-1].values['sma_3']}"
    )


# ---------------------------------------------------------------------------
# VWAP daily reset (Pitfall 4)
# ---------------------------------------------------------------------------

async def test_vwap_resets_at_utc_date_boundary(bus):
    """VWAP is reset to a fresh instance at UTC-date boundary; post-reset value = single bar's typical price."""
    from trading_harness.data.indicators import IndicatorEngine
    settings = IndicatorSettings(sma_period=3, rsi_period=3)
    engine = IndicatorEngine(bus=bus, settings=settings)
    received: list[IndicatorEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def handler(event: IndicatorEvent):
        received.append(event)

    await bus.start()

    jan1 = datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    jan2 = datetime(2024, 1, 2, 0, 0, 0, tzinfo=timezone.utc)

    # 3 bars on 2024-01-01 with closes 100, 200, 300 — cumulative VWAP will be ~200
    for i, close in enumerate([100.0, 200.0, 300.0]):
        await bus.publish(_make_bar(
            close=close,
            bar_start_time=jan1 + timedelta(minutes=i),
        ))

    # 2 more bars to get past RSI warmup on jan1 (rsi needs 4 bars total, +1 for safe margin)
    await bus.publish(_make_bar(close=300.0, bar_start_time=jan1 + timedelta(minutes=3)))

    # 1 bar on 2024-01-02 with close=500; high=500.5, low=499.5
    # After VWAP reset, the 2024-01-02 VWAP = typical price of this single bar
    # typical price = (500.5 + 499.5 + 500.0) / 3 = 500.0
    jan2_bar = _make_bar(
        close=500.0,
        high=500.5,
        low=499.5,
        bar_start_time=jan2,
    )
    await bus.publish(jan2_bar)
    await asyncio.sleep(0.1)

    # Find IndicatorEvents for the jan2 bar
    jan2_events = [e for e in received if e.bar_start_time == jan2]
    assert len(jan2_events) > 0, "Expected IndicatorEvent for 2024-01-02 bar"

    jan2_vwap = jan2_events[0].values["vwap"]
    # Expected VWAP = typical price of single 2024-01-02 bar = 500.0
    # NOT the 4-bar cumulative average (~275)
    assert abs(jan2_vwap - 500.0) < 1e-6, (
        f"Expected VWAP=500.0 after daily reset, got {jan2_vwap}. "
        f"VWAP was not reset at UTC date boundary (Pitfall 4 violation)."
    )


# ---------------------------------------------------------------------------
# Pitfall 5: subscribe-before-start ordering constraint (documentation test)
# ---------------------------------------------------------------------------

async def test_engine_must_be_instantiated_before_bus_start(bus):
    """Documents Pitfall 5: IndicatorEngine instantiated AFTER bus.start() receives no events.

    bus.start() spawns consumer tasks for queues that exist at that moment.
    Subscribing after start() registers a queue but no consumer task is spawned.
    """
    from trading_harness.data.indicators import IndicatorEngine
    await bus.start()  # WRONG ORDER — start before subscribe
    engine = IndicatorEngine(bus=bus, settings=IndicatorSettings(sma_period=3, rsi_period=3))
    received = []

    @bus.subscribe(IndicatorEvent)
    async def handler(event: IndicatorEvent):
        received.append(event)

    # No re-start; consumer task for IndicatorEvent never spawned
    for i in range(5):
        await bus.publish(_make_bar(close=100.0 + i))
    await asyncio.sleep(0.1)
    # Indicator subscriber queue exists but has no consumer — assert nothing received
    assert len(received) == 0, (
        f"Expected 0 IndicatorEvents when engine subscribed after bus.start(), got {len(received)}"
    )

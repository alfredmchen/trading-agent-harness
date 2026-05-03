"""Tests for BinanceAdapter — mocked ccxt.pro, no real network calls.

Covers:
- bar emission (correct BarEvent fields)
- clock injection (BarEvent.timestamp == SimulatedClock.now())
- closed-bar deduplication via _last_bar_ts (Pitfall 1)
- exception recovery (loop continues after watch_ohlcv raises)
- shutdown (exchange.close() called in finally block)
"""
import asyncio
import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import SimulatedClock
from trading_harness.core.events import BarEvent


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _make_mock_exchange(side_effect_list):
    """Returns AsyncMock-like ccxt.pro.binance instance.
    side_effect_list: list of values/exceptions watch_ohlcv yields per call.
    """
    mock_exchange = AsyncMock()
    mock_exchange.watch_ohlcv.side_effect = side_effect_list
    mock_exchange.close = AsyncMock()
    return mock_exchange


def _fake_settings():
    return SimpleNamespace(binance_api_key="test", binance_api_secret="test")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

async def test_binance_adapter_emits_bar_event_with_correct_fields(bus, sim_clock):
    """BinanceAdapter emits a BarEvent with all OHLCV fields correctly populated."""
    from trading_harness.data.adapters.binance import BinanceAdapter

    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    # ccxt bar tuple: [ts_ms, open, high, low, close, volume]
    # 1704067200000 ms == 2024-01-01T00:00:00Z
    mock_exchange = _make_mock_exchange([
        [[1704067200000, 42000.0, 42100.0, 41900.0, 42050.0, 10.5]],
        asyncio.CancelledError(),  # stop the persistent loop on second call
    ])

    with patch("trading_harness.data.adapters.binance.ccxtpro.binance", return_value=mock_exchange):
        adapter = BinanceAdapter(bus=bus, clock=sim_clock, settings=_fake_settings())
        with pytest.raises(asyncio.CancelledError):
            await adapter.stream_symbol("BTC/USDT", "1m")

    await asyncio.sleep(0.05)
    assert len(received) == 1
    evt = received[0]
    assert evt.symbol == "BTC/USDT"
    assert evt.open == 42000.0 and evt.high == 42100.0
    assert evt.low == 41900.0 and evt.close == 42050.0
    assert evt.volume == 10.5
    assert evt.interval == "1m"
    assert evt.source == "binance"
    assert evt.bar_start_time == datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert evt.timestamp == sim_clock.now()  # clock injection (D-12)


async def test_binance_adapter_uses_clock_for_event_timestamp(bus, sim_clock):
    """BarEvent.timestamp must equal sim_clock.now(), not real wall time."""
    from trading_harness.data.adapters.binance import BinanceAdapter

    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    mock_exchange = _make_mock_exchange([
        [[1704067200000, 42000.0, 42100.0, 41900.0, 42050.0, 10.5]],
        asyncio.CancelledError(),
    ])

    expected_time = sim_clock.now()  # capture before running adapter

    with patch("trading_harness.data.adapters.binance.ccxtpro.binance", return_value=mock_exchange):
        adapter = BinanceAdapter(bus=bus, clock=sim_clock, settings=_fake_settings())
        with pytest.raises(asyncio.CancelledError):
            await adapter.stream_symbol("BTC/USDT", "1m")

    await asyncio.sleep(0.05)
    assert len(received) == 1
    # BarEvent.timestamp must come from the injected SimulatedClock, not datetime.now()
    assert received[0].timestamp == expected_time


async def test_binance_adapter_dedup_same_ts_ms_only_emits_once(bus, sim_clock):
    """Same ts_ms returned twice (in-progress bar update) must only emit once."""
    from trading_harness.data.adapters.binance import BinanceAdapter

    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    # Same timestamp (1704067200000) with a different close on second call
    mock_exchange = _make_mock_exchange([
        [[1704067200000, 42000.0, 42100.0, 41900.0, 42050.0, 10.5]],  # first call
        [[1704067200000, 42000.0, 42100.0, 41900.0, 42080.0, 10.8]],  # same ts, updated close
        asyncio.CancelledError(),
    ])

    with patch("trading_harness.data.adapters.binance.ccxtpro.binance", return_value=mock_exchange):
        adapter = BinanceAdapter(bus=bus, clock=sim_clock, settings=_fake_settings())
        with pytest.raises(asyncio.CancelledError):
            await adapter.stream_symbol("BTC/USDT", "1m")

    await asyncio.sleep(0.05)
    # Only the first bar emission should have fired — the second is a duplicate ts_ms
    assert len(received) == 1


async def test_binance_adapter_emits_for_new_ts_ms(bus, sim_clock):
    """Different ts_ms on successive calls should emit two BarEvents."""
    from trading_harness.data.adapters.binance import BinanceAdapter

    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    # Two distinct bar timestamps (1 minute apart)
    mock_exchange = _make_mock_exchange([
        [[1704067200000, 42000.0, 42100.0, 41900.0, 42050.0, 10.5]],  # 2024-01-01T00:00:00Z
        [[1704067260000, 42050.0, 42200.0, 42000.0, 42150.0, 11.0]],  # 2024-01-01T00:01:00Z
        asyncio.CancelledError(),
    ])

    with patch("trading_harness.data.adapters.binance.ccxtpro.binance", return_value=mock_exchange):
        adapter = BinanceAdapter(bus=bus, clock=sim_clock, settings=_fake_settings())
        with pytest.raises(asyncio.CancelledError):
            await adapter.stream_symbol("BTC/USDT", "1m")

    await asyncio.sleep(0.05)
    assert len(received) == 2


async def test_binance_adapter_handles_watch_ohlcv_exception(bus, sim_clock):
    """When watch_ohlcv raises a generic Exception once, the loop retries and emits the bar."""
    from trading_harness.data.adapters.binance import BinanceAdapter

    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    # First call raises a generic exception, second call returns a valid bar
    mock_exchange = _make_mock_exchange([
        Exception("network blip"),
        [[1704067200000, 42000.0, 42100.0, 41900.0, 42050.0, 10.5]],
        asyncio.CancelledError(),
    ])

    with patch("trading_harness.data.adapters.binance.ccxtpro.binance", return_value=mock_exchange):
        adapter = BinanceAdapter(bus=bus, clock=sim_clock, settings=_fake_settings())
        with pytest.raises(asyncio.CancelledError):
            await adapter.stream_symbol("BTC/USDT", "1m")

    await asyncio.sleep(0.05)
    # Loop must have continued after the exception — bar from second call should be emitted
    assert len(received) == 1
    assert received[0].source == "binance"


async def test_binance_adapter_run_closes_exchange_on_shutdown(bus, sim_clock):
    """run() must call exchange.close() in a finally block even if cancelled."""
    from trading_harness.data.adapters.binance import BinanceAdapter

    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    mock_exchange = _make_mock_exchange([
        [[1704067200000, 42000.0, 42100.0, 41900.0, 42050.0, 10.5]],
        asyncio.CancelledError(),  # triggers cancellation mid-flight
    ])

    with patch("trading_harness.data.adapters.binance.ccxtpro.binance", return_value=mock_exchange):
        adapter = BinanceAdapter(bus=bus, clock=sim_clock, settings=_fake_settings())
        with pytest.raises(asyncio.CancelledError):
            await adapter.run(["BTC/USDT"], "1m")

    # exchange.close() must have been awaited exactly once in the finally block
    mock_exchange.close.assert_awaited_once()

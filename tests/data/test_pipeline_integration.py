"""End-to-end integration tests for the Phase 2 DataPipeline.

Drives BarEvents synthetically via bus.publish (run_adapters=False) so we can verify
the IndicatorEngine + DataQualityMonitor compose correctly without real WebSockets.
"""
import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import SimulatedClock
from trading_harness.core.events import (
    BarEvent,
    IndicatorEvent,
    SystemEvent,
    SystemEventKind,
)
from trading_harness.config.settings import IndicatorSettings


def _settings(sma_period=3, rsi_period=3):
    """Minimal Settings-like object for DataPipeline tests."""
    return SimpleNamespace(
        indicators=IndicatorSettings(sma_period=sma_period, rsi_period=rsi_period),
        alpaca_api_key=None,
        alpaca_api_secret=None,
        binance_api_key="test",
        binance_api_secret="test",
    )


def _make_bar(symbol="BTC/USDT", close=100.0, open=None, high=None, low=None,
              volume=10.0, interval="1m", source="binance", bar_start_time=None):
    return BarEvent(
        symbol=symbol,
        open=open if open is not None else close,
        high=high if high is not None else close + 0.5,
        low=low if low is not None else close - 0.5,
        close=close,
        volume=volume,
        interval=interval,
        bar_start_time=bar_start_time or datetime(2024, 1, 1, tzinfo=timezone.utc),
        source=source,
    )


async def test_pipeline_starts_with_run_adapters_false(bus, sim_clock):
    from trading_harness.data.pipeline import DataPipeline
    pipeline = DataPipeline(bus=bus, clock=sim_clock, settings=_settings())
    await pipeline.start(run_adapters=False)
    assert len(pipeline._adapter_tasks) == 0


async def test_end_to_end_valid_bar_produces_indicator_event(bus, sim_clock):
    from trading_harness.data.pipeline import DataPipeline
    pipeline = DataPipeline(bus=bus, clock=sim_clock, settings=_settings(sma_period=3, rsi_period=3))

    indicators: list[IndicatorEvent] = []
    violations: list[SystemEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def i_handler(event: IndicatorEvent):
        indicators.append(event)

    @bus.subscribe(SystemEvent)
    async def s_handler(event: SystemEvent):
        violations.append(event)

    await pipeline.start(run_adapters=False)

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    for i, close in enumerate([100.0, 101.0, 102.0, 103.0, 104.0]):
        await bus.publish(_make_bar(close=close, bar_start_time=base + timedelta(minutes=i)))
    await asyncio.sleep(0.1)

    assert len(indicators) > 0  # post-warmup IndicatorEvents emitted
    violation_events = [v for v in violations if v.kind == SystemEventKind.DATA_QUALITY_VIOLATION]
    assert len(violation_events) == 0
    assert len(pipeline.quality_monitor.halted_symbols) == 0


async def test_end_to_end_anomalous_bar_triggers_quality_violation_only(bus, sim_clock):
    from trading_harness.data.pipeline import DataPipeline
    pipeline = DataPipeline(bus=bus, clock=sim_clock, settings=_settings(sma_period=3, rsi_period=3))

    indicators: list[IndicatorEvent] = []
    violations: list[SystemEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def i_handler(event: IndicatorEvent):
        indicators.append(event)

    @bus.subscribe(SystemEvent)
    async def s_handler(event: SystemEvent):
        violations.append(event)

    await pipeline.start(run_adapters=False)

    # Anomalous: high < low
    await bus.publish(_make_bar(open=100.0, high=99.0, low=101.0, close=100.0))
    await asyncio.sleep(0.05)

    violation_events = [v for v in violations if v.kind == SystemEventKind.DATA_QUALITY_VIOLATION]
    assert len(violation_events) == 1
    assert "anomalous_tick" in violation_events[0].message
    assert "BTC/USDT" in pipeline.quality_monitor.halted_symbols
    assert len(indicators) == 0  # no warmup achieved on a single bad bar


async def test_end_to_end_per_symbol_isolation(bus, sim_clock):
    from trading_harness.data.pipeline import DataPipeline
    pipeline = DataPipeline(bus=bus, clock=sim_clock, settings=_settings(sma_period=3, rsi_period=3))

    indicators: list[IndicatorEvent] = []
    violations: list[SystemEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def i_handler(event: IndicatorEvent):
        indicators.append(event)

    @bus.subscribe(SystemEvent)
    async def s_handler(event: SystemEvent):
        violations.append(event)

    await pipeline.start(run_adapters=False)

    # 5 valid bars for BTC/USDT
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    for i, close in enumerate([100.0, 101.0, 102.0, 103.0, 104.0]):
        await bus.publish(_make_bar(symbol="BTC/USDT", close=close,
                                    bar_start_time=base + timedelta(minutes=i)))
    # 1 anomalous bar for ETH/USDT
    await bus.publish(_make_bar(symbol="ETH/USDT", open=200.0, high=199.0, low=201.0, close=200.0))
    await asyncio.sleep(0.1)

    assert "ETH/USDT" in pipeline.quality_monitor.halted_symbols
    assert "BTC/USDT" not in pipeline.quality_monitor.halted_symbols
    btc_indicators = [i for i in indicators if i.symbol == "BTC/USDT"]
    assert len(btc_indicators) > 0
    assert not bus.is_halted  # D-13: global kill switch NOT triggered


async def test_pipeline_stop_cancels_adapter_tasks(bus, sim_clock):
    from trading_harness.data.pipeline import DataPipeline
    pipeline = DataPipeline(bus=bus, clock=sim_clock, settings=_settings())
    await pipeline.start(run_adapters=False)

    sentinel = asyncio.create_task(asyncio.sleep(60), name="sentinel")
    pipeline._adapter_tasks.append(sentinel)

    await pipeline.stop()
    assert sentinel.cancelled() or sentinel.done()
    assert len(pipeline._adapter_tasks) == 0

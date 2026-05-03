"""Tests for AlpacaAdapter — equity bar + news WebSocket adapter.

Covers:
- Bar emission with source="alpaca", interval="1m", UTC-aware bar_start_time
- Naive timestamp coercion to UTC (RESEARCH.md Pattern 2)
- News emission: one NewsEvent per symbol
- Future-dated news rejection (D-09): SystemEvent(DATA_QUALITY_VIOLATION) emitted
- Empty symbols list: no crash, no event
- Credential guard: ValueError raised when api_key/secret are None
"""
import asyncio
import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from trading_harness.core.bus import EventBus
from trading_harness.core.events import BarEvent, NewsEvent, SystemEvent, SystemEventKind
from trading_harness.core.clock import SimulatedClock


# ---------------------------------------------------------------------------
# Mock-construction helpers
# ---------------------------------------------------------------------------

def _alpaca_settings(api_key="test-key", api_secret="test-secret"):
    return SimpleNamespace(
        alpaca_api_key=api_key,
        alpaca_api_secret=api_secret,
    )


def _make_mock_bar(symbol="AAPL", open=150.0, high=151.0, low=149.0,
                   close=150.5, volume=1000.0, timestamp=None):
    bar = MagicMock()
    bar.symbol = symbol
    bar.open = open
    bar.high = high
    bar.low = low
    bar.close = close
    bar.volume = volume
    bar.timestamp = timestamp or datetime(2024, 1, 1, 9, 30, tzinfo=timezone.utc)
    return bar


def _make_mock_news(headline="Test headline", symbols=None, created_at=None):
    news = MagicMock()
    news.headline = headline
    news.symbols = symbols if symbols is not None else ["AAPL"]
    news.created_at = created_at or datetime(2024, 1, 1, tzinfo=timezone.utc)
    return news


# ---------------------------------------------------------------------------
# Bar emission tests
# ---------------------------------------------------------------------------

async def test_alpaca_on_bar_emits_bar_event(bus, sim_clock):
    """BarEvent is published with source="alpaca", interval="1m", and bar_start_time from bar.timestamp."""
    from trading_harness.data.adapters.alpaca import AlpacaAdapter
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    # Use __new__ to skip __init__ (avoids real WebSocket connection)
    adapter = AlpacaAdapter.__new__(AlpacaAdapter)
    adapter._bus = bus
    adapter._clock = sim_clock

    await adapter._on_bar(_make_mock_bar())
    await asyncio.sleep(0.05)

    assert len(received) == 1
    evt = received[0]
    assert evt.symbol == "AAPL"
    assert evt.source == "alpaca"
    assert evt.interval == "1m"
    assert evt.bar_start_time == datetime(2024, 1, 1, 9, 30, tzinfo=timezone.utc)
    assert evt.timestamp == sim_clock.now()


async def test_alpaca_on_bar_coerces_naive_timestamp_to_utc(bus, sim_clock):
    """Naive bar.timestamp is coerced to UTC-aware via .replace(tzinfo=timezone.utc)."""
    from trading_harness.data.adapters.alpaca import AlpacaAdapter
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    adapter = AlpacaAdapter.__new__(AlpacaAdapter)
    adapter._bus = bus
    adapter._clock = sim_clock

    naive_ts = datetime(2024, 1, 1, 9, 30)  # no tzinfo
    await adapter._on_bar(_make_mock_bar(timestamp=naive_ts))
    await asyncio.sleep(0.05)

    assert len(received) == 1
    assert received[0].bar_start_time.tzinfo == timezone.utc


# ---------------------------------------------------------------------------
# News emission tests
# ---------------------------------------------------------------------------

async def test_alpaca_on_news_emits_one_news_event_per_symbol(bus, sim_clock):
    """One NewsEvent per symbol in news.symbols, each with source="alpaca"."""
    from trading_harness.data.adapters.alpaca import AlpacaAdapter
    received = []

    @bus.subscribe(NewsEvent)
    async def handler(event: NewsEvent):
        received.append(event)

    await bus.start()

    adapter = AlpacaAdapter.__new__(AlpacaAdapter)
    adapter._bus = bus
    # Use a clock set well into the future relative to news.created_at so it's not rejected
    future_clock = SimulatedClock(start=datetime(2024, 6, 1, tzinfo=timezone.utc))
    adapter._clock = future_clock

    news = _make_mock_news(
        headline="X",
        symbols=["AAPL", "MSFT"],
        created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )
    await adapter._on_news(news)
    await asyncio.sleep(0.05)

    assert len(received) == 2
    symbols_seen = {e.symbol for e in received}
    assert symbols_seen == {"AAPL", "MSFT"}
    for e in received:
        assert e.source == "alpaca"


async def test_alpaca_on_news_rejects_future_dated_news(bus, sim_clock):
    """Future-dated news (created_at > clock.now()) emits SystemEvent(DATA_QUALITY_VIOLATION).

    D-09: no NewsEvent must be published; exactly one SystemEvent with the violation kind.
    """
    from trading_harness.data.adapters.alpaca import AlpacaAdapter
    news_events = []
    system_events = []

    @bus.subscribe(NewsEvent)
    async def news_handler(event: NewsEvent):
        news_events.append(event)

    @bus.subscribe(SystemEvent)
    async def sys_handler(event: SystemEvent):
        system_events.append(event)

    await bus.start()

    adapter = AlpacaAdapter.__new__(AlpacaAdapter)
    adapter._bus = bus
    adapter._clock = sim_clock  # clock is at 2024-01-01

    future_news = _make_mock_news(
        headline="future news",
        symbols=["AAPL"],
        created_at=datetime(2030, 1, 1, tzinfo=timezone.utc),  # future
    )
    await adapter._on_news(future_news)
    await asyncio.sleep(0.05)

    assert len(news_events) == 0
    assert len(system_events) == 1
    assert system_events[0].kind == SystemEventKind.DATA_QUALITY_VIOLATION
    assert "future-dated" in system_events[0].message


async def test_alpaca_on_news_handles_empty_symbols_list(bus, sim_clock):
    """Empty symbols list must not crash or emit any NewsEvent."""
    from trading_harness.data.adapters.alpaca import AlpacaAdapter
    received = []

    @bus.subscribe(NewsEvent)
    async def handler(event: NewsEvent):
        received.append(event)

    await bus.start()

    adapter = AlpacaAdapter.__new__(AlpacaAdapter)
    adapter._bus = bus
    future_clock = SimulatedClock(start=datetime(2024, 6, 1, tzinfo=timezone.utc))
    adapter._clock = future_clock

    news = _make_mock_news(
        headline="no symbols",
        symbols=[],
        created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )
    await adapter._on_news(news)
    await asyncio.sleep(0.05)

    assert len(received) == 0


# ---------------------------------------------------------------------------
# Credential guard test
# ---------------------------------------------------------------------------

def test_alpaca_adapter_raises_when_credentials_missing():
    """AlpacaAdapter.__init__ must raise ValueError with 'ALPACA_API_KEY' in message
    when api_key is None — fail-fast before stream construction (T-02-03-07).
    """
    from trading_harness.data.adapters.alpaca import AlpacaAdapter
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock

    bus = EventBus()
    clock = SimulatedClock()
    bad_settings = _alpaca_settings(api_key=None, api_secret=None)

    with pytest.raises(ValueError, match="ALPACA_API_KEY"):
        AlpacaAdapter(bus=bus, clock=clock, settings=bad_settings)

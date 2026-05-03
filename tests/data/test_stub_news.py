"""Tests for StubNewsAdapter — synthetic deterministic crypto news adapter (D-08).

Covers:
- NewsEvent emitted with source="stub", symbol matching, published_at=clock.now()
- Determinism: same seed => same headline sequence
- Divergence: different seeds produce different headlines over 5 samples
"""
import asyncio
import pytest
from datetime import datetime, timezone

from trading_harness.core.bus import EventBus
from trading_harness.core.events import NewsEvent
from trading_harness.core.clock import SimulatedClock


# ---------------------------------------------------------------------------
# Source and event shape tests
# ---------------------------------------------------------------------------

async def test_stub_news_emits_news_event_with_stub_source(bus, sim_clock):
    """emit() publishes exactly one NewsEvent with source="stub" and published_at=clock.now()."""
    from trading_harness.data.adapters.stub_news import StubNewsAdapter
    received = []

    @bus.subscribe(NewsEvent)
    async def handler(event: NewsEvent):
        received.append(event)

    await bus.start()
    adapter = StubNewsAdapter(bus=bus, clock=sim_clock, seed=42)
    await adapter.emit("BTC/USDT")
    await asyncio.sleep(0.05)

    assert len(received) == 1
    assert received[0].symbol == "BTC/USDT"
    assert received[0].source == "stub"
    assert received[0].published_at == sim_clock.now()
    assert len(received[0].headline) > 0


# ---------------------------------------------------------------------------
# Determinism tests
# ---------------------------------------------------------------------------

async def test_stub_news_is_deterministic_with_fixed_seed():
    """Two StubNewsAdapter instances with seed=42 emit identical headlines for the same symbol."""
    bus1 = EventBus()
    bus2 = EventBus()
    clock1 = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    clock2 = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))

    headlines1 = []
    headlines2 = []

    @bus1.subscribe(NewsEvent)
    async def handler1(event: NewsEvent):
        headlines1.append(event.headline)

    @bus2.subscribe(NewsEvent)
    async def handler2(event: NewsEvent):
        headlines2.append(event.headline)

    from trading_harness.data.adapters.stub_news import StubNewsAdapter

    await bus1.start()
    await bus2.start()

    adapter1 = StubNewsAdapter(bus=bus1, clock=clock1, seed=42)
    adapter2 = StubNewsAdapter(bus=bus2, clock=clock2, seed=42)

    for _ in range(5):
        await adapter1.emit("BTC/USDT")
        await adapter2.emit("BTC/USDT")

    await asyncio.sleep(0.1)

    assert len(headlines1) == 5
    assert len(headlines2) == 5
    assert headlines1 == headlines2


async def test_stub_news_different_seeds_diverge():
    """seed=42 vs seed=99 produce at least one different headline over 5 emissions."""
    bus42 = EventBus()
    bus99 = EventBus()
    clock42 = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    clock99 = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))

    headlines42 = []
    headlines99 = []

    @bus42.subscribe(NewsEvent)
    async def handler42(event: NewsEvent):
        headlines42.append(event.headline)

    @bus99.subscribe(NewsEvent)
    async def handler99(event: NewsEvent):
        headlines99.append(event.headline)

    from trading_harness.data.adapters.stub_news import StubNewsAdapter

    await bus42.start()
    await bus99.start()

    adapter42 = StubNewsAdapter(bus=bus42, clock=clock42, seed=42)
    adapter99 = StubNewsAdapter(bus=bus99, clock=clock99, seed=99)

    for _ in range(5):
        await adapter42.emit("BTC/USDT")
        await adapter99.emit("BTC/USDT")

    await asyncio.sleep(0.1)

    assert len(headlines42) == 5
    assert len(headlines99) == 5
    # At least one headline must differ between the two seeds
    assert headlines42 != headlines99, "Different seeds should produce different headline sequences"

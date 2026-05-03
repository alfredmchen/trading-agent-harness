"""Synthetic crypto news adapter (D-08).

Generates deterministic NewsEvent instances with source="stub" for crypto symbols.
Real crypto news (CryptoPanic, NewsAPI) is deferred to v2 per D-08.

Determinism: a fixed seed (default 42) ensures test reproducibility — same seed,
same symbol sequence, same headlines. Downstream agents MUST gate on source="stub"
to avoid trading on synthetic data (T-02-03-06).
"""
import random

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import NewsEvent


class StubNewsAdapter:
    """Emits synthetic NewsEvent for crypto symbols. source="stub".

    All events carry source="stub" — the frozen Pydantic model makes this field
    immutable post-construction, so downstream agents can reliably gate on it (T-02-03-06).
    """

    _HEADLINE_TEMPLATES = (
        "{symbol} breaks key resistance level on heavy volume",
        "Analysts turn bullish on {symbol} following technical breakout",
        "{symbol} sees increased institutional accumulation",
        "On-chain metrics flash bullish signal for {symbol}",
        "{symbol} consolidation pattern resolves to upside",
        "Whale activity in {symbol} hits 30-day high",
        "{symbol} correlation with macro assets weakens",
    )

    def __init__(self, bus: EventBus, clock: Clock, seed: int = 42) -> None:
        self._bus = bus
        self._clock = clock
        # Fixed-seed PRNG for deterministic test output (D-08 reproducibility requirement)
        self._rng = random.Random(seed)

    async def emit(self, symbol: str) -> None:
        """Publish one synthetic NewsEvent for `symbol` using clock.now() as published_at."""
        template = self._rng.choice(self._HEADLINE_TEMPLATES)
        event = NewsEvent(
            symbol=symbol,
            headline=template.format(symbol=symbol),
            published_at=self._clock.now(),
            source="stub",
        )
        await self._bus.publish(event)

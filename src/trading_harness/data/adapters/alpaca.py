"""Alpaca equity bar + news WebSocket adapter using alpaca-py SDK.

Implements DATA-01 (equities OHLCV) via StockDataStream and DATA-02 (news with
validated timestamps) via NewsDataStream. Per D-09 future-dated news is rejected
and emitted as SystemEvent(DATA_QUALITY_VIOLATION).

CRITICAL Pitfall 2: alpaca-py StockDataStream.run() calls asyncio.run() internally,
which conflicts with our existing event loop. We use asyncio.create_task(stream._run_forever())
instead. [VERIFIED: alpaca-py GitHub issue #193, #476]
"""
import asyncio
from datetime import timezone

import structlog
from alpaca.data.live import NewsDataStream, StockDataStream

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import (
    BarEvent,
    NewsEvent,
    SystemEvent,
    SystemEventKind,
)

logger = structlog.get_logger(__name__)


class AlpacaAdapter:
    """Streams equity bars + news from Alpaca via WebSocket and publishes BarEvent / NewsEvent."""

    def __init__(self, bus: EventBus, clock: Clock, settings) -> None:
        # Guard at construction (per RESEARCH.md): keys are Optional[str] in Settings,
        # but live adapter requires them. Fail fast with clear message (T-02-03-07).
        if not settings.alpaca_api_key or not settings.alpaca_api_secret:
            raise ValueError(
                "AlpacaAdapter requires ALPACA_API_KEY and ALPACA_API_SECRET in Settings"
            )
        self._bus = bus
        self._clock = clock
        self._stock_stream = StockDataStream(
            api_key=settings.alpaca_api_key,
            secret_key=settings.alpaca_api_secret,
        )
        self._news_stream = NewsDataStream(
            api_key=settings.alpaca_api_key,
            secret_key=settings.alpaca_api_secret,
        )

    async def _on_bar(self, bar) -> None:
        """Callback registered with StockDataStream.subscribe_bars.

        Coerces naive bar.timestamp to UTC (T-02-03-04 / RESEARCH.md Pattern 2).
        """
        # Coerce naive datetime to UTC if needed (alpaca-py may return naive)
        ts = bar.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        event = BarEvent(
            timestamp=self._clock.now(),
            symbol=bar.symbol,
            open=float(bar.open),
            high=float(bar.high),
            low=float(bar.low),
            close=float(bar.close),
            volume=float(bar.volume),
            interval="1m",  # alpaca-py StockDataStream.subscribe_bars delivers minute bars
            bar_start_time=ts,
            source="alpaca",
        )
        await self._bus.publish(event)

    async def _on_news(self, news) -> None:
        """Callback registered with NewsDataStream.subscribe_news.

        D-09 future-news gating: news.created_at > clock.now() triggers
        SystemEvent(DATA_QUALITY_VIOLATION) instead of NewsEvent.
        T-02-03-05: empty symbols list silently skipped (no crash).
        CR-03: coerce naive created_at to UTC (same pattern as _on_bar) to
            prevent TypeError when comparing offset-naive vs offset-aware datetimes.
        """
        # Coerce naive datetime to UTC if needed (alpaca-py may return naive for news)
        created_at = news.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if created_at > self._clock.now():
            logger.warning(
                "future_dated_news_rejected",
                headline=news.headline,
                created_at=str(created_at),
            )
            await self._bus.publish(SystemEvent(
                kind=SystemEventKind.DATA_QUALITY_VIOLATION,
                message=f"future-dated news rejected: published_at={created_at}",
            ))
            return
        # Skip news with no symbol attribution (T-02-03-05)
        if not news.symbols:
            return
        for symbol in news.symbols:
            event = NewsEvent(
                symbol=symbol,
                headline=news.headline,
                published_at=created_at,
                source="alpaca",
            )
            await self._bus.publish(event)

    async def run(self, symbols: list[str]) -> None:
        """Subscribe to bars and news then start both streams.

        Uses _run_forever() (Pitfall 2): NEVER call .run() — it calls asyncio.run()
        internally which conflicts with the existing event loop.

        WR-03 — KNOWN FRAGILE DEPENDENCY on alpaca-py internals:
        _run_forever() is a private API (leading underscore) that is NOT documented
        as stable. It was chosen as the only event-loop-compatible entry point per
        alpaca-py GitHub issues #193 and #476. A patch release of alpaca-py could
        rename or remove it. The version is pinned to alpaca-py==0.43.4 in
        pyproject.toml; verify the lockfile enforces this on every dependency update.
        If _run_forever() disappears, wrap the stream with threading.Thread instead.
        """
        self._stock_stream.subscribe_bars(self._on_bar, *symbols)
        self._news_stream.subscribe_news(self._on_news, "*")
        # WR-03: runtime guard — fail fast with a clear message if alpaca-py removes
        # this private method rather than crashing with an opaque AttributeError.
        if not hasattr(self._stock_stream, "_run_forever"):
            raise RuntimeError(
                "alpaca-py does not expose StockDataStream._run_forever(); "
                "the Pitfall 2 workaround is broken. Check the alpaca-py changelog "
                "and update AlpacaAdapter.run() accordingly. "
                "(See alpaca-py GitHub issues #193 and #476)"
            )
        if not hasattr(self._news_stream, "_run_forever"):
            raise RuntimeError(
                "alpaca-py does not expose NewsDataStream._run_forever(); "
                "the Pitfall 2 workaround is broken. Check the alpaca-py changelog "
                "and update AlpacaAdapter.run() accordingly."
            )
        # Pitfall 2: NEVER call .run() — it calls asyncio.run() internally
        await asyncio.gather(
            asyncio.create_task(self._stock_stream._run_forever()),
            asyncio.create_task(self._news_stream._run_forever()),
        )

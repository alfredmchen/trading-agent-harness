"""Binance OHLCV WebSocket adapter using ccxt.pro async API.

Implements DATA-01 (crypto exchange OHLCV ingestion) per D-10 (ccxt.pro, not python-binance)
and D-11 (WebSocket streaming, not REST polling).

Closed-bar dedup (Pitfall 1):
    ccxt.pro watch_ohlcv() with newUpdates=True returns only changed bars, but the
    in-progress current bar is included if it changed. We track _last_bar_ts per symbol
    and only emit when the bar timestamp is strictly newer than the last emitted one.

Reconnection: ccxt.pro applies exponential backoff automatically on disconnect; the
    outer while True + try/except is the retry container, ccxt.pro handles backoff.
"""
import asyncio
from datetime import datetime, timezone

import ccxt.pro as ccxtpro
import structlog

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import BarEvent

logger = structlog.get_logger(__name__)


class BinanceAdapter:
    """Streams OHLCV bars from Binance via ccxt.pro WebSocket and publishes BarEvents."""

    def __init__(self, bus: EventBus, clock: Clock, settings) -> None:
        self._bus = bus
        self._clock = clock
        self._exchange = ccxtpro.binance({
            "apiKey": settings.binance_api_key,
            "secret": settings.binance_api_secret,
            "newUpdates": True,  # return only changed bars since last call
        })
        # Per-symbol last emitted bar open timestamp (ms epoch). Pitfall 1 dedup.
        self._last_bar_ts: dict[str, int] = {}

    async def stream_symbol(self, symbol: str, timeframe: str) -> None:
        """Persistent loop for one symbol. Reconnects automatically via ccxt.pro backoff."""
        while True:
            try:
                bars = await self._exchange.watch_ohlcv(symbol, timeframe)
                for bar in bars:
                    ts_ms, open_, high, low, close, volume = bar
                    # Pitfall 1: only emit bars with a strictly newer timestamp
                    if ts_ms > self._last_bar_ts.get(symbol, 0):
                        self._last_bar_ts[symbol] = ts_ms
                        event = BarEvent(
                            timestamp=self._clock.now(),
                            symbol=symbol,
                            open=open_,
                            high=high,
                            low=low,
                            close=close,
                            volume=volume,
                            interval=timeframe,
                            # Pitfall 3: Binance ts is bar OPEN time
                            bar_start_time=datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc),
                            source="binance",
                        )
                        await self._bus.publish(event)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                # ccxt.pro reconnects automatically; log and let loop retry
                logger.warning(
                    "binance_adapter_error",
                    symbol=symbol,
                    timeframe=timeframe,
                    exc=str(e),
                )

    async def run(self, symbols: list[str], timeframe: str) -> None:
        """Run streaming loops for multiple symbols concurrently. Closes exchange on exit."""
        if not symbols:
            logger.warning(
                "binance_adapter_no_symbols",
                msg="run() called with empty symbols list — no streams started",
            )
            return
        tasks = [asyncio.create_task(self.stream_symbol(s, timeframe)) for s in symbols]
        try:
            await asyncio.gather(*tasks)
        finally:
            await self._exchange.close()

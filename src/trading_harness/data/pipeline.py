"""End-to-end Phase 2 data pipeline composition.

Wires together:
  - BinanceAdapter (crypto OHLCV via ccxt.pro)
  - AlpacaAdapter (equity OHLCV + news via alpaca-py) -- optional, requires credentials
  - StubNewsAdapter (synthetic crypto news)
  - IndicatorEngine (talipp SMA/RSI/VWAP)
  - DataQualityMonitor (anomalous tick / bar gap / stale feed)

Pitfall 5: IndicatorEngine and DataQualityMonitor are instantiated in __init__
and bus.start() is deferred to start(). This ensures subscriber consumer tasks
are spawned for all subscriptions registered at construction time.

D-13: data quality violations are per-symbol; downstream consumers must gate on
quality_monitor.halted_symbols when consuming BarEvent / IndicatorEvent.
"""
import asyncio
from typing import Optional

import structlog

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.data.adapters.binance import BinanceAdapter
from trading_harness.data.adapters.stub_news import StubNewsAdapter
from trading_harness.data.indicators import IndicatorEngine
from trading_harness.data.quality import DataQualityMonitor, _parse_interval

logger = structlog.get_logger(__name__)


class DataPipeline:
    """End-to-end Phase 2 data pipeline.

    Construction wires subscribers (IndicatorEngine, DataQualityMonitor) onto the
    bus. start() launches the bus consumer tasks AND any configured adapters.
    Adapters that require credentials (AlpacaAdapter) are skipped when credentials
    are absent so the pipeline can run in crypto-only mode.
    """

    def __init__(self, bus: EventBus, clock: Clock, settings) -> None:
        self._bus = bus
        self._clock = clock
        self._settings = settings

        # Pitfall 5: subscribers MUST be created before bus.start()
        # CR-02: quality_monitor must be constructed FIRST so it can be injected
        # into IndicatorEngine, which gates bar processing on halted_symbols.
        self.quality_monitor = DataQualityMonitor(bus=bus, clock=clock)
        self.indicator_engine = IndicatorEngine(
            bus=bus,
            settings=settings.indicators,
            quality_monitor=self.quality_monitor,
        )

        # Adapters are constructed lazily in start() so we can decide based on
        # available credentials. This avoids ValueError on missing Alpaca creds
        # when the user only wants crypto.
        self.binance: Optional[BinanceAdapter] = None
        self.alpaca = None  # AlpacaAdapter, lazy import to avoid circular concerns
        self.stub_news: Optional[StubNewsAdapter] = None

        self._adapter_tasks: list[asyncio.Task] = []

    async def start(
        self,
        *,
        binance_symbols: Optional[list[str]] = None,
        binance_timeframe: str = "1m",
        alpaca_symbols: Optional[list[str]] = None,
        stub_news_symbols: Optional[list[str]] = None,
        run_adapters: bool = True,
    ) -> None:
        """Start the bus and (optionally) launch configured adapter tasks.

        Set run_adapters=False to start the bus only -- useful for tests that
        drive BarEvents synthetically via bus.publish.
        """
        await self._bus.start()
        if not run_adapters:
            return

        # Binance -- crypto OHLCV
        if binance_symbols:
            self.binance = BinanceAdapter(
                bus=self._bus, clock=self._clock, settings=self._settings,
            )
            self._adapter_tasks.append(
                asyncio.create_task(
                    self.binance.run(binance_symbols, binance_timeframe),
                    name="binance_adapter",
                )
            )
            # CR-01: launch per-symbol stale-feed watchdog tasks (D-14 check (c)).
            # register_symbol() pre-registers the asyncio.Event (WR-05) BEFORE the
            # task starts so bars arriving immediately are not invisible to the monitor.
            interval_seconds = _parse_interval(binance_timeframe).total_seconds()
            for symbol in binance_symbols:
                self.quality_monitor.register_symbol(symbol)
                self._adapter_tasks.append(
                    asyncio.create_task(
                        self.quality_monitor._stale_monitor(symbol, interval_seconds),
                        name=f"stale_monitor_{symbol}",
                    )
                )

        # Alpaca -- equity OHLCV + news (skip silently if no credentials)
        if alpaca_symbols:
            if self._settings.alpaca_api_key and self._settings.alpaca_api_secret:
                from trading_harness.data.adapters.alpaca import AlpacaAdapter
                self.alpaca = AlpacaAdapter(
                    bus=self._bus, clock=self._clock, settings=self._settings,
                )
                self._adapter_tasks.append(
                    asyncio.create_task(
                        self.alpaca.run(alpaca_symbols),
                        name="alpaca_adapter",
                    )
                )
                # CR-01: stale-feed watchdogs for Alpaca symbols (1m minute bars)
                alpaca_interval_seconds = _parse_interval("1m").total_seconds()
                for symbol in alpaca_symbols:
                    self.quality_monitor.register_symbol(symbol)
                    self._adapter_tasks.append(
                        asyncio.create_task(
                            self.quality_monitor._stale_monitor(symbol, alpaca_interval_seconds),
                            name=f"stale_monitor_{symbol}",
                        )
                    )
            else:
                logger.warning(
                    "alpaca_skipped_no_credentials",
                    reason="ALPACA_API_KEY/SECRET not set in Settings",
                )

        # Stub news -- crypto synthetic
        if stub_news_symbols:
            self.stub_news = StubNewsAdapter(bus=self._bus, clock=self._clock)
            # The stub adapter does not run a persistent loop; emission is on demand.
            # Callers can invoke await self.stub_news.emit(symbol) directly.

    async def stop(self) -> None:
        """Cancel all adapter tasks and wait for shutdown."""
        for task in self._adapter_tasks:
            task.cancel()
        for task in self._adapter_tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._adapter_tasks.clear()

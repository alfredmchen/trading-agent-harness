"""Data quality monitor — DATA-04 implementation per D-13 + D-14.

Three checks (D-14):
  (a) Anomalous tick: OHLCV cross-field validation
      high >= low, high >= open, high >= close, low <= open, low <= close, volume >= 0
  (b) Bar gap: bar_start_time != prev.bar_start_time + interval_td
  (c) Stale feed: no bar received within 2 * interval_seconds (separate asyncio.Task per symbol)

Per D-13: violations emit SystemEvent(DATA_QUALITY_VIOLATION) and add the symbol to
halted_symbols. The global kill switch is NOT triggered — a stale Binance feed must
not halt Alpaca positions. Downstream consumers gate on `monitor.halted_symbols`.

Pitfall 5: instantiate this monitor BEFORE bus.start() so the @bus.subscribe consumer
task is properly spawned.
"""
import asyncio
from datetime import timedelta

import structlog

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import (
    BarEvent,
    SystemEvent,
    SystemEventKind,
)

logger = structlog.get_logger(__name__)


def _parse_interval(interval: str) -> timedelta:
    """Parse '1m' / '5m' / '1h' / '30s' into a timedelta."""
    if interval.endswith("m"):
        return timedelta(minutes=int(interval[:-1]))
    if interval.endswith("h"):
        return timedelta(hours=int(interval[:-1]))
    if interval.endswith("s"):
        return timedelta(seconds=int(interval[:-1]))
    raise ValueError(f"unsupported interval format: {interval!r}")


class DataQualityMonitor:
    """Subscribes to BarEvent; runs anomalous-tick / bar-gap / stale-feed checks."""

    def __init__(self, bus: EventBus, clock: Clock) -> None:
        self._bus = bus
        self._clock = clock
        # Per-symbol last-seen bar (for gap detection)
        self._last_bar: dict[str, BarEvent] = {}
        # Per-symbol asyncio.Event (set when a bar arrives, watched by stale monitor)
        self._bar_received: dict[str, asyncio.Event] = {}
        # D-13: per-symbol halt set (NOT global kill switch)
        self._halted_symbols: set[str] = set()

        # Pitfall 5: subscribe at construction time, BEFORE bus.start()
        @bus.subscribe(BarEvent)
        async def _on_bar_subscriber(event: BarEvent) -> None:
            await self._on_bar(event)

    @property
    def halted_symbols(self) -> frozenset[str]:
        """D-13: symbols currently halted due to data quality violation. Immutable copy."""
        return frozenset(self._halted_symbols)

    async def _on_bar(self, event: BarEvent) -> None:
        symbol = event.symbol

        # (a) Anomalous tick check (D-14c)
        if not self._is_valid_ohlcv(event):
            await self._emit_violation(
                symbol,
                "anomalous_tick",
                f"{symbol}: OHLCV cross-field validation failed "
                f"(o={event.open} h={event.high} l={event.low} c={event.close} v={event.volume})",
            )
            return  # Do not advance state on bad data

        # (b) Bar gap check (D-14b)
        if symbol in self._last_bar:
            prev = self._last_bar[symbol]
            try:
                interval_td = _parse_interval(event.interval)
                expected_start = prev.bar_start_time + interval_td
                if event.bar_start_time != expected_start:
                    await self._emit_violation(
                        symbol,
                        "bar_gap",
                        f"{symbol}: expected bar at {expected_start.isoformat()}, "
                        f"got {event.bar_start_time.isoformat()}",
                    )
            except ValueError as e:
                logger.warning("interval_parse_error", interval=event.interval, exc=str(e))

        self._last_bar[symbol] = event

        # Notify the stale-monitor task (if running) that a bar arrived
        if symbol in self._bar_received:
            self._bar_received[symbol].set()

    @staticmethod
    def _is_valid_ohlcv(e: BarEvent) -> bool:
        """D-14c cross-field validation."""
        return (
            e.high >= e.low
            and e.high >= e.open
            and e.high >= e.close
            and e.low <= e.open
            and e.low <= e.close
            and e.volume >= 0
        )

    async def _emit_violation(self, symbol: str, check: str, message: str) -> None:
        """Emit SystemEvent(DATA_QUALITY_VIOLATION) and halt the symbol (D-13).

        Suppresses redundant events if the symbol is already halted to avoid
        noise from repeated violations masking genuinely new issues.
        """
        already_halted = symbol in self._halted_symbols
        self._halted_symbols.add(symbol)
        if already_halted:
            logger.debug(
                "data_quality_violation_suppressed_already_halted",
                symbol=symbol,
                check=check,
            )
            return
        logger.warning("data_quality_violation", symbol=symbol, check=check, message=message)
        await self._bus.publish(SystemEvent(
            kind=SystemEventKind.DATA_QUALITY_VIOLATION,
            message=f"[{check}] {message}",
        ))

    def register_symbol(self, symbol: str) -> None:
        """Pre-register a per-symbol asyncio.Event before launching _stale_monitor.

        Must be called synchronously BEFORE starting the _stale_monitor task so
        that _on_bar() can signal the event from the very first bar, eliminating
        the race window where early bars are invisible to the watchdog (WR-05).
        """
        if symbol not in self._bar_received:
            self._bar_received[symbol] = asyncio.Event()

    async def _stale_monitor(self, symbol: str, interval_seconds: float) -> None:
        """Per-symbol stale-feed watcher. Run as a separate asyncio.Task per symbol.

        Resets a deadline of 2x interval_seconds each time a BarEvent arrives.
        On TimeoutError emits SystemEvent(DATA_QUALITY_VIOLATION) and continues
        watching (does not exit — a temporarily-stale feed may recover).

        Call register_symbol(symbol) before creating this task to avoid the race
        where early bars arrive before the Event is registered here (WR-05).
        """
        deadline = 2.0 * interval_seconds
        # Use the pre-registered event if available; fall back to creating one here
        # for backwards compatibility with direct task creation in tests.
        if symbol not in self._bar_received:
            self._bar_received[symbol] = asyncio.Event()
        event = self._bar_received[symbol]
        try:
            while True:
                event.clear()
                try:
                    async with asyncio.timeout(deadline):
                        await event.wait()
                    # Bar arrived in time — loop and wait for next
                except TimeoutError:
                    await self._emit_violation(
                        symbol,
                        "stale_feed",
                        f"{symbol}: no bar received within {deadline:.3f}s "
                        f"(2x interval_seconds={interval_seconds})",
                    )
        finally:
            # Clean up the per-symbol event reference if the task is cancelled
            self._bar_received.pop(symbol, None)

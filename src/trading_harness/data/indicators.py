"""Technical indicator engine — talipp-backed SMA / RSI / VWAP per (symbol, interval).

Implements DATA-03 per D-03 (separate IndicatorEvent), D-04 (single global config),
D-05 (SMA + RSI + VWAP initial set, pluggable).

Pitfall 4: VWAP is reset to a fresh instance at every UTC-date boundary so the
    intraday-VWAP semantics are preserved. talipp's VWAP accumulates indefinitely
    otherwise.

Pitfall 5: This engine MUST be instantiated BEFORE bus.start(). The @bus.subscribe
    decorator inside __init__ registers a queue; bus.start() spawns the consumer task.
    Instantiating after start() leaves the queue without a consumer.

Warmup behavior (Claude's Discretion): IndicatorEvent is NOT emitted while any
    indicator returns None. talipp returns None for windowed indicators until the
    window fills (SMA(N) needs N bars, RSI(N) needs N+1 bars). This avoids
    delivering partial data to agents.
"""
from dataclasses import dataclass
from datetime import date

from talipp.indicators import SMA, RSI, VWAP
from talipp.ohlcv import OHLCV

from trading_harness.config.settings import IndicatorSettings
from trading_harness.core.bus import EventBus
from trading_harness.core.events import BarEvent, IndicatorEvent


@dataclass
class SymbolIndicatorState:
    """Per-(symbol, interval) talipp state plus last-seen UTC date for VWAP reset."""
    sma: SMA
    rsi: RSI
    vwap: VWAP
    last_bar_date: date | None = None


class IndicatorEngine:
    """Subscribes to BarEvent, computes SMA/RSI/VWAP via talipp, publishes IndicatorEvent.

    Instantiate BEFORE calling bus.start() (Pitfall 5). The @bus.subscribe decorator
    inside __init__ registers the handler queue; bus.start() spawns the consumer task.

    Adding a new indicator:
    1. Add the talipp indicator field to SymbolIndicatorState
    2. Initialize it in _get_or_create_state()
    3. Call .add() in _on_bar() after the VWAP reset check
    4. Read [-1] value and add to the None guard
    5. Add the key/value to the values dict in the IndicatorEvent publish call
    """

    def __init__(self, bus: EventBus, settings: IndicatorSettings,
                 quality_monitor=None) -> None:
        self._bus = bus
        self._settings = settings
        # Optional DataQualityMonitor reference. When provided, bars for halted symbols
        # are dropped before feeding talipp indicators, preventing corrupted OHLCV data
        # from poisoning indicator state and emitting bad IndicatorEvents (CR-02).
        self._quality_monitor = quality_monitor
        # Keyed by (symbol, interval) so the same symbol on multiple timeframes is independent
        self._state: dict[tuple[str, str], SymbolIndicatorState] = {}

        # Pitfall 5: subscribe at construction time, BEFORE bus.start()
        @bus.subscribe(BarEvent)
        async def _on_bar_subscriber(event: BarEvent) -> None:
            await self._on_bar(event)

    def _get_or_create_state(self, symbol: str, interval: str) -> SymbolIndicatorState:
        key = (symbol, interval)
        if key not in self._state:
            self._state[key] = SymbolIndicatorState(
                sma=SMA(self._settings.sma_period),
                rsi=RSI(self._settings.rsi_period),
                vwap=VWAP(),
                last_bar_date=None,
            )
        return self._state[key]

    async def _on_bar(self, event: BarEvent) -> None:
        # CR-02: gate on quality monitor halt state. If the symbol has been halted
        # due to anomalous tick / bar gap / stale feed, do not feed the corrupted
        # data into talipp indicators or emit IndicatorEvent with bad values.
        if self._quality_monitor and event.symbol in self._quality_monitor.halted_symbols:
            return
        state = self._get_or_create_state(event.symbol, event.interval)
        bar_date = event.bar_start_time.date()

        # Pitfall 4: reset VWAP at UTC date boundary crossings
        if state.last_bar_date is not None and bar_date != state.last_bar_date:
            state.vwap = VWAP()
        state.last_bar_date = bar_date

        # Incremental updates (talipp .add() is O(1))
        ohlcv = OHLCV(event.open, event.high, event.low, event.close, event.volume)
        state.sma.add(event.close)
        state.rsi.add(event.close)
        state.vwap.add(ohlcv)

        # talipp returns None during warmup; len() guard prevents IndexError on empty sequences
        sma_val = state.sma[-1] if len(state.sma) > 0 else None
        rsi_val = state.rsi[-1] if len(state.rsi) > 0 else None
        vwap_val = state.vwap[-1] if len(state.vwap) > 0 else None

        # Suppress IndicatorEvent during warmup — no partial data to agents (T-02-04-01)
        if sma_val is None or rsi_val is None or vwap_val is None:
            return

        await self._bus.publish(IndicatorEvent(
            symbol=event.symbol,
            interval=event.interval,
            source=event.source,
            bar_start_time=event.bar_start_time,
            values={
                f"sma_{self._settings.sma_period}": float(sma_val),
                f"rsi_{self._settings.rsi_period}": float(rsi_val),
                "vwap": float(vwap_val),
            },
        ))

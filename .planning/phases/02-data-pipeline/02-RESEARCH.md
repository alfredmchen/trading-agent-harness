# Phase 2: Data Pipeline — Research

**Researched:** 2026-05-02
**Domain:** Async WebSocket market data ingestion, technical indicators, data quality validation
**Confidence:** HIGH (core stack verified against PyPI registry and official docs)

---

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

- **D-01:** Extend `BarEvent` with three new fields: `interval: str`, `bar_start_time: datetime` (UTC), and `source: str`. The existing `timestamp` field remains the event creation time.
- **D-02:** `bar_start_time` must be timezone-aware (UTC). Consistent with the SimulatedClock UTC contract from Phase 1.
- **D-03:** Indicators delivered via a **separate `IndicatorEvent`** emitted after each `BarEvent`. Carries `values: dict[str, float]`, `symbol`, `interval`, `source`, and `bar_start_time`.
- **D-04:** Single global indicator config — one set of indicators applied to all symbols. Config via `Settings` using `INDICATORS__SMA_PERIODS`, `INDICATORS__RSI_PERIOD` env vars.
- **D-05:** Phase 2 ships SMA (configurable period), RSI (configurable period), VWAP. Indicator engine is pluggable — adding a new indicator is adding a function.
- **D-06:** `NewsEvent` carries: `symbol`, `headline`, `published_at` (UTC datetime), `source`. No pre-computed sentiment.
- **D-07:** Equities news from Alpaca news API.
- **D-08:** Crypto news: `StubNewsAdapter` in Phase 2 with `source="stub"`. Real crypto news deferred.
- **D-09:** `NewsEvent.published_at` validated against `Clock.now()` — future-dated items rejected as `DATA_QUALITY_VIOLATION`.
- **D-10:** `ccxt.pro` (async WebSocket) for Binance adapter. `python-binance` is explicitly NOT used.
- **D-11:** WebSocket streaming for both adapters — push-based, one event per closed bar. No REST polling for live data.
- **D-12:** All adapters accept a `Clock` constructor parameter (Phase 1 Clock ABC). Tests inject `SimulatedClock`.
- **D-13:** Data quality violations emit `SystemEvent` with `kind=SYSTEM_DATA_QUALITY_VIOLATION` (new `SystemEventKind` value) and halt agent data delivery for the affected symbol. Global kill switch NOT triggered.
- **D-14:** Quality checks: (a) stale feed — no bar within `2 × interval` of expected next bar; (b) bar gap — `bar_start_time` not `prev_start + interval`; (c) anomalous tick — OHLCV cross-field validation.

### Claude's Discretion

- Exact WebSocket reconnection/backoff strategy for adapters
- Indicator lookback window initialization (partial warmup vs. wait for full window)
- Internal buffer structure for per-symbol bar history (needed for SMA/RSI lookback)
- Whether `StubNewsAdapter` uses a fixed seed for reproducibility or random headlines

### Deferred Ideas (OUT OF SCOPE)

- Per-symbol indicator config — deferred to Phase 3
- Real crypto news source (CryptoPanic, NewsAPI) — deferred until Phase 3
- Pre-computed sentiment scoring on `NewsEvent`
- Historical bar backfill / REST fallback for backtesting
- Second crypto exchange support
</user_constraints>

---

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| DATA-01 | Ingest OHLCV bar data from at least one crypto exchange and one equities feed | ccxt.pro `watch_ohlcv()` for Binance; alpaca-py `StockDataStream.subscribe_bars()` for Alpaca |
| DATA-02 | Ingest news and sentiment feeds with validated timestamps — gate against future data | alpaca-py `NewsDataStream.subscribe_news()` + Clock-based validation; `StubNewsAdapter` for crypto |
| DATA-03 | Compute configurable technical indicators on bar data and deliver as agent inputs | talipp 2.7.0 incremental indicator engine — SMA, RSI, VWAP via `add()` per bar |
| DATA-04 | Data pipeline validates data quality: stale feeds, gaps in bar data, anomalous ticks | `DataQualityMonitor` subscribes to `BarEvent`, uses `asyncio.timeout()` for stale detection, timestamp arithmetic for gaps, field cross-checks for anomalous ticks |
</phase_requirements>

---

## Summary

Phase 2 builds on the Phase 1 event bus, clock, and settings foundations to create a fully async data pipeline. Two WebSocket adapters deliver OHLCV bars: the Binance adapter (via `ccxt.pro`) and the Alpaca adapter (via `alpaca-py`). Both emit `BarEvent`s to the bus. A subscriber indicator engine receives those events and emits `IndicatorEvent`s. A separate data quality monitor flags stale feeds, bar gaps, and anomalous ticks as `SystemEvent(kind=DATA_QUALITY_VIOLATION)`.

The critical architectural constraint is that all three components — adapters, indicator engine, and quality monitor — run concurrently in the same asyncio event loop. Each is an independent asyncio task. The indicator engine and quality monitor are pure bus subscribers; adapters do not communicate with them directly.

The indicator library decision favors **talipp 2.7.0** over pandas-ta for three reasons: it requires Python ≥ 3.8 (project uses 3.11), has zero runtime dependencies (pandas-ta requires pandas + numpy, which are not currently in the project), and is explicitly designed for incremental O(1) streaming updates via `.add()` — the same model as receiving one BarEvent at a time. pandas-ta is designed for batch DataFrame processing, making it architecturally mismatched with a streaming event bus.

**Primary recommendation:** ccxt.pro 4.5.51 + alpaca-py 0.43.4 (both already versioned in STACK.md) + talipp 2.7.0 as the indicator engine. All three need to be added as project dependencies via `uv add`.

---

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| OHLCV ingestion (Binance) | Data Adapter (BinanceAdapter) | EventBus | ccxt.pro owns the WebSocket; adapter translates to BarEvent and publishes |
| OHLCV ingestion (Alpaca) | Data Adapter (AlpacaAdapter) | EventBus | alpaca-py StockDataStream owns the WebSocket; same publish pattern |
| News ingestion (Alpaca) | Data Adapter (AlpacaNewsAdapter) | EventBus | alpaca-py NewsDataStream; publishes NewsEvent |
| Synthetic news (crypto) | Data Adapter (StubNewsAdapter) | EventBus | Generates fake NewsEvent with source="stub"; no WebSocket |
| Indicator computation | Indicator Engine | EventBus | Subscribes to BarEvent; maintains per-symbol talipp state; publishes IndicatorEvent |
| Data quality validation | DataQualityMonitor | EventBus | Subscribes to BarEvent; tracks per-symbol timing; publishes SystemEvent violations |
| Bar schema extension | Events module | — | `BarEvent` gets `interval`, `bar_start_time`, `source`; frozen Pydantic, backward-compat |
| New event types | Events module | — | `IndicatorEvent`, `NewsEvent` follow same frozen Pydantic BaseModel pattern |
| Config for indicators | Settings | — | `IndicatorSettings` nested model with `INDICATORS__*` env vars |

---

## Standard Stack

### Core (must add as project dependencies)

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| ccxt | 4.5.51 | Binance WebSocket OHLCV via ccxt.pro async API | Unified exchange interface; ccxt.pro is included in ccxt ≥ 3.0; D-10 locked |
| alpaca-py | 0.43.4 | Alpaca StockDataStream (bars) + NewsDataStream (news) | Official Alpaca Python SDK; `alpaca-trade-api` deprecated; D-07/D-11 locked |
| talipp | 2.7.0 | Incremental SMA, RSI, VWAP computation | Zero dependencies; O(1) per-bar `.add()` streaming model; Python ≥ 3.8 |

**Version verification:**
- `ccxt` 4.5.51 — confirmed via `npm view ccxt version` and `pypi.org/pypi/ccxt/json` [VERIFIED: PyPI registry + npm registry]
- `alpaca-py` 0.43.4 — confirmed via `pypi.org/pypi/alpaca-py/json` [VERIFIED: PyPI registry]
- `talipp` 2.7.0 — confirmed via `pypi.org/pypi/talipp/json`, zero dependencies from empty `requirements.txt` [VERIFIED: PyPI registry + GitHub repo]

### Supporting (already in project)

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| pydantic v2 | 2.13.3 | NewsEvent + IndicatorEvent frozen models | Always — same pattern as BarEvent |
| pydantic-settings | 2.14.0 | `IndicatorSettings` nested model | Adding `INDICATORS__*` env vars to Settings |
| structlog | 25.5.0 | Structured logging in adapters | WebSocket lifecycle events, violations |
| pytest-asyncio | 1.3.0 | Async test support | All adapter/indicator engine tests |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| talipp 2.7.0 | pandas-ta 0.4.71b0 | pandas-ta requires Python ≥ 3.12 and pulls in pandas + numpy (not in project); batch DataFrame API is wrong model for event streaming |
| talipp 2.7.0 | TA-Lib (C wrapper) | TA-Lib requires system-level C library compilation; complex installation; no advantage for 3-indicator set |
| talipp 2.7.0 | hand-rolled SMA/RSI/VWAP | VWAP is deceptively complex (daily reset semantics, cumulative sum precision); RSI requires Wilder smoothing which has precision gotchas; talipp is correct and tested |
| ccxt.pro watch_ohlcv | watch_trades + build_ohlcvc | More complex; only needed if exchange OHLCV delivery is unreliable; Binance native OHLCV WebSocket is reliable |

**Installation:**
```bash
uv add ccxt==4.5.51 alpaca-py==0.43.4 talipp==2.7.0
```

---

## Architecture Patterns

### System Architecture Diagram

```
External Feeds                  Data Layer                    Event Bus
─────────────                   ──────────                    ─────────
Binance WS ──────> BinanceAdapter ──────────────────────> BarEvent (source=binance)
                   [ccxt.pro]                                     │
Alpaca WS ───────> AlpacaAdapter ──────────────────────> BarEvent (source=alpaca)
                   [alpaca-py StockDataStream]                    │
Alpaca News WS ──> AlpacaNewsAdapter ──────────────────> NewsEvent (source=alpaca)
                   [alpaca-py NewsDataStream]                     │
Synthetic ───────> StubNewsAdapter ─────────────────────> NewsEvent (source=stub)
                   [fixed-seed random]                            │
                                                                  │
                                         ┌────────────────────────┤
                                         │                        │
                                         ▼                        ▼
                               IndicatorEngine          DataQualityMonitor
                               [@bus.subscribe(BarEvent)] [@bus.subscribe(BarEvent)]
                               [talipp SMA/RSI/VWAP]    [per-symbol timing state]
                                         │                        │
                                         ▼                        ▼
                                  IndicatorEvent           SystemEvent
                                  (agent-ready)       (DATA_QUALITY_VIOLATION)
                                         │                        │
                                         ▼                        ▼
                              ────────────────────────────────��────────────>
                                         Downstream (Phase 3 agents)
```

### Recommended Project Structure

```
src/trading_harness/
├── core/
│   └── events.py           # EXTEND: BarEvent (D-01), add IndicatorEvent, NewsEvent, DATA_QUALITY_VIOLATION
├── config/
│   └── settings.py         # EXTEND: add IndicatorSettings nested model with INDICATORS__* vars
└── data/
    ├── __init__.py         # Exists (empty "Data pipeline layer (Phase 2)" docstring)
    ├── adapters/
    │   ├── __init__.py
    │   ├── binance.py      # BinanceAdapter: ccxt.pro watch_ohlcv → BarEvent
    │   ├── alpaca.py       # AlpacaAdapter: StockDataStream → BarEvent + NewsDataStream → NewsEvent
    │   └── stub_news.py    # StubNewsAdapter: synthetic NewsEvent for crypto
    ├── indicators.py       # IndicatorEngine: @bus.subscribe(BarEvent) → talipp → IndicatorEvent
    └── quality.py          # DataQualityMonitor: @bus.subscribe(BarEvent) → staleness/gap/tick checks

tests/
└── data/
    ├── __init__.py
    ├── test_events_ext.py      # BarEvent extension, IndicatorEvent, NewsEvent construction
    ├── test_binance_adapter.py # BinanceAdapter with mock ccxt.pro exchange
    ├── test_alpaca_adapter.py  # AlpacaAdapter with mock StockDataStream + NewsDataStream
    ├── test_stub_news.py       # StubNewsAdapter deterministic output
    ├── test_indicator_engine.py # IndicatorEngine: SMA/RSI/VWAP values, warmup behavior
    └── test_quality_monitor.py  # DataQualityMonitor: stale/gap/anomalous tick scenarios
```

---

### Pattern 1: BinanceAdapter — ccxt.pro WebSocket Loop

**What:** Opens a persistent WebSocket to Binance via `ccxt.pro`, watches OHLCV bars, filters for closed bars, emits `BarEvent` for each closed bar.

**When to use:** Whenever a Binance symbol subscription is active.

**Closed-bar detection:** ccxt.pro `watch_ohlcv()` returns a cache of the most recent N bars. Each call returns the latest state. With `newUpdates=True`, only bars that changed since the last call are returned. A bar is closed when a subsequent call returns a NEW bar with a timestamp incremented by one interval. Track `_last_bar_ts: dict[str, int]` per symbol; emit only when `bar[0] > _last_bar_ts[symbol]`.

**Reconnection:** ccxt.pro applies exponential backoff reconnection automatically. [VERIFIED: official ccxt.pro manual] The outer `while True` + `try/except` loop in the adapter provides the retry container; ccxt.pro handles the actual backoff delays.

```python
# Source: ccxt.pro manual + project conventions
import ccxt.pro as ccxtpro

class BinanceAdapter:
    def __init__(self, bus: EventBus, clock: Clock, settings: Settings):
        self._bus = bus
        self._clock = clock
        self._exchange = ccxtpro.binance({
            "apiKey": settings.binance_api_key,
            "secret": settings.binance_api_secret,
            "newUpdates": True,  # return only new/changed bars since last call
        })
        self._last_bar_ts: dict[str, int] = {}  # symbol -> last emitted bar open timestamp (ms)

    async def stream_symbol(self, symbol: str, timeframe: str) -> None:
        """Persistent loop for one symbol. Reconnects automatically via ccxt.pro backoff."""
        while True:
            try:
                bars = await self._exchange.watch_ohlcv(symbol, timeframe)
                for bar in bars:
                    ts_ms, open_, high, low, close, volume = bar
                    # Emit only bars with a NEW timestamp (closed bar from last interval)
                    if ts_ms > self._last_bar_ts.get(symbol, 0):
                        self._last_bar_ts[symbol] = ts_ms
                        event = BarEvent(
                            timestamp=self._clock.now(),
                            symbol=symbol,
                            open=open_, high=high, low=low, close=close, volume=volume,
                            interval=timeframe,
                            bar_start_time=datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc),
                            source="binance",
                        )
                        await self._bus.publish(event)
            except Exception as e:
                # ccxt.pro reconnects automatically; log and allow loop to retry
                logger.warning("binance_adapter_error", symbol=symbol, exc=str(e))

    async def run(self, symbols: list[str], timeframe: str) -> None:
        tasks = [asyncio.create_task(self.stream_symbol(s, timeframe)) for s in symbols]
        try:
            await asyncio.gather(*tasks)
        finally:
            await self._exchange.close()
```

**Key caveat:** Binance's WebSocket OHLCV timestamp is the **bar open time** (not close time). [VERIFIED: ccxt/ccxt GitHub issue #21783] The `bar[0]` value is `bar_start_time`. This matches D-01's `bar_start_time` field semantics.

---

### Pattern 2: AlpacaAdapter — StockDataStream + NewsDataStream

**What:** Uses alpaca-py's `StockDataStream` for minute bar callbacks and `NewsDataStream` for news callbacks. Both streams use `_run_forever()` launched as `asyncio.create_task()` to avoid `asyncio.run()` blocking issues.

**Critical gotcha:** `StockDataStream.run()` calls `asyncio.run(self._run_forever())` internally, which creates a new event loop — it CANNOT be called from within an existing asyncio context. Instead, use `asyncio.create_task(stream._run_forever())`. [VERIFIED: alpaca-py GitHub issue #193, issue #476]

**News field mapping:** Alpaca's news stream message has `headline` (title), `symbols` (list), and `created_at` (RFC-3339). Map `symbols[0]` to `NewsEvent.symbol`, `created_at` to `published_at`. [VERIFIED: Alpaca news streaming docs]

```python
# Source: alpaca-py official SDK + community patterns (alpaca-py issues #193, #476)
from alpaca.data.live import StockDataStream, NewsDataStream
from alpaca.data.models import Bar, News

class AlpacaAdapter:
    def __init__(self, bus: EventBus, clock: Clock, settings: Settings):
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

    async def _on_bar(self, bar: Bar) -> None:
        event = BarEvent(
            timestamp=self._clock.now(),
            symbol=bar.symbol,
            open=float(bar.open), high=float(bar.high),
            low=float(bar.low), close=float(bar.close),
            volume=float(bar.volume),
            interval="1m",
            bar_start_time=bar.timestamp.replace(tzinfo=timezone.utc),
            source="alpaca",
        )
        await self._bus.publish(event)

    async def _on_news(self, news: News) -> None:
        for symbol in news.symbols:
            event = NewsEvent(
                symbol=symbol,
                headline=news.headline,
                published_at=news.created_at,  # already UTC-aware from alpaca-py
                source="alpaca",
            )
            await self._bus.publish(event)

    async def run(self, symbols: list[str]) -> None:
        self._stock_stream.subscribe_bars(self._on_bar, *symbols)
        self._news_stream.subscribe_news(self._on_news, "*")  # wildcard = all symbols
        # Use _run_forever() not run() — run() blocks by calling asyncio.run() internally
        await asyncio.gather(
            asyncio.create_task(self._stock_stream._run_forever()),
            asyncio.create_task(self._news_stream._run_forever()),
        )
```

**Note on `subscribe_news`:** The `NewsDataStream` is a separate class from `StockDataStream`. Its `subscribe_news()` method takes a handler coroutine and symbol strings (or `"*"` for all news). [VERIFIED: alpaca-py source code `alpaca/data/live/news.py`]

---

### Pattern 3: Indicator Engine — talipp Incremental Updates

**What:** Subscribes to `BarEvent`, maintains a `dict[str, IndicatorState]` keyed by `(symbol, interval)`, calls `.add()` on each talipp indicator per bar, emits `IndicatorEvent`.

**Warmup behavior (Claude's Discretion):** Return `None` for indicators that don't have enough history yet. talipp returns `None` for windowed indicators during warmup naturally (e.g., SMA(20) returns `None` for the first 19 bars). Emit `IndicatorEvent` only when all indicator values are non-None. This avoids delivering incomplete data to agents.

**VWAP reset:** VWAP is a cumulative intraday calculation. talipp's VWAP accumulates indefinitely across the lifetime of the indicator instance. For standard intraday VWAP semantics, the indicator instance for a given symbol should be reset (replaced with a new `VWAP()` instance) at the start of each trading day. [ASSUMED — talipp VWAP docs do not explicitly document daily-reset behavior; the internal `sum_price_vol` and `sum_vol` are cumulative sequences]

```python
# Source: talipp official docs + project conventions
from talipp.indicators import SMA, RSI, VWAP
from talipp.ohlcv import OHLCV

@dataclass
class SymbolIndicatorState:
    sma: SMA
    rsi: RSI
    vwap: VWAP
    last_bar_date: date | None  # for VWAP daily reset

class IndicatorEngine:
    def __init__(self, bus: EventBus, settings: IndicatorSettings):
        self._bus = bus
        self._settings = settings
        self._state: dict[tuple[str, str], SymbolIndicatorState] = {}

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

    @bus.subscribe(BarEvent)
    async def on_bar(self, event: BarEvent) -> None:
        state = self._get_or_create_state(event.symbol, event.interval)
        bar_date = event.bar_start_time.date()
        # Reset VWAP at start of new trading day
        if state.last_bar_date is not None and bar_date != state.last_bar_date:
            state.vwap = VWAP()
        state.last_bar_date = bar_date
        ohlcv = OHLCV(event.open, event.high, event.low, event.close, event.volume)
        state.sma.add(event.close)
        state.rsi.add(event.close)
        state.vwap.add(ohlcv)
        sma_val = state.sma[-1] if state.sma else None
        rsi_val = state.rsi[-1] if state.rsi else None
        vwap_val = state.vwap[-1] if state.vwap else None
        if sma_val is None or rsi_val is None or vwap_val is None:
            return  # warmup: insufficient history — do not emit partial indicators
        await self._bus.publish(IndicatorEvent(
            symbol=event.symbol,
            interval=event.interval,
            source=event.source,
            bar_start_time=event.bar_start_time,
            values={
                f"sma_{self._settings.sma_period}": sma_val,
                f"rsi_{self._settings.rsi_period}": rsi_val,
                "vwap": vwap_val,
            },
        ))
```

**Note:** `@bus.subscribe(BarEvent)` is a decorator — the engine must be instantiated before `bus.start()` is called to register the handler. See Phase 1 bus.py: `subscribe()` registers handlers at decorator time; `start()` spawns consumer tasks.

---

### Pattern 4: DataQualityMonitor — Three Check Types

**What:** Subscribes to `BarEvent`, tracks per-symbol state, emits `SystemEvent(kind=DATA_QUALITY_VIOLATION)` for stale feeds, bar gaps, and anomalous ticks. Uses `asyncio.timeout()` (Python 3.11 stdlib) for stale detection.

**Stale detection approach:** A separate `asyncio.Task` per symbol runs in a monitor loop. It resets a deadline each time a `BarEvent` arrives. If no bar arrives within `2 × interval_seconds`, it emits a stale violation. This avoids blocking the bus subscriber.

**asyncio.timeout:** Available in Python 3.11+ stdlib (project uses Python 3.11). Faster than `asyncio.wait_for()` because it does not create a new task. [VERIFIED: Python 3.11 docs + confirmed available via `hasattr(asyncio, 'timeout')` in project env]

```python
# Source: Python 3.11 asyncio docs + project conventions
import asyncio
from datetime import timedelta

class DataQualityMonitor:
    def __init__(self, bus: EventBus, clock: Clock):
        self._bus = bus
        self._clock = clock
        # Per-symbol state: last bar start time for gap detection
        self._last_bar: dict[str, BarEvent] = {}
        # Per-symbol asyncio.Event to signal bar received (for stale detection)
        self._bar_received: dict[str, asyncio.Event] = {}
        self._halted_symbols: set[str] = set()

    @bus.subscribe(BarEvent)
    async def on_bar(self, event: BarEvent) -> None:
        symbol = event.symbol
        # (a) Anomalous tick check (D-14c)
        if not self._is_valid_ohlcv(event):
            await self._emit_violation(symbol, "anomalous_tick",
                f"{symbol}: OHLCV cross-field validation failed")
            return
        # (b) Bar gap check (D-14b)
        if symbol in self._last_bar:
            prev = self._last_bar[symbol]
            interval_td = self._parse_interval(event.interval)
            expected_start = prev.bar_start_time + interval_td
            if event.bar_start_time != expected_start:
                await self._emit_violation(symbol, "bar_gap",
                    f"{symbol}: expected bar at {expected_start}, got {event.bar_start_time}")
        self._last_bar[symbol] = event
        # Signal stale monitor that a bar arrived
        if symbol in self._bar_received:
            self._bar_received[symbol].set()

    def _is_valid_ohlcv(self, e: BarEvent) -> bool:
        return (e.high >= e.low and e.high >= e.open and e.high >= e.close
                and e.low <= e.open and e.low <= e.close and e.volume >= 0)

    async def _emit_violation(self, symbol: str, check: str, message: str) -> None:
        self._halted_symbols.add(symbol)
        await self._bus.publish(SystemEvent(
            kind=SystemEventKind.DATA_QUALITY_VIOLATION,
            message=f"[{check}] {message}",
        ))

    async def _stale_monitor(self, symbol: str, interval_seconds: float) -> None:
        """Per-symbol stale feed watcher. Runs as a separate asyncio.Task."""
        deadline = 2 * interval_seconds
        event = asyncio.Event()
        self._bar_received[symbol] = event
        while True:
            event.clear()
            try:
                async with asyncio.timeout(deadline):
                    await event.wait()
            except TimeoutError:
                await self._emit_violation(symbol, "stale_feed",
                    f"{symbol}: no bar received within {deadline}s (2x interval)")
```

---

### Anti-Patterns to Avoid

- **Calling `asyncio.run()` on `StockDataStream.run()` from within an async context:** This raises `RuntimeError: asyncio.run() cannot be called from a running event loop`. Use `asyncio.create_task(stream._run_forever())`. [VERIFIED: alpaca-py GitHub issue #193]
- **Calling `datetime.now()` without clock injection:** Violates Phase 1 rule — all time access through injected `Clock`.
- **Using `bus.subscribe()` after `bus.start()`:** Decorators register handlers at import/class-definition time. `start()` reads the subscriber registry and spawns consumer tasks. Registering after `start()` creates an unlistened queue. [VERIFIED: Phase 1 bus.py source code]
- **Not awaiting `exchange.close()`:** ccxt.pro maintains persistent WebSocket connections. Forgetting `await exchange.close()` leaks file descriptors and connection state.
- **Using `asyncio.wait_for()` with a coroutine that blocks indefinitely:** Prefer `asyncio.timeout()` context manager (Python 3.11) — it is faster and does not create a new task.
- **Emitting indicators during warmup period:** talipp returns `None` for windowed indicators before the window fills. Emit `IndicatorEvent` only when all values are non-None.

---

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| RSI computation | Custom Wilder-smoothed EMA logic | `talipp.RSI` | RSI uses Wilder smoothing (not standard EMA); the first-value seed and subsequent alpha differ from standard EMA — easy to get wrong, hard to detect |
| VWAP accumulation | Custom cumulative sum | `talipp.VWAP` | VWAP requires precision in cumulative price×volume sums; off-by-one in reset window causes silent drift |
| WebSocket reconnection (Binance) | Custom backoff/retry logic | ccxt.pro built-in reconnection | ccxt.pro applies exponential backoff automatically on disconnect/timeout [VERIFIED: ccxt.pro manual] |
| Exchange authentication | Custom auth headers | ccxt.pro and alpaca-py clients | Both libraries handle API key signing, nonce generation, and rate limiting |
| Binance bar timestamp parsing | Custom ms-to-datetime | `datetime.fromtimestamp(ts_ms/1000, tz=timezone.utc)` | Binance returns millisecond epoch; direct stdlib conversion is correct and simple |

**Key insight:** The indicator edge cases (RSI seeding, VWAP daily reset boundary, SMA over/underflow at window boundaries) are exactly the class of bugs that silently produce wrong values. talipp has these tested. Hand-rolled code will appear to work in testing and fail subtly in production.

---

## Common Pitfalls

### Pitfall 1: ccxt.pro watch_ohlcv Returns In-Progress Bar

**What goes wrong:** `watch_ohlcv()` returns the current (incomplete) bar as well as the last closed bar. If you emit a `BarEvent` for every entry in the returned list, agents receive partial bars.

**Why it happens:** Exchanges update the in-progress bar continuously as trades arrive. ccxt.pro caches and returns the full buffer including the incomplete current candle.

**How to avoid:** Track `_last_bar_ts[symbol]` — only emit when the bar timestamp is strictly newer than the last emitted timestamp. With `newUpdates=True`, the list shrinks to just changed bars, but the in-progress bar is still present if it changed.

**Warning signs:** Indicator values oscillating within a single minute; BarEvent volume increasing between two events with the same `bar_start_time`.

---

### Pitfall 2: AlpacaAdapter asyncio.run() Conflict

**What goes wrong:** Calling `stock_stream.run()` inside an `async def` raises `RuntimeError: asyncio.run() cannot be called from a running event loop`.

**Why it happens:** `StockDataStream.run()` internally calls `asyncio.run(self._run_forever())`. If you're already in an async context (which you are — the harness runs in asyncio), this creates a nested event loop conflict.

**How to avoid:** Use `asyncio.create_task(stream._run_forever())` instead of `stream.run()`. [VERIFIED: alpaca-py GitHub issue #193]

**Warning signs:** `RuntimeError: asyncio.run() cannot be called from a running event loop` on startup.

---

### Pitfall 3: Binance Timestamp is Bar Open Time, Not Close Time

**What goes wrong:** Downstream logic assumes `bar_start_time` is the bar close time, leading to off-by-one-interval errors in bar gap detection and agent reasoning.

**Why it happens:** Binance reports the bar open timestamp (e.g., 10:00:00 for a 1m bar that closes at 10:01:00). Some exchanges report close time; this creates confusion when working across exchanges. [VERIFIED: ccxt GitHub issue #21783]

**How to avoid:** Always document and treat `bar_start_time` as the bar OPEN time (which is what D-01 specifies). Bar close time = `bar_start_time + interval_duration`.

**Warning signs:** Bar gap detector falsely reports gaps that are exactly 1 interval in size.

---

### Pitfall 4: VWAP Not Resetting at Day Boundary

**What goes wrong:** VWAP accumulates indefinitely. A multi-day VWAP is not the same as the standard intraday VWAP that traders use. Agent reasoning based on a 3-day cumulative VWAP will be wrong.

**Why it happens:** talipp's `VWAP` object is stateful and accumulates from initialization. It does not auto-detect day boundaries.

**How to avoid:** Check `bar_start_time.date() != last_bar_date` in the indicator engine before calling `.add()`. If the date changed, create a new `VWAP()` instance and replace the old one. [ASSUMED — talipp VWAP daily reset must be implemented in the engine, not in the library]

**Warning signs:** VWAP values that keep declining over days rather than resetting each morning.

---

### Pitfall 5: IndicatorEngine Registers Decorator After bus.start()

**What goes wrong:** If `IndicatorEngine` is instantiated (and the `@bus.subscribe` decorator fires) after `bus.start()` has been called, the consumer task is never spawned for the new subscription queue.

**Why it happens:** Phase 1 bus.py `start()` iterates `_subscribers` at that moment and spawns tasks. Decorators that fire after this point add to `_subscribers` but no consumer task drains the queue.

**How to avoid:** Instantiate all subscribers (IndicatorEngine, DataQualityMonitor) before calling `await bus.start()`.

**Warning signs:** Indicators never emit despite bars flowing on the bus; `IndicatorEvent` subscriber queue grows but never drains.

---

### Pitfall 6: News Future-Date Gating Requires Clock.now() Not datetime.now()

**What goes wrong:** Using `datetime.now(tz=timezone.utc)` directly instead of `clock.now()` makes the future-date validation non-testable and violates the Phase 1 Clock rule.

**Why it happens:** It's tempting to call `datetime.now()` directly for a "simple" comparison.

**How to avoid:** Inject `Clock` into all adapters (D-12 locked). In `AlpacaNewsAdapter._on_news()`, compare `news.created_at > self._clock.now()`. [VERIFIED: CONTEXT.md D-09, D-12]

**Warning signs:** Tests for future-date rejection require real `asyncio.sleep()` to advance time.

---

## Code Examples

### ccxt.pro Initialization and watch_ohlcv Loop

```python
# Source: ccxt.pro manual [VERIFIED: github.com/ccxt/ccxt/wiki/ccxt.pro.manual]
import ccxt.pro as ccxtpro

exchange = ccxtpro.binance({
    "apiKey": "...",
    "secret": "...",
    "newUpdates": True,  # return only bars that changed since last call
})

# Single symbol loop — reconnection handled automatically by ccxt.pro
while True:
    try:
        bars = await exchange.watch_ohlcv("BTC/USDT", "1m")
        # bars is list of [ts_ms, open, high, low, close, volume]
        for bar in bars:
            print(bar)
    except Exception as e:
        print("error:", e)
        # ccxt.pro reconnects on next iteration automatically

# Multiple symbols via separate tasks
tasks = [
    asyncio.create_task(watch_symbol(exchange, "BTC/USDT", "1m")),
    asyncio.create_task(watch_symbol(exchange, "ETH/USDT", "1m")),
]
await asyncio.gather(*tasks)
await exchange.close()
```

### talipp Incremental Add Pattern

```python
# Source: talipp official docs [VERIFIED: nardew.github.io/talipp]
from talipp.indicators import SMA, RSI, VWAP
from talipp.ohlcv import OHLCV

sma = SMA(20)       # period=20, no input_values yet
rsi = RSI(14)
vwap = VWAP()

# Per bar:
sma.add(close_price)                      # O(1) incremental update
rsi.add(close_price)
vwap.add(OHLCV(open, high, low, close, volume))

# Access latest value:
latest_sma = sma[-1]   # None if fewer than 20 bars seen
latest_rsi = rsi[-1]   # None if fewer than 14+1 bars seen (RSI needs 15 to seed)
latest_vwap = vwap[-1] # available from first bar

# update() — correct the last value (useful for in-progress bar updates):
sma.update(new_close)   # replaces last value, keeps same count
```

### alpaca-py NewsDataStream Pattern

```python
# Source: alpaca-py source code alpaca/data/live/news.py [VERIFIED: GitHub]
from alpaca.data.live import NewsDataStream

news_stream = NewsDataStream(api_key="...", secret_key="...")

async def on_news(news):
    # news.headline, news.symbols (list), news.created_at (UTC-aware datetime)
    print(news.headline, news.symbols, news.created_at)

news_stream.subscribe_news(on_news, "*")  # "*" = all symbols
# Use _run_forever() inside asyncio context, NOT .run()
await news_stream._run_forever()
```

### asyncio.timeout for Stale Feed Detection

```python
# Source: Python 3.11 stdlib docs [VERIFIED: confirmed asyncio.timeout available in project env]
import asyncio

bar_event = asyncio.Event()
deadline_seconds = 120  # 2x 60s interval

while True:
    bar_event.clear()
    try:
        async with asyncio.timeout(deadline_seconds):
            await bar_event.wait()
        # bar arrived in time — reset and wait again
    except TimeoutError:
        # no bar within 2x interval — emit DATA_QUALITY_VIOLATION
        await bus.publish(SystemEvent(kind=SystemEventKind.DATA_QUALITY_VIOLATION, ...))
```

### Settings Extension Pattern (IndicatorSettings)

```python
# Source: existing settings.py pattern from Phase 1 [VERIFIED: src/trading_harness/config/settings.py]
class IndicatorSettings(BaseSettings):
    """Override via INDICATORS__SMA_PERIOD=20, INDICATORS__RSI_PERIOD=14"""
    model_config = SettingsConfigDict(extra="ignore")
    sma_period: int = Field(default=20, gt=0)
    rsi_period: int = Field(default=14, gt=0)

class Settings(BaseSettings):
    ...
    indicators: IndicatorSettings = Field(default_factory=IndicatorSettings)
    # Also add data source config:
    binance_symbols: list[str] = Field(default=["BTC/USDT"])
    binance_timeframe: str = Field(default="1m")
    alpaca_symbols: list[str] = Field(default=["AAPL", "SPY"])
```

---

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| ccxt.pro was a separate paid package | ccxt.pro is included in `ccxt` ≥ 3.0 | ~2022 | Import as `import ccxt.pro as ccxtpro`; no separate install |
| `alpaca-trade-api` Python SDK | `alpaca-py` official SDK | 2022 | `alpaca-trade-api` is deprecated; `alpaca-py` is the current choice |
| pandas-ta required Python ≥ 3.10 | pandas-ta 0.4.71b0 requires Python ≥ 3.12 | Recent | Project uses Python 3.11; pandas-ta is now incompatible without constraint override |
| TA-Lib required C library compilation | TA-Lib C binding still requires compilation | Ongoing | Installation complexity unchanged; not recommended unless 200+ indicators needed |

**Deprecated/outdated:**
- `alpaca-trade-api`: Deprecated by Alpaca. Use `alpaca-py` instead.
- `ccxt.pro` as separate package: Merged into `ccxt` >= 3.0. Import path is `ccxt.pro`.
- `asyncio.wait_for()` for simple timeouts: Superseded by `asyncio.timeout()` context manager in Python 3.11+ (faster, cleaner API).

---

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | talipp's VWAP does not auto-reset at day boundaries; must be manually reset in IndicatorEngine | Patterns 3, Pitfall 4 | If talipp VWAP does auto-reset, the daily-reset logic in IndicatorEngine is redundant (harmless) |
| A2 | `StockDataStream.subscribe_bars()` delivers minute bars (1m interval equivalent) from Alpaca | Pattern 2 | If Alpaca's bar subscription is configurable to other intervals, the hardcoded `interval="1m"` in the adapter would be wrong — needs settings-driven config |
| A3 | `news.created_at` in alpaca-py's News model is a UTC-aware datetime (not a raw string) | Pattern 2 | If it's a naive datetime or string, explicit parsing with `timezone.utc` would be needed |
| A4 | `StubNewsAdapter` with a fixed random seed produces deterministic output (recommended for tests) | Claude's Discretion | If non-deterministic, test assertions on NewsEvent content would be flaky |

**If this table is empty:** All claims in this research were verified or cited — no user confirmation needed. *It is not empty; A1–A4 need verification during implementation.*

---

## Open Questions

1. **Bar interval granularity for Alpaca equities**
   - What we know: `subscribe_bars()` delivers bars; alpaca-py docs mention "minute-level bar data" for `subscribe_bars()` [VERIFIED: StockDataStream API reference]
   - What's unclear: Whether Alpaca supports multiple timeframes (5m, 1h) via `subscribe_bars()` or only 1-minute bars
   - Recommendation: Treat Alpaca bars as 1m in Phase 2 settings. If multi-timeframe is needed, it's a Phase 3 extension.

2. **VWAP daily-reset boundary for 24/7 crypto**
   - What we know: VWAP traditionally resets at market open. Equities have a defined open (9:30 ET). Crypto trades 24/7.
   - What's unclear: What is the "day" for crypto VWAP? UTC midnight? Eastern midnight?
   - Recommendation (Claude's Discretion): Reset at UTC midnight for all symbols for consistency. Document this in code.

3. **Alpaca news symbols field vs. symbol field**
   - What we know: Alpaca news messages carry a `symbols` array (list of tickers). [VERIFIED: Alpaca news streaming docs]
   - What's unclear: Can a single news item mention many symbols? How to map to `NewsEvent.symbol: str` (singular)?
   - Recommendation: Emit one `NewsEvent` per symbol in `news.symbols`. If the list is empty, emit with `symbol="*"` as a wildcard.

---

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Python 3.11 | All components | ✓ | 3.11.14 | — |
| ccxt 4.5.51 | BinanceAdapter | ✗ | not installed | Install via `uv add ccxt==4.5.51` |
| alpaca-py 0.43.4 | AlpacaAdapter | ✗ | not installed | Install via `uv add alpaca-py==0.43.4` |
| talipp 2.7.0 | IndicatorEngine | ✗ | not installed | Install via `uv add talipp==2.7.0` |
| numpy | talipp | ✗ | not installed | Not needed — talipp has zero dependencies |
| pytest-asyncio 1.3.0 | All async tests | ✓ | 1.3.0 | — |
| asyncio.timeout | DataQualityMonitor | ✓ | stdlib Python 3.11 | — |
| Binance API credentials | BinanceAdapter (live) | ✓ (placeholders in .env) | — | Tests use mock exchange |
| Alpaca API credentials | AlpacaAdapter (live) | partial (Optional in Settings) | — | Tests use mock stream; Settings must be extended to require these |

**Missing dependencies with no fallback:**
- `ccxt`, `alpaca-py`, `talipp` are not yet installed. Wave 0 plan must include `uv add ccxt==4.5.51 alpaca-py==0.43.4 talipp==2.7.0`.

**Missing dependencies with fallback:**
- Alpaca API key/secret: currently `Optional[str]=None` in Settings. Tests will mock the stream; live mode will require these to be present and Settings extended to require them (or guarded at adapter construction time).

---

## Validation Architecture

### Test Framework

| Property | Value |
|----------|-------|
| Framework | pytest 9.0.3 + pytest-asyncio 1.3.0 |
| Config file | `pyproject.toml` (`asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope = "function"`) |
| Quick run command | `uv run pytest tests/data/ -q --tb=short` |
| Full suite command | `uv run pytest tests/ -q` |

### Phase Requirements → Test Map

| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| DATA-01 | BinanceAdapter emits BarEvent with correct fields from mock ccxt.pro response | unit | `uv run pytest tests/data/test_binance_adapter.py -x` | ❌ Wave 0 |
| DATA-01 | AlpacaAdapter emits BarEvent from mock StockDataStream callback | unit | `uv run pytest tests/data/test_alpaca_adapter.py -x` | ❌ Wave 0 |
| DATA-01 | BarEvent has interval, bar_start_time, source fields (schema extension) | unit | `uv run pytest tests/data/test_events_ext.py -x` | ❌ Wave 0 |
| DATA-02 | AlpacaNewsAdapter emits NewsEvent with correct fields | unit | `uv run pytest tests/data/test_alpaca_adapter.py::test_news_event -x` | ❌ Wave 0 |
| DATA-02 | Future-dated news item is rejected and DATA_QUALITY_VIOLATION emitted | unit | `uv run pytest tests/data/test_alpaca_adapter.py::test_future_news_rejected -x` | ❌ Wave 0 |
| DATA-02 | StubNewsAdapter emits NewsEvent with source="stub" | unit | `uv run pytest tests/data/test_stub_news.py -x` | ❌ Wave 0 |
| DATA-03 | IndicatorEngine emits IndicatorEvent with sma_N, rsi_N, vwap keys after warmup | unit | `uv run pytest tests/data/test_indicator_engine.py::test_indicator_values_after_warmup -x` | ❌ Wave 0 |
| DATA-03 | IndicatorEngine does NOT emit during warmup period | unit | `uv run pytest tests/data/test_indicator_engine.py::test_no_emit_during_warmup -x` | ❌ Wave 0 |
| DATA-04 | DataQualityMonitor emits violation on anomalous tick (high < low) | unit | `uv run pytest tests/data/test_quality_monitor.py::test_anomalous_tick -x` | ❌ Wave 0 |
| DATA-04 | DataQualityMonitor emits violation on bar gap | unit | `uv run pytest tests/data/test_quality_monitor.py::test_bar_gap -x` | ❌ Wave 0 |
| DATA-04 | DataQualityMonitor emits violation on stale feed (SimulatedClock + timeout) | unit | `uv run pytest tests/data/test_quality_monitor.py::test_stale_feed -x` | ❌ Wave 0 |

**Test design note — SimulatedClock for stale detection:** The stale monitor uses `asyncio.timeout()` with real wall-clock duration. In tests, substitute a `SimulatedClock` and control the timeout trigger by overriding the stale detection timer with an `asyncio.Event` that tests set directly (rather than waiting real seconds). Pattern: inject `_bar_received` event into the monitor and trigger/suppress it in test code.

### Sampling Rate

- **Per task commit:** `uv run pytest tests/data/ -q --tb=short`
- **Per wave merge:** `uv run pytest tests/ -q`
- **Phase gate:** Full suite green before `/gsd-verify-work`

### Wave 0 Gaps

- [ ] `tests/data/__init__.py` — test package
- [ ] `tests/data/test_events_ext.py` — covers DATA-01 schema extension
- [ ] `tests/data/test_binance_adapter.py` — covers DATA-01 Binance
- [ ] `tests/data/test_alpaca_adapter.py` — covers DATA-01 + DATA-02
- [ ] `tests/data/test_stub_news.py` — covers DATA-02 stub
- [ ] `tests/data/test_indicator_engine.py` — covers DATA-03
- [ ] `tests/data/test_quality_monitor.py` — covers DATA-04
- [ ] `uv add ccxt==4.5.51 alpaca-py==0.43.4 talipp==2.7.0` — install missing dependencies

---

## Security Domain

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no | API key auth handled by ccxt + alpaca-py SDK internals |
| V3 Session Management | no | WebSocket session lifecycle managed by SDK |
| V4 Access Control | no | No user-facing access control in data pipeline |
| V5 Input Validation | yes | BarEvent OHLCV field cross-validation (D-14c); NewsEvent future-date gating (D-09); Pydantic field validators on all new event models |
| V6 Cryptography | no | API key signing handled by ccxt and alpaca-py — never hand-rolled |

### Known Threat Patterns for Data Pipeline Stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Future-data leakage via news timestamp | Tampering | Clock.now() comparison in adapter; reject if published_at > clock.now() (D-09) |
| API key in logs | Information Disclosure | Never log Settings fields; structlog event names don't include key values |
| Anomalous tick injection (spoofed bar data) | Tampering | OHLCV cross-field validation in DataQualityMonitor (D-14c) |
| Alpaca API key exposure in exception trace | Information Disclosure | Catch exceptions from alpaca-py at adapter boundary; re-raise with sanitized message |

**Note:** API keys are loaded via `settings.alpaca_api_key` / `settings.alpaca_api_secret`. These will need to be added as required fields in Settings when the Alpaca adapter is wired for live use (currently `Optional[str]=None`). Phase 2 plan should extend Settings to require them (or guard at adapter construction time and skip Alpaca in test/paper modes).

---

## Project Constraints (from CLAUDE.md)

| Constraint | Source | Impact on Phase 2 |
|------------|--------|-------------------|
| Python only | CLAUDE.md | Confirmed; all libraries (ccxt, alpaca-py, talipp) are pure Python |
| `alpaca-trade-api` is deprecated — do not use | CLAUDE.md | Use `alpaca-py` (already in STACK.md, 0.43.4 confirmed) |
| `backtrader` is unmaintained — do not use | CLAUDE.md | N/A for data pipeline |
| LangGraph required for orchestration (not relevant yet) | CLAUDE.md | N/A for Phase 2 |
| API keys never in source code or plain env vars | CLAUDE.md | Alpaca keys go in Settings via `.env`; tests use `mock_env` fixture |
| Kill switch is a prerequisite for live exchange connection | CLAUDE.md | Phase 2 adapters are live-data readers only (no order submission); kill switch already built in Phase 1 |
| Risk engine is pure Python — never LLM-gated | CLAUDE.md | N/A for data pipeline |
| Use `uv` as package manager | CLAUDE.md | All installs via `uv add` |

---

## Sources

### Primary (HIGH confidence)

- [ccxt.pro manual (GitHub wiki)](https://github.com/ccxt/ccxt/wiki/ccxt.pro.manual/986efa88a55b860d6fb966b299ab317fce0997bc) — watch_ohlcv API, newUpdates mode, reconnection, asyncio patterns
- [PyPI: ccxt 4.5.51](https://pypi.org/pypi/ccxt/json) — version confirmed
- [PyPI: alpaca-py 0.43.4](https://pypi.org/pypi/alpaca-py/json) — version confirmed
- [PyPI: talipp 2.7.0](https://pypi.org/project/talipp/) — version, zero dependencies confirmed
- [talipp GitHub requirements.txt](https://github.com/nardew/talipp/blob/main/requirements.txt) — confirmed empty (zero dependencies)
- [talipp VWAP docs](https://nardew.github.io/talipp/2.4.0/reference/talipp/indicators/VWAP/) — input type OHLCV, add() API
- [talipp indicator operations](https://nardew.github.io/talipp/2.4.0/indicator-operations/) — add(), update(), remove(), purge_oldest()
- [alpaca-py NewsDataStream source](https://github.com/alpacahq/alpaca-py/blob/master/alpaca/data/live/news.py) — subscribe_news() signature
- [Alpaca news streaming docs](https://docs.alpaca.markets/docs/streaming-real-time-news) — endpoint, message fields
- [StockDataStream API reference](https://alpaca.markets/sdks/python/api_reference/data/stock/live.html) — subscribe_bars() signature, run() vs _run_forever()
- Phase 1 source code: `src/trading_harness/core/bus.py`, `clock.py`, `events.py`, `config/settings.py` — confirmed patterns
- Python 3.11 `asyncio.timeout` — confirmed available via `hasattr(asyncio, 'timeout')` in project env

### Secondary (MEDIUM confidence)

- [ccxt GitHub issue #21783](https://github.com/ccxt/ccxt/issues/21783) — Binance bar timestamp is open time, not close time
- [alpaca-py GitHub issue #193](https://github.com/alpacahq/alpaca-py/issues/193) — asyncio.run() conflict with StockDataStream.run()
- [alpaca-py GitHub issue #476](https://github.com/alpacahq/alpaca-py/issues/476) — concurrent streams pattern using _run_forever()
- [Alpaca streaming market data docs](https://docs.alpaca.markets/docs/streaming-market-data) — authentication, subscription format

### Tertiary (LOW confidence)

- Community patterns for `asyncio.create_task(stream._run_forever())` — from alpaca-py community forum, not official docs

---

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — all three libraries verified on PyPI registry; ccxt.pro API verified against official wiki
- Architecture: HIGH — based on Phase 1 source code (read directly) + official SDK APIs
- Pitfalls: MEDIUM — ccxt timestamp issue verified via GitHub issues; alpaca asyncio.run conflict verified via GitHub; VWAP reset is ASSUMED
- Testing approach: HIGH — based on existing Phase 1 pytest-asyncio patterns and asyncio mock primitives

**Research date:** 2026-05-02
**Valid until:** 2026-06-02 (30 days — ccxt and alpaca-py release frequently; re-verify versions before install)

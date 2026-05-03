---
phase: 02-data-pipeline
reviewed: 2026-05-02T00:00:00Z
depth: standard
files_reviewed: 18
files_reviewed_list:
  - src/trading_harness/core/events.py
  - src/trading_harness/config/settings.py
  - src/trading_harness/data/__init__.py
  - src/trading_harness/data/adapters/__init__.py
  - src/trading_harness/data/adapters/binance.py
  - src/trading_harness/data/adapters/alpaca.py
  - src/trading_harness/data/adapters/stub_news.py
  - src/trading_harness/data/indicators.py
  - src/trading_harness/data/quality.py
  - src/trading_harness/data/pipeline.py
  - tests/data/test_events_ext.py
  - tests/data/test_binance_adapter.py
  - tests/data/test_alpaca_adapter.py
  - tests/data/test_stub_news.py
  - tests/data/test_indicator_engine.py
  - tests/data/test_quality_monitor.py
  - tests/data/test_pipeline_integration.py
  - tests/conftest.py
findings:
  critical: 4
  warning: 6
  info: 3
  total: 13
status: issues_found
---

# Phase 02: Code Review Report

**Reviewed:** 2026-05-02T00:00:00Z
**Depth:** standard
**Files Reviewed:** 18
**Status:** issues_found

## Summary

The Phase 2 data pipeline is largely well-structured: the event hierarchy is clean Pydantic v2, the Binance adapter correctly handles deduplication and reconnection, and the indicator engine properly suppresses output during talipp warmup. The test suite is thorough for the happy paths.

Four critical defects were found, all involving either behavioral incorrectness or security. The most severe is that `DataQualityMonitor._stale_monitor` — one of the three D-14 required data-quality checks — is never launched in production code, making stale-feed detection a dead code path. A second critical issue is that `IndicatorEngine` has no awareness of the quality monitor's halt state and will continue feeding anomalous OHLCV data into talipp indicators and emitting `IndicatorEvent`s for halted symbols. The remaining two criticals are a `TypeError` crash risk in `AlpacaAdapter._on_news` when Alpaca returns a timezone-naive `created_at`, and silent suppression of non-missing `ValidationError` types in `settings.py` that can mask misconfigured values at startup.

---

## Critical Issues

### CR-01: Stale-feed detection is never started in production — D-14 check is dead code

**File:** `src/trading_harness/data/quality.py:122` and `src/trading_harness/data/pipeline.py:59`

**Issue:** `DataQualityMonitor._stale_monitor()` implements the stale-feed check (D-14a), but it is never launched anywhere in production code. `DataQualityMonitor.__init__` does not start it, `DataPipeline.start()` does not call it, and no other source file references it. The method only appears in the test suite, where tests call it directly with trivially short deadlines. In a live deployment, a dead Binance or Alpaca WebSocket feed will never trigger a `DATA_QUALITY_VIOLATION` event — the harness silently starves agents of data.

The `DataQualityMonitor` docstring lists stale-feed as check `(c)` and `DataPipeline`'s docstring lists it as a composed component, giving a false assurance that the check is active.

**Fix:** Launch a `_stale_monitor` task per symbol inside `DataQualityMonitor` (or `DataPipeline.start()`) once the adapter is running. The natural place is in `DataPipeline.start()` after the adapter tasks are created, using the adapter's configured timeframe to derive `interval_seconds`:

```python
# In DataPipeline.start(), after creating binance adapter task:
if binance_symbols:
    interval_seconds = _parse_interval(binance_timeframe).total_seconds()
    for symbol in binance_symbols:
        self._adapter_tasks.append(
            asyncio.create_task(
                self.quality_monitor._stale_monitor(symbol, interval_seconds),
                name=f"stale_monitor_{symbol}",
            )
        )
```

The `_stale_monitor` method should also be made public (`start_stale_monitor`) to signal it is part of the intended interface.

---

### CR-02: `IndicatorEngine` feeds anomalous bars into talipp and emits corrupted `IndicatorEvent`s for halted symbols

**File:** `src/trading_harness/data/indicators.py:75` and `src/trading_harness/data/pipeline.py:47-48`

**Issue:** Both `IndicatorEngine` and `DataQualityMonitor` subscribe to `BarEvent`. In `DataPipeline.__init__`, `IndicatorEngine` is subscribed first (line 47), then `DataQualityMonitor` (line 48). The `EventBus` dispatches to both subscribers independently via separate queues; there is no ordering guarantee between them and no feedback mechanism. Critically, `IndicatorEngine._on_bar` has no awareness of `DataQualityMonitor.halted_symbols` and no validity check.

Consequence: when a symbol emits an anomalous tick (e.g., `high < low`), the `IndicatorEngine` still calls `sma.add()`, `rsi.add()`, and `vwap.add()` with the corrupted OHLCV data. After warmup, it then emits an `IndicatorEvent` with values corrupted by the bad bar. The downstream agent receives a signal derived from bad data. `DataQualityMonitor` halts the symbol, but `IndicatorEvent`s with bad values have already been (or will continue to be) published.

The test `test_end_to_end_anomalous_bar_triggers_quality_violation_only` asserts `len(indicators) == 0` only because warmup has not completed on a single bar — not because the quality gate actually blocks indicator emission.

**Fix:** `IndicatorEngine._on_bar` must check the quality monitor's halt state before processing. The cleanest approach is dependency injection:

```python
class IndicatorEngine:
    def __init__(self, bus: EventBus, settings: IndicatorSettings,
                 quality_monitor=None) -> None:
        self._quality_monitor = quality_monitor
        ...

    async def _on_bar(self, event: BarEvent) -> None:
        if self._quality_monitor and event.symbol in self._quality_monitor.halted_symbols:
            return
        ...
```

Then in `DataPipeline.__init__`:

```python
self.quality_monitor = DataQualityMonitor(bus=bus, clock=clock)
self.indicator_engine = IndicatorEngine(
    bus=bus, settings=settings.indicators, quality_monitor=self.quality_monitor
)
```

Note that `DataQualityMonitor` must be constructed first in this approach.

---

### CR-03: `TypeError` crash when `news.created_at` is timezone-naive in `AlpacaAdapter._on_news`

**File:** `src/trading_harness/data/adapters/alpaca.py:80`

**Issue:** The future-news gate compares `news.created_at > self._clock.now()`. `self._clock.now()` always returns a UTC-aware `datetime` (enforced by `Clock` contract). If the Alpaca SDK returns a timezone-naive `created_at` (which can happen with older SDK versions or certain news endpoints), Python raises `TypeError: can't compare offset-naive and offset-aware datetimes`. This exception is unhandled in `_on_news`, crashing the callback and leaving the news stream broken.

The `_on_bar` method already handles the naive-datetime case for bar timestamps (lines 56-58) but `_on_news` does not apply the same coercion.

**Fix:** Apply the same naive-to-UTC coercion used in `_on_bar`:

```python
async def _on_news(self, news) -> None:
    created_at = news.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    if created_at > self._clock.now():
        ...
    # use created_at (not news.created_at) in the NewsEvent below
    for symbol in news.symbols:
        event = NewsEvent(
            symbol=symbol,
            headline=news.headline,
            published_at=created_at,
            source="alpaca",
        )
```

---

### CR-04: Non-`missing` `ValidationError` types are silently swallowed in `load_settings()`

**File:** `src/trading_harness/config/settings.py:133-145`

**Issue:** The `ValidationError` handler in `load_settings()` filters errors with `if e["type"] == "missing"`. This means any validation failure that is not a missing-field error (e.g., `RISK__MAX_DRAWDOWN_PCT=2.0` — exceeds `le=1.0`; `LOG_LEVEL=INVALID`; type coercion failures) will produce an empty `missing` list, and the error message printed to stderr will read:

```
[trading_harness] Startup failed — missing required settings:

Set these in your .env file or as environment variables.
```

The actual cause — a value constraint violation — is completely hidden. The operator gets no actionable information and may waste significant time debugging. The `SystemExit(1)` is still raised (correct), but the diagnostic output is misleading.

**Fix:** Include all error types in the diagnostic, not just `missing` ones:

```python
except ValidationError as exc:
    lines = ["[trading_harness] Startup failed — settings validation error:"]
    for e in exc.errors():
        loc = ".".join(str(p) for p in e.get("loc", []))
        lines.append(f"  - {loc}: {e['msg']} (type={e['type']})")
    lines += ["", "Check your .env file. See .env.example for the full list."]
    print("\n".join(lines), file=sys.stderr)
    raise SystemExit(1) from exc
```

Note: Pydantic v2 error dicts for value errors include the input value in `e["input"]`, which could expose a secret. If any secret fields have value constraints, those `input` values must be redacted. Since current secret fields (`binance_api_key`, `binance_api_secret`, `alpaca_api_key`, `alpaca_api_secret`) are plain `str` with no constraints, the current risk is low — but the fix should omit `e["input"]` from the output entirely.

---

## Warnings

### WR-01: `halted_symbols` property returns mutable internal `set` — callers can corrupt monitor state

**File:** `src/trading_harness/data/quality.py:62-64`

**Issue:** The `halted_symbols` property returns `self._halted_symbols` directly — the live internal `set`. Any caller that does `monitor.halted_symbols.discard("BTC/USDT")` (accidentally or maliciously) will silently un-halt a symbol, breaking the D-13 guarantee that halted symbols remain halted.

**Fix:** Return a `frozenset` copy:

```python
@property
def halted_symbols(self) -> frozenset[str]:
    return frozenset(self._halted_symbols)
```

---

### WR-02: `DataQualityMonitor` bar-gap check halts the symbol but continues updating `_last_bar` — subsequent valid bars will still gap-check against a gapped predecessor

**File:** `src/trading_harness/data/quality.py:80-95`

**Issue:** When a bar gap is detected (lines 84-92), `_emit_violation` is called (halting the symbol), but execution falls through to line 95: `self._last_bar[symbol] = event`. This is correct behavior for tracking — a single gap should not prevent detection of further gaps. However, the symbol is now in `halted_symbols` permanently (no recovery mechanism exists). Any subsequent valid bar for this symbol will also emit a `DATA_QUALITY_VIOLATION` via `_emit_violation`, adding redundant halt events to the bus for an already-halted symbol.

This is a quality issue rather than incorrect behavior, but the noise of repeated violation events for an already-halted symbol could mask genuinely new violations in monitoring dashboards.

**Fix:** Guard `_emit_violation` calls with an already-halted check to suppress redundant events:

```python
async def _emit_violation(self, symbol: str, check: str, message: str) -> None:
    already_halted = symbol in self._halted_symbols
    self._halted_symbols.add(symbol)
    if already_halted:
        logger.debug("data_quality_violation_suppressed_already_halted",
                     symbol=symbol, check=check)
        return
    logger.warning("data_quality_violation", symbol=symbol, check=check, message=message)
    await self._bus.publish(SystemEvent(...))
```

---

### WR-03: `AlpacaAdapter` uses `_run_forever()` — a private, unstable internal API

**File:** `src/trading_harness/data/adapters/alpaca.py:113-114`

**Issue:** Lines 113-114 call `self._stock_stream._run_forever()` and `self._news_stream._run_forever()`. The leading underscore is a Python convention for private/internal APIs. The `alpaca-py` library does not document `_run_forever()` as a public interface. A patch release of `alpaca-py` can rename or remove this method, causing an `AttributeError` at runtime with no static warning.

The comment references GitHub issues #193 and #476 as justification — these issues confirm the problem but not the long-term stability of this workaround.

**Fix:** Either vendor-pin with a strict equality constraint (`alpaca-py==0.43.4` already in `pyproject.toml` — confirm this is enforced in the lockfile) and add a runtime guard:

```python
if not hasattr(self._stock_stream, "_run_forever"):
    raise RuntimeError(
        "alpaca-py does not expose _run_forever(); upgrade may have broken Pitfall 2 workaround. "
        "Check alpaca-py changelog and update AlpacaAdapter.run()."
    )
```

Alternatively, contribute a public `run_async()` method upstream or wrap the stream with a `threading.Thread` to avoid the event loop conflict entirely.

---

### WR-04: `BinanceAdapter.run()` silently drops all symbols if `symbols` list is empty

**File:** `src/trading_harness/data/adapters/binance.py:76-82`

**Issue:** `run(symbols=[], timeframe="1m")` creates zero tasks, immediately reaches `asyncio.gather()` with an empty list (which returns immediately), and then calls `exchange.close()` in the `finally` block. No exception is raised, no log message is emitted. The caller gets a silently no-op pipeline that appears to have started. Similarly, `DataPipeline.start()` guards with `if binance_symbols:` which handles `None` but does not guard against an empty list passed explicitly (the guard does catch `[]` as falsy — but the `BinanceAdapter.run()` itself has no guard).

**Fix:** Add an explicit guard in `run()`:

```python
async def run(self, symbols: list[str], timeframe: str) -> None:
    if not symbols:
        logger.warning("binance_adapter_no_symbols", msg="run() called with empty symbols list")
        return
    ...
```

---

### WR-05: `_stale_monitor` race — bars arriving before task starts are invisible to the watchdog

**File:** `src/trading_harness/data/quality.py:122-148`

**Issue:** The per-symbol `asyncio.Event` is created inside `_stale_monitor` (line 130) and registered in `self._bar_received[symbol]` (line 131). The `_on_bar` handler only signals the event if `symbol in self._bar_received` (line 98). There is a window between when the adapter task starts (and begins publishing `BarEvent`s) and when the `_stale_monitor` task reaches line 131 (registering the event). Any bars published in that window are invisible to the stale monitor — it sees nothing and will fire a false-positive `stale_feed` violation on its first timeout, even though bars were already flowing.

**Fix:** Pre-register the event in `__init__` or in a `start_stale_monitor()` setup method before launching the task, so `_on_bar` can signal it from the first bar:

```python
def register_symbol(self, symbol: str) -> None:
    """Call before starting _stale_monitor for this symbol."""
    if symbol not in self._bar_received:
        self._bar_received[symbol] = asyncio.Event()

async def _stale_monitor(self, symbol: str, interval_seconds: float) -> None:
    # Event already registered by register_symbol(); no race
    event = self._bar_received[symbol]
    deadline = 2.0 * interval_seconds
    try:
        while True:
            event.clear()
            try:
                async with asyncio.timeout(deadline):
                    await event.wait()
            except TimeoutError:
                await self._emit_violation(...)
    finally:
        self._bar_received.pop(symbol, None)
```

---

### WR-06: `settings.py` error message for `ValidationError` only captures the first level of nested location

**File:** `src/trading_harness/config/settings.py:134`

**Issue:** `str(e["loc"][0])` only uses the first element of the `loc` tuple. For nested settings like `RiskSettings` under `Settings`, the full `loc` is `("risk", "max_drawdown_pct")`. Using only `[0]` would report the missing key as `"risk"`, not `"risk.max_drawdown_pct"`. A user who sees `- risk` in the error message cannot tell which sub-field is missing.

In practice, `RiskSettings` and `IndicatorSettings` fields all have defaults, so this only affects truly missing top-level fields today. But it is fragile as new required nested fields are added.

**Fix:**

```python
missing = [
    ".".join(str(part) for part in e["loc"])
    for e in exc.errors()
    if e["type"] == "missing" and e.get("loc")
]
```

---

## Info

### IN-01: `BinanceAdapter` type annotation for `settings` parameter is untyped

**File:** `src/trading_harness/data/adapters/binance.py:30`

**Issue:** `def __init__(self, bus: EventBus, clock: Clock, settings) -> None:` — `settings` has no type annotation. Same pattern in `AlpacaAdapter` (line 32) and `DataPipeline` (line 41). In tests, `SimpleNamespace` objects are passed. The actual expected type is `Settings` from `trading_harness.config.settings`. This makes it harder for static analysis to catch attribute access bugs (e.g., if `settings.binance_api_key` is renamed).

**Fix:** Use `Settings` as the type annotation, or define a `Protocol` if loose coupling is preferred:

```python
from trading_harness.config.settings import Settings

def __init__(self, bus: EventBus, clock: Clock, settings: Settings) -> None:
```

---

### IN-02: `AlpacaAdapter._run_forever()` usage is not covered by any test that exercises the real subscription flow

**File:** `tests/data/test_alpaca_adapter.py:70`

**Issue:** All `AlpacaAdapter` tests bypass `__init__` using `AlpacaAdapter.__new__` and directly call `_on_bar` / `_on_news`. The `run()` method (which calls `_run_forever()`) is never exercised in the test suite. The `_run_forever` private API usage (WR-03) is therefore never validated by tests — a breaking change in `alpaca-py` would not be caught until runtime.

**Fix:** Add at least one test that patches `StockDataStream._run_forever` and `NewsDataStream._run_forever` as `AsyncMock`s and calls `adapter.run([...])` to verify task creation and subscription.

---

### IN-03: `DataPipeline.stop()` cancels adapter tasks but does not cancel bus consumer tasks

**File:** `src/trading_harness/data/pipeline.py:114-123`

**Issue:** `DataPipeline.stop()` cancels only `self._adapter_tasks`. The bus consumer tasks (spawned by `bus.start()`) are not cancelled and continue running after the pipeline is stopped. In production this is harmless if the process exits, but in tests with multiple `DataPipeline` instances (even across test functions in the same event loop) the consumer tasks from a previous pipeline instance can pick up events intended for the next test.

The `asyncio_default_fixture_loop_scope = "function"` in `pyproject.toml` gives each test function a fresh loop, which avoids cross-test contamination currently. But if that setting changes, or if `DataPipeline` is used in long-running integrations where `stop()`/`start()` cycles are expected, stale consumer tasks would cause subtle bugs.

**Fix:** Track and cancel bus consumer tasks in `stop()`:

```python
async def stop(self) -> None:
    for task in self._adapter_tasks:
        task.cancel()
    for task in self._adapter_tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass
    self._adapter_tasks.clear()
    # Also cancel bus consumer tasks
    for task in self._bus._consumer_tasks:
        task.cancel()
```

---

_Reviewed: 2026-05-02T00:00:00Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_

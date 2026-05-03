---
phase: 02-data-pipeline
plan: "02"
subsystem: data
tags: [ccxt, ccxt.pro, websocket, ohlcv, binance, streaming, deduplication, clock-injection]

# Dependency graph
requires:
  - phase: 02-01
    provides: "BarEvent with interval/bar_start_time/source fields; EventBus; Clock ABC; SimulatedClock; Settings.binance_api_key/secret"
  - phase: 01-core-infrastructure-safety
    provides: "EventBus, Clock ABC, SimulatedClock, BarEvent base, structured logging with structlog"
provides:
  - "BinanceAdapter class with stream_symbol() and run() API"
  - "src/trading_harness/data/adapters/ package (adapters __init__.py)"
  - "6 mocked unit tests covering all BinanceAdapter behaviors"
  - "Closed-bar dedup pattern (_last_bar_ts) for future adapters to reuse"
  - "ccxt.pro mock pattern for downstream adapter tests"
affects:
  - "02-03 (AlpacaAdapter — parallel adapter, same constructor DI pattern)"
  - "02-05 (DataQualityMonitor — subscribes to BarEvents published by this adapter)"
  - "02-06 (integration — wires BinanceAdapter.run() into the harness startup)"

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "ccxt.pro WebSocket OHLCV streaming with watch_ohlcv()"
    - "Closed-bar deduplication via _last_bar_ts dict keyed by symbol"
    - "AsyncMock + patch('...ccxtpro.binance') mock pattern for adapter tests"
    - "CancelledError re-raise in generic except block"
    - "exchange.close() in finally block for FD safety"

key-files:
  created:
    - "src/trading_harness/data/adapters/__init__.py"
    - "src/trading_harness/data/adapters/binance.py"
    - "tests/data/test_binance_adapter.py"
  modified: []

key-decisions:
  - "Used _last_bar_ts dict with strict ts_ms > last check (not >=) to avoid emitting in-progress bar updates (Pitfall 1)"
  - "CancelledError is explicitly re-raised before generic Exception handler to ensure asyncio cancellation propagates correctly"
  - "settings parameter typed as Any (not Settings) to allow SimpleNamespace in tests without importing Settings — matches PATTERNS.md constructor-DI pattern"
  - "run() uses asyncio.gather with finally exchange.close() — not individual try/except per task — so FD cleanup is guaranteed on any exit path"

patterns-established:
  - "ccxt.pro mock pattern: _make_mock_exchange(side_effect_list) with AsyncMock + patch('...ccxtpro.binance', return_value=mock_exchange)"
  - "Adapter test pattern: stream_symbol() called directly with CancelledError as last side_effect to stop loop; run() tested for FD cleanup separately"
  - "Dedup pattern: self._last_bar_ts: dict[str, int] = {} — keyed by symbol, value is ms epoch of last emitted bar"

requirements-completed: [DATA-01]

# Metrics
duration: 3min
completed: 2026-05-02
---

# Phase 02 Plan 02: binance-adapter Summary

**BinanceAdapter streaming OHLCV bars from Binance via ccxt.pro WebSocket with closed-bar dedup (_last_bar_ts), clock injection, and graceful FD cleanup — 6 mocked unit tests all green**

## Performance

- **Duration:** 3 min
- **Started:** 2026-05-02T22:37:55Z
- **Completed:** 2026-05-02T22:41:44Z
- **Tasks:** 2 (TDD: RED + GREEN)
- **Files modified:** 3

## Accomplishments
- `BinanceAdapter` class with `stream_symbol()` and `run()` implementing ccxt.pro WebSocket OHLCV streaming
- Closed-bar dedup via `_last_bar_ts` dict (Pitfall 1 mitigation) — same ts_ms never emits twice
- Clock injection via `self._clock.now()` for `BarEvent.timestamp` — zero bare `datetime.now()` calls
- `exchange.close()` in `finally` block — no file descriptor leak on shutdown or cancellation
- 6 mocked unit tests covering bar emission, clock injection, dedup, exception recovery, FD cleanup

## Task Commits

Each task was committed atomically:

1. **Task 1: Write test_binance_adapter.py (RED)** - `aba8930` (test)
2. **Task 2: Implement BinanceAdapter (GREEN)** - `34bddcc` (feat)

## TDD Gate Compliance

- RED gate commit: `aba8930` — `test(02-02): add failing tests for BinanceAdapter (RED)`
- GREEN gate commit: `34bddcc` — `feat(02-02): implement BinanceAdapter with ccxt.pro WebSocket streaming (GREEN)`

Both gate commits present. TDD cycle complete.

## Files Created/Modified
- `src/trading_harness/data/adapters/__init__.py` — Package init for data adapter layer
- `src/trading_harness/data/adapters/binance.py` — BinanceAdapter class (74 lines)
- `tests/data/test_binance_adapter.py` — 6 mocked unit tests (220 lines)

## BinanceAdapter API

**Constructor:**
```python
BinanceAdapter(bus: EventBus, clock: Clock, settings) -> None
```
Stores `self._bus`, `self._clock`, creates `self._exchange = ccxtpro.binance(...)` with `newUpdates=True`, and initializes `self._last_bar_ts: dict[str, int] = {}`.

**`stream_symbol(symbol: str, timeframe: str) -> None`:**
Persistent `while True` loop calling `watch_ohlcv`. For each bar returned, checks `ts_ms > self._last_bar_ts.get(symbol, 0)` — emits `BarEvent` only if strictly newer. `CancelledError` is re-raised; generic `Exception` is logged via structlog and the loop retries.

**`run(symbols: list[str], timeframe: str) -> None`:**
Creates one `asyncio.create_task(stream_symbol(s, timeframe))` per symbol, `await asyncio.gather(*tasks)`, and `await self._exchange.close()` in a `finally` block.

## How `_last_bar_ts` Dedup Works (Pitfall 1 Mitigation)

ccxt.pro `watch_ohlcv()` with `newUpdates=True` returns only **changed** bars since the last call — but the in-progress current bar is included if its close/volume changed. This means the same `ts_ms` can appear multiple times for the same bar as it updates.

The adapter tracks the last emitted bar's `ts_ms` per symbol in `self._last_bar_ts`. On each new batch of bars from `watch_ohlcv`, it checks:
```python
if ts_ms > self._last_bar_ts.get(symbol, 0):
    self._last_bar_ts[symbol] = ts_ms
    # emit BarEvent
```
Only bars with a strictly newer timestamp trigger emission. The in-progress bar's repeated appearances (same `ts_ms`, different close) are silently dropped.

## ccxt.pro Mock Pattern for Downstream Tests

```python
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

def _make_mock_exchange(side_effect_list):
    mock_exchange = AsyncMock()
    mock_exchange.watch_ohlcv.side_effect = side_effect_list
    mock_exchange.close = AsyncMock()
    return mock_exchange

def _fake_settings():
    return SimpleNamespace(binance_api_key="test", binance_api_secret="test")

# In test:
mock_exchange = _make_mock_exchange([
    [[1704067200000, 42000.0, 42100.0, 41900.0, 42050.0, 10.5]],
    asyncio.CancelledError(),  # stop the loop
])
with patch("trading_harness.data.adapters.binance.ccxtpro.binance", return_value=mock_exchange):
    adapter = BinanceAdapter(bus=bus, clock=sim_clock, settings=_fake_settings())
    with pytest.raises(asyncio.CancelledError):
        await adapter.stream_symbol("BTC/USDT", "1m")
```

## ccxt.pro Reconnection is Library-Handled

ccxt.pro applies exponential backoff and reconnection internally on WebSocket disconnect. The adapter's `while True` + `except Exception` loop is the **retry container** — it catches errors after ccxt.pro exhausts its internal backoff budget (or for other unexpected exceptions) and lets ccxt.pro attempt its own reconnection transparently. No custom backoff logic is needed or implemented.

## Decisions Made
- `settings` parameter typed as `Any` (not `Settings`) to allow `SimpleNamespace` in tests without importing full `Settings` — follows constructor-DI pattern
- `CancelledError` explicitly re-raised before generic `Exception` handler
- `run()` uses `asyncio.gather` with `finally` for guaranteed FD cleanup
- Strict `>` (not `>=`) for `_last_bar_ts` comparison to ensure first-seen bar always emits

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## Threat Surface Scan

No new security surface beyond what is documented in the plan's threat model. The adapter introduces one network boundary (Binance WebSocket → BinanceAdapter) and one secret handling path (settings.binance_api_key → ccxtpro constructor). Both are documented in the plan's STRIDE threat register. The structlog.warning call logs only `symbol`, `timeframe`, and `str(e)` — never the settings object or API keys (T-02-02-01 mitigated).

## User Setup Required

None - tests are fully mocked. Real Binance API keys required for live operation (via `BINANCE_API_KEY` / `BINANCE_API_SECRET` env vars, read by `Settings`).

## Next Phase Readiness
- `BinanceAdapter` is fully implemented and tested — ready for wiring in Phase 2 integration plan (02-06)
- `_make_mock_exchange` pattern established for 02-03 (AlpacaAdapter) to reuse for its own ccxt.pro mocking
- `data/adapters/` package initialized — ready for 02-03 (alpaca.py) to be added

---
*Phase: 02-data-pipeline*
*Completed: 2026-05-02*

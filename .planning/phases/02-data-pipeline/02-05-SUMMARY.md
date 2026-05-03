---
phase: 02-data-pipeline
plan: "02-05"
subsystem: data
tags: [asyncio, pydantic, event-bus, data-quality, ohlcv, stale-feed, bar-gap, anomalous-tick]

# Dependency graph
requires:
  - phase: 02-data-pipeline / 02-01
    provides: SystemEvent + SystemEventKind.DATA_QUALITY_VIOLATION, BarEvent with interval/bar_start_time/source
  - phase: 01-core-infrastructure-safety
    provides: EventBus (@bus.subscribe pattern), Clock abstraction, SimulatedClock

provides:
  - DataQualityMonitor class (src/trading_harness/data/quality.py)
  - Three D-14 data quality checks: anomalous tick, bar gap, stale feed
  - Per-symbol halt semantics (D-13) — halted_symbols property for downstream gating
  - 9 unit tests covering all check types and per-symbol isolation

affects:
  - Phase 3 agents (should gate on monitor.halted_symbols before consuming BarEvent)
  - Any component that processes BarEvent and relies on cross-field OHLCV validity

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "asyncio.timeout (Python 3.11+ stdlib) for per-symbol stale-feed deadline"
    - "Per-symbol asyncio.Event for stale monitor notification — set on bar arrival"
    - "@bus.subscribe(BarEvent) inside __init__ (Pitfall 5 compliance)"
    - "D-13 per-symbol halt: halted_symbols set, never bus.halt()"

key-files:
  created:
    - src/trading_harness/data/quality.py
    - tests/data/test_quality_monitor.py
  modified: []

key-decisions:
  - "D-13 per-symbol halt: DataQualityMonitor adds violating symbols to halted_symbols and emits SystemEvent, but NEVER calls bus.halt() — a stale Binance feed must not halt Alpaca positions"
  - "Bar-gap check uses strict equality (bar_start_time != expected_start) not greater-than — catches both gaps and time jumps"
  - "_stale_monitor loops after each TimeoutError (while True) so detection persists across temporary outages"
  - "Return early on anomalous tick to prevent poisoning _last_bar state cache with bad data"

patterns-established:
  - "Stale monitor pattern: asyncio.Event per symbol set by _on_bar, watched by _stale_monitor with asyncio.timeout(2 * interval_seconds)"
  - "Violation emission pattern: _halted_symbols.add(symbol) then bus.publish(SystemEvent(DATA_QUALITY_VIOLATION))"

requirements-completed:
  - DATA-04

# Metrics
duration: 2min
completed: 2026-05-03
---

# Phase 2 Plan 05: Data Quality Monitor Summary

**DataQualityMonitor implementing three D-14 checks (anomalous tick / bar gap / stale feed) with per-symbol D-13 halt isolation — global kill switch never triggered**

## Performance

- **Duration:** 2 min
- **Started:** 2026-05-03T05:45:55Z
- **Completed:** 2026-05-03T05:48:00Z
- **Tasks:** 2 (TDD: RED then GREEN)
- **Files modified:** 2

## Accomplishments

- Implemented `DataQualityMonitor` with all three D-14 checks
- Verified D-13 per-symbol halt isolation — `bus.is_halted` remains `False` after any violation
- 9 unit tests covering all check types, edge cases, and per-symbol isolation

## DataQualityMonitor Design

### Constructor Flow

```python
monitor = DataQualityMonitor(bus=bus, clock=clock)
```

Registers `@bus.subscribe(BarEvent)` at construction time (Pitfall 5). Call `bus.start()` after construction, not before.

### `_on_bar` Flow

1. **Anomalous tick check (D-14c):** Validates all 6 OHLCV cross-field conditions. If invalid, emits violation and `return` (prevents bad data from poisoning `_last_bar` cache).
2. **Bar gap check (D-14b):** If previous bar exists, computes `expected_start = prev.bar_start_time + _parse_interval(event.interval)`. Strict equality check: `event.bar_start_time != expected_start` → violation.
3. **State advance:** Stores bar in `_last_bar[symbol]` and sets `_bar_received[symbol]` event to notify the stale monitor.

### `_stale_monitor` Flow

```python
task = asyncio.create_task(monitor._stale_monitor("BTC/USDT", interval_seconds=60))
```

- Creates an `asyncio.Event` per symbol stored in `_bar_received`.
- Loops forever: clears the event, then `async with asyncio.timeout(2 * interval_seconds): await event.wait()`.
- On `TimeoutError`: emits `stale_feed` violation and loops (detection persists across outages — T-02-05-07).
- On task cancellation: `finally` block removes event from `_bar_received`.

### D-14 Check Conditions

**(a) Anomalous tick (D-14c):** `high >= low AND high >= open AND high >= close AND low <= open AND low <= close AND volume >= 0`. All 6 conditions must hold.

**(b) Bar gap (D-14b):** `event.bar_start_time != prev.bar_start_time + _parse_interval(event.interval)`. Interval parsing supports `m` / `h` / `s` suffixes (e.g., "1m" → 60s, "1h" → 3600s, "30s" → 30s).

**(c) Stale feed (D-14a):** No bar received within `2 * interval_seconds` — uses `asyncio.timeout` (Python 3.11+ stdlib).

### D-13 Per-Symbol Halt Semantics

Violation handling (`_emit_violation`) is ONLY:
1. `self._halted_symbols.add(symbol)` — per-symbol halt
2. `bus.publish(SystemEvent(kind=DATA_QUALITY_VIOLATION, ...))` — broadcast violation

`bus.halt()` is NEVER called. A stale Binance BTC/USDT feed does NOT halt ETH/USDT processing or Alpaca equity positions.

### Downstream Consumer Gating

Phase 3 agents and downstream consumers should gate on `monitor.halted_symbols`:

```python
if event.symbol in monitor.halted_symbols:
    logger.warning("skipping_halted_symbol", symbol=event.symbol)
    return
# proceed with event
```

The `halted_symbols` property returns the live set — check at event processing time.

## Task Commits

1. **Task 1: Write test_quality_monitor.py (RED)** - `c24529e` (test)
2. **Task 2: Implement DataQualityMonitor (GREEN)** - `7fa7f37` (feat)

## Files Created/Modified

- `src/trading_harness/data/quality.py` — DataQualityMonitor with three D-14 checks, per-symbol halt, stale monitor
- `tests/data/test_quality_monitor.py` — 9 tests covering all checks and D-13 isolation

## Decisions Made

- D-13 per-symbol halt: Never call `bus.halt()` from `DataQualityMonitor`; only add to `_halted_symbols` and emit `SystemEvent`. This ensures one symbol's data quality issues cannot halt unrelated symbol processing.
- Bar-gap uses strict equality (not `>`) to catch both gaps and unexpected time jumps.
- `_stale_monitor` continues after `TimeoutError` rather than exiting — supports temporary feed outage recovery without needing to restart the monitor task.
- `return` after anomalous tick to prevent bad bar from updating `_last_bar[symbol]` and triggering a false bar-gap on the next valid bar.

## Deviations from Plan

None — plan executed exactly as written.

## Issues Encountered

None. The 6 failures in `tests/data/test_indicator_engine.py` are pre-existing failures from plan 02-04 (IndicatorEngine not yet implemented) — not caused by this plan's changes.

## Known Stubs

None — DataQualityMonitor is fully functional with real implementations of all three checks.

## Threat Flags

No new security-relevant surface introduced beyond the plan's `<threat_model>`. All seven threat register entries (T-02-05-01 through T-02-05-07) are mitigated as planned.

## Next Phase Readiness

- `DataQualityMonitor` is ready for integration with Phase 3 agent loop
- Phase 3 agents should inject `DataQualityMonitor` alongside the event bus and gate on `monitor.halted_symbols` before acting on `BarEvent` data
- The stale monitor tasks (`_stale_monitor`) must be started as `asyncio.Task` by the harness orchestration layer (not auto-started — caller controls per-symbol activation)

## Self-Check: PASSED

- `src/trading_harness/data/quality.py` — FOUND
- `tests/data/test_quality_monitor.py` — FOUND
- Commit `c24529e` (test RED) — FOUND
- Commit `7fa7f37` (feat GREEN) — FOUND
- All 9 quality monitor tests PASS

---
*Phase: 02-data-pipeline*
*Completed: 2026-05-03*

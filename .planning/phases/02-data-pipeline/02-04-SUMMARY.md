---
phase: 02-data-pipeline
plan: "04"
subsystem: data
tags: [talipp, indicators, sma, rsi, vwap, event-bus, tdd]

# Dependency graph
requires:
  - phase: 02-01
    provides: BarEvent, IndicatorEvent, IndicatorSettings, EventBus subscribe pattern
provides:
  - IndicatorEngine class: subscribes BarEvent, emits IndicatorEvent post-warmup
  - SymbolIndicatorState dataclass: per-(symbol, interval) talipp SMA/RSI/VWAP state
  - Warmup suppression: no partial-window indicator data delivered to agents
  - VWAP daily reset: fresh VWAP() instance at UTC-date boundaries
  - Per-symbol isolation: (symbol, interval) keyed state dict
affects:
  - 03-agent-loop: agents receive IndicatorEvent with sma_N/rsi_N/vwap values
  - 02-05 (quality monitor): shares EventBus subscription pattern
  - future: any new indicator added via _on_bar/_compute extension point

# Tech tracking
tech-stack:
  added: [talipp (SMA, RSI, VWAP, OHLCV)]
  patterns:
    - TDD RED/GREEN cycle with bus subscriber pattern
    - per-(symbol,interval) dict-keyed stateful engine
    - VWAP daily reset via fresh instance at date boundary
    - warmup suppression with None guard before IndicatorEvent publish

key-files:
  created:
    - src/trading_harness/data/indicators.py
    - tests/data/test_indicator_engine.py
  modified: []

key-decisions:
  - "Keyed state by (symbol, interval) tuple so the same symbol on multiple timeframes is independent"
  - "VWAP reset creates a new VWAP() instance (not .clear()) at UTC midnight — talipp VWAP has no built-in reset"
  - "Warmup suppression: IndicatorEvent blocked when ANY of sma/rsi/vwap returns None (not just some)"
  - "Subscribe at __init__ before bus.start() enforced contractually by test_engine_must_be_instantiated_before_bus_start"
  - "len() guard before [-1] access prevents IndexError on empty talipp sequences"

patterns-established:
  - "Bus subscriber pattern: @bus.subscribe(EventType) inside __init__ using closure over self._on_bar"
  - "Warmup suppression pattern: check all indicator values for None before publishing"
  - "Daily VWAP reset: compare bar_date != state.last_bar_date, replace state.vwap with VWAP()"
  - "Pluggable indicator extension: add field to SymbolIndicatorState, init in _get_or_create_state, .add() in _on_bar, None guard, values dict entry"

requirements-completed: [DATA-03]

# Metrics
duration: 10min
completed: 2026-05-02
---

# Phase 2 Plan 04: indicator-engine Summary

**talipp-backed IndicatorEngine delivering SMA/RSI/VWAP via IndicatorEvent post-warmup, with UTC-midnight VWAP reset (Pitfall 4) and subscribe-before-start ordering contract (Pitfall 5)**

## Performance

- **Duration:** ~10 min
- **Started:** 2026-05-02T00:00:00Z
- **Completed:** 2026-05-02
- **Tasks:** 2 (TDD RED + GREEN)
- **Files modified:** 2

## Accomplishments

- `IndicatorEngine` class subscribes to `BarEvent` at construction time (before `bus.start()`), maintaining per-(symbol, interval) talipp `SMA`/`RSI`/`VWAP` state
- Warmup suppression: `IndicatorEvent` is only emitted when all three indicators are non-None — no partial-window data reaches agents
- VWAP resets to a fresh `VWAP()` instance at UTC-date boundaries, preserving intraday VWAP semantics
- 6 unit tests covering all threat register mitigations (T-02-04-01 through T-02-04-05); all 105 tests in the suite pass

## IndicatorEngine Constructor and on_bar Flow

1. `__init__(bus, settings)` — stores references, initializes empty `_state` dict, registers `@bus.subscribe(BarEvent)` closure (Pitfall 5)
2. `_get_or_create_state(symbol, interval)` — lazily creates `SymbolIndicatorState(SMA(N), RSI(N), VWAP(), last_bar_date=None)`
3. `_on_bar(event)`:
   - Computes `bar_date = event.bar_start_time.date()`
   - If `bar_date != state.last_bar_date` and `last_bar_date is not None` → reset `state.vwap = VWAP()` (Pitfall 4)
   - Calls `state.sma.add(close)`, `state.rsi.add(close)`, `state.vwap.add(OHLCV(...))`
   - Reads `[-1]` from each (with `len() > 0` guard)
   - If any is `None` → return (warmup suppression, T-02-04-01)
   - Publishes `IndicatorEvent` with `sma_{N}`, `rsi_{N}`, `vwap` in values dict

## Pitfall 5: Subscribe-Before-Start Constraint

The `@bus.subscribe(BarEvent)` decorator inside `__init__` registers an `asyncio.Queue` in the bus subscriber registry. `bus.start()` spawns consumer tasks **for all queues that exist at that moment**. If `IndicatorEngine` is instantiated after `bus.start()`, no consumer task is spawned for its queue — events accumulate unprocessed.

`test_engine_must_be_instantiated_before_bus_start` documents this contractually: instantiating after `start()` then publishing 5 bars results in 0 `IndicatorEvent`s received.

## Pitfall 4: VWAP Daily Reset

talipp's `VWAP` accumulates all bars indefinitely — it has no built-in daily reset. To preserve intraday VWAP semantics, `IndicatorEngine` replaces `state.vwap` with a fresh `VWAP()` instance whenever `bar_date != state.last_bar_date` (UTC date boundary crossing).

`test_vwap_resets_at_utc_date_boundary` verifies: after 4 bars on 2024-01-01 (closes 100/200/300/300) followed by 1 bar on 2024-01-02 (close=500, typical price=500.0), the `IndicatorEvent` for the 2024-01-02 bar has `vwap ≈ 500.0` — not the 5-bar cumulative average.

## How to Add a New Indicator

1. Add the talipp indicator field to `SymbolIndicatorState` dataclass
2. Initialize it (with period) in `_get_or_create_state()`
3. Call `.add()` in `_on_bar()` after the VWAP-reset block
4. Read `[-1]` value with `len() > 0` guard; add to the `None` warmup guard
5. Add `f"indicator_{period}": float(val)` entry to the `IndicatorEvent.values` dict

## Warmup Suppression Behavior

- `SMA(N)` requires `N` bars; returns `None` for bars 1 to N-1
- `RSI(N)` requires `N+1` bars (computes differences); returns `None` for bars 1 to N
- `VWAP()` is available from bar 1 (no warmup)
- Gate: `if sma_val is None or rsi_val is None or vwap_val is None: return`
- For default config (`sma_period=20, rsi_period=14`): first `IndicatorEvent` emitted at bar 21 (RSI needs 15 bars, SMA needs 20 — SMA is the binding constraint)

## Task Commits

1. **Task 1: RED — test_indicator_engine.py** - `94f96c6` (test)
2. **Task 2: GREEN — indicators.py** - `23fd17a` (feat)

**Plan metadata:** (see final docs commit)

## Files Created/Modified

- `src/trading_harness/data/indicators.py` — IndicatorEngine class + SymbolIndicatorState dataclass
- `tests/data/test_indicator_engine.py` — 6 tests covering warmup, post-warmup, VWAP reset, isolation, Pitfall 5

## Decisions Made

- **State key is `(symbol, interval)` tuple**: enables same symbol on multiple timeframes to have independent indicator windows — no cross-timeframe contamination
- **VWAP reset creates new `VWAP()` instance**: talipp's VWAP has no `.clear()` or `.reset()` API; replacing the instance is the only clean approach
- **`len() > 0` guard before `[-1]` access**: some talipp versions return `None` for `[-1]` during warmup; others may raise `IndexError` — the guard is defensive
- **Warmup suppression uses OR not AND**: if any indicator is still warming up, suppress — avoids delivering mixed-state data where some indicators are ready and others are not

## Deviations from Plan

None — plan executed exactly as written.

## TDD Gate Compliance

- RED gate: `test(02-04)` commit `94f96c6` — 6 tests collected, all failing (ModuleNotFoundError for IndicatorEngine)
- GREEN gate: `feat(02-04)` commit `23fd17a` — all 6 tests pass, 105 total tests pass
- REFACTOR gate: not needed — implementation matched plan spec exactly

## Issues Encountered

None — talipp API matched RESEARCH.md documentation exactly. All tests passed on first GREEN attempt.

## Threat Surface Scan

No new security-relevant surface beyond what the plan's threat model covers. `IndicatorEngine` is a pure internal pub/sub subscriber — no network endpoints, no file access, no new trust boundaries.

## Known Stubs

None — all indicator values are computed from live `BarEvent` data via talipp. No hardcoded or placeholder values in the emitted `IndicatorEvent.values` dict.

## User Setup Required

None — no external service configuration required. talipp is a pure-Python library installed via `uv`.

## Next Phase Readiness

- `IndicatorEngine` is ready to be wired into the harness startup sequence (instantiate before `bus.start()`)
- Agents in Phase 3 can subscribe to `IndicatorEvent` and read `event.values["sma_20"]`, `event.values["rsi_14"]`, `event.values["vwap"]`
- Adding indicators for Phase 3+ is a localized 5-line change in `indicators.py`

---
*Phase: 02-data-pipeline*
*Completed: 2026-05-02*

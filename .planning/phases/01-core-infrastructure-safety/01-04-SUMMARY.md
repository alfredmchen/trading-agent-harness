---
phase: 01-core-infrastructure-safety
plan: "04"
subsystem: infra
tags: [kill-switch, circuit-breaker, risk-state, asyncio, safety]

requires:
  - phase: 01-02
    provides: EventBus with halt() method and is_halted property

provides:
  - "RiskState dataclass: current_drawdown_pct and daily_loss_usd counters with reset_daily_if_new_day()"
  - "KillSwitch: wraps EventBus.halt() with idempotency guard and structlog CRITICAL logging"
  - "CircuitBreakerMiddleware: single approved publish path with drawdown and daily loss threshold checks"
  - "12 passing tests covering all three INFRA-03 kill paths (manual, max drawdown, daily loss)"

affects: [all downstream phases that publish events — must use CircuitBreakerMiddleware.publish(), not bus.publish()]

tech-stack:
  added: [structlog CRITICAL logging for kill switch events, dataclasses for RiskState]
  patterns:
    - "KillSwitch wraps bus.halt() — only approved path to halt the EventBus"
    - "CircuitBreakerMiddleware is the single approved publish() entry point from outside core/"
    - "RiskState _today factory is patchable for testing day-change behavior"

key-files:
  created:
    - src/trading_harness/core/risk_state.py
    - src/trading_harness/core/kill_switch.py
    - tests/core/test_kill_switch.py
  modified: []

key-decisions:
  - "KillSwitch.trigger() is idempotent — second call returns immediately, does not re-halt or re-log"
  - "CircuitBreakerMiddleware checks both thresholds independently, >= semantics (at-threshold triggers)"
  - "RiskState uses patchable _today module-level function to enable deterministic day-change testing"
  - "All kill switch tests are async (pytest-asyncio) per Pitfall 3 — tests must run inside event loop"

requirements-completed: [INFRA-03]

duration: 2min
completed: 2026-05-03
---

# Phase 01-04: Kill Switch and Circuit Breakers Summary

**KillSwitch halts EventBus with structlog CRITICAL log; CircuitBreakerMiddleware enforces three pure-Python kill paths (manual, max drawdown >= 5%, daily loss >= limit) before any event is published — 12 tests passing**

## Performance

- **Duration:** ~2 min
- **Completed:** 2026-05-03
- **Tasks:** 1 (TDD: RED + GREEN)
- **Files modified:** 3

## Accomplishments

- `RiskState` dataclass tracks `current_drawdown_pct` and `daily_loss_usd` with `reset_daily_if_new_day()` using a patchable `_today` factory for deterministic tests
- `KillSwitch` wraps `EventBus.halt()` with idempotency guard (`_triggered` flag) and logs `kill_switch_triggered` at CRITICAL level via structlog
- `CircuitBreakerMiddleware` is the single approved publish path: checks drawdown >= threshold, daily loss >= threshold, then forwards to `bus.publish()` — all three INFRA-03 kill paths implemented in pure Python
- Subsequent publishes after kill switch triggers are also dropped (bus.is_halted check in `bus.publish()`)
- 12 new tests passing; 49 total core tests passing (events + bus + clock + kill switch)

## TDD Gate Compliance

- **RED commit:** `87a902d` — `test(01-04): add failing tests for KillSwitch and CircuitBreakerMiddleware`
- **GREEN commit:** `3ff4e3b` — `feat(01-04): implement RiskState, KillSwitch, and CircuitBreakerMiddleware`
- RED gate passed (tests failed on import — modules did not exist)
- GREEN gate passed (12/12 tests pass after implementation)

## Task Commits

1. **RED — test_kill_switch.py** - `87a902d` (test)
2. **GREEN — risk_state.py + kill_switch.py** - `3ff4e3b` (feat)

## Files Created/Modified

- `src/trading_harness/core/risk_state.py` — RiskState dataclass with drawdown/daily-loss counters and day-reset logic
- `src/trading_harness/core/kill_switch.py` — KillSwitch (idempotent halt wrapper) + CircuitBreakerMiddleware (threshold enforcement)
- `tests/core/test_kill_switch.py` — 12 tests: RiskState initial state, day reset, drawdown update; KillSwitch manual trigger, idempotency, halt delivery, pre-trigger state; CircuitBreakerMiddleware normal forward, drawdown breach, daily loss breach, subsequent drops

## Decisions Made

- Followed D-11 (kill switch halts event bus), D-12 (in-memory RiskState), D-13 (thresholds from settings — middleware accepts them as constructor parameters)
- `CircuitBreakerMiddleware.publish()` re-checks `kill_switch.is_triggered` implicitly via `bus.is_halted` in `bus.publish()` — the bus itself drops events after halt, so even if drawdown drops back to safe levels, the halted bus ensures no events flow

## Deviations from Plan

None — plan executed exactly as specified. Tests and implementation match the plan's provided code exactly.

## Known Stubs

None — RiskState counters are initialized to zero and intended to be wired by the execution layer in Phase 3+. This is documented design, not a stub: Phase 1 establishes the safety infrastructure; Phase 3 will update counters on fills.

## Threat Flags

None — threat model items T-04-01 through T-04-04 were addressed:
- T-04-01 (bypass): `bus.publish()` is intended as internal; `CircuitBreakerMiddleware` is the approved external entry point
- T-04-02 (before loop): `KillSwitch.trigger()` calls `bus.halt()` which is synchronous — safe before or after loop start; all tests confirm async-safe behavior
- T-04-03 (counter mutation): Accepted per plan — no real trades in Phase 1
- T-04-04 (log disclosure): Accepted — reason string is internal harness state

## Self-Check

See below.

---

## Self-Check: PASSED

| Item | Status |
|------|--------|
| `src/trading_harness/core/risk_state.py` exists | FOUND |
| `src/trading_harness/core/kill_switch.py` exists | FOUND |
| `tests/core/test_kill_switch.py` exists | FOUND |
| RED commit `87a902d` exists | FOUND |
| GREEN commit `3ff4e3b` exists | FOUND |
| `uv run pytest tests/core/test_kill_switch.py -q` | 12 passed |
| `uv run pytest tests/core/ -q` | 49 passed |

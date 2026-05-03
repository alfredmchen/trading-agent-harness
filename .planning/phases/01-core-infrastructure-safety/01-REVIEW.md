---
phase: 01-core-infrastructure-safety
reviewed: 2026-05-02T17:20:00Z
depth: standard
files_reviewed: 16
files_reviewed_list:
  - pyproject.toml
  - src/trading_harness/__init__.py
  - src/trading_harness/core/__init__.py
  - src/trading_harness/core/events.py
  - src/trading_harness/core/bus.py
  - src/trading_harness/core/clock.py
  - src/trading_harness/core/risk_state.py
  - src/trading_harness/core/kill_switch.py
  - src/trading_harness/config/__init__.py
  - src/trading_harness/config/settings.py
  - tests/conftest.py
  - tests/core/test_events.py
  - tests/core/test_bus.py
  - tests/core/test_clock.py
  - tests/core/test_kill_switch.py
  - tests/core/test_settings.py
findings:
  critical: 3
  warning: 6
  info: 4
  total: 13
status: issues_found
---

# Phase 01: Code Review Report

**Reviewed:** 2026-05-02T17:20:00Z
**Depth:** standard
**Files Reviewed:** 16
**Status:** issues_found

## Summary

The core infrastructure (events, bus, clock, risk state, kill switch, settings) is well-structured
and shows deliberate design. The event hierarchy is clean, the asyncio bus correctly isolates
slow consumers, and the settings layer properly prevents secrets from leaking to logs or source.

However, three blockers were found — two in the risk/safety subsystem (the most critical part
of the codebase per CLAUDE.md), and one in the clock abstraction that violates the stated contract.
Six warnings cover logic gaps that will cause bugs when exercised. Four info items flag dead code
and style issues.

---

## Critical Issues

### CR-01: CircuitBreakerMiddleware does not check `bus.is_halted` — re-breached thresholds after reset forward events through a halted bus inconsistently

**File:** `src/trading_harness/core/kill_switch.py:75-93`

**Issue:** `CircuitBreakerMiddleware.publish()` only blocks events when the *threshold condition is
currently true*. After the kill switch fires and the consuming code resets `RiskState` to healthy
values (e.g. `current_drawdown_pct = 0.0`), a subsequent call to `cbm.publish()` passes both
threshold checks, falls through to `await self._bus.publish(event)`, and silently drops the event
because the bus is halted. The caller receives no error, no log, and no indication. This is a
silent correctness hole: the system *appears* to be running (no exception), but events are
invisibly discarded after recovery.

More critically, if the kill switch state and the `RiskState` values are ever reset independently
(e.g. in a future "graceful restart" path), events would begin flowing through `CircuitBreakerMiddleware`
to a halted bus with no warning at all. The middleware must be authoritative about whether
publishing is safe; delegating the final halt check silently to the bus creates a layered
ambiguity about where the responsibility lies.

**Fix:**

```python
async def publish(self, event) -> None:
    """Check risk thresholds, then forward to bus.publish() if safe."""
    # Fast-path: if bus is already halted (kill switch was previously triggered),
    # drop immediately with an explicit log so callers are not silently misled.
    if self._bus.is_halted:
        logger.warning(
            "publish_dropped_bus_halted",
            event_type=type(event).__name__,
        )
        return

    self._risk_state.reset_daily_if_new_day()

    if self._risk_state.current_drawdown_pct >= self._max_drawdown_pct:
        self._kill_switch.trigger(
            f"max_drawdown breach: {self._risk_state.current_drawdown_pct:.2%} "
            f">= limit {self._max_drawdown_pct:.2%}"
        )
        return

    if self._risk_state.daily_loss_usd >= self._daily_loss_limit_usd:
        self._kill_switch.trigger(
            f"daily_loss breach: ${self._risk_state.daily_loss_usd:.2f} "
            f">= limit ${self._daily_loss_limit_usd:.2f}"
        )
        return

    await self._bus.publish(event)
```

---

### CR-02: `SimulatedClock.set_time()` and `SimulatedClock.__init__(start=...)` accept naive datetimes, silently breaking the UTC contract

**File:** `src/trading_harness/core/clock.py:58-74`

**Issue:** `Clock.now()` is documented to "Return current time as a UTC-aware datetime." `LiveClock`
always returns an aware datetime. But `SimulatedClock` accepts a naive `datetime` via both the
`start` constructor parameter and `set_time()`. After `set_time(datetime(2025, 1, 1))` (no tzinfo),
`clock.now()` returns a naive datetime. Any component that subsequently calls
`event.timestamp - clock.now()` or compares event timestamps to clock time will raise a
`TypeError: can't subtract offset-naive and offset-aware datetimes` at runtime — silently
correct in tests using the conftest fixture (which passes `tzinfo=timezone.utc`), but a crash
waiting to happen in backtest replay setups where callers may construct clocks directly.

The `start or default` idiom on line 59 is safe (datetimes are always truthy), but the lack of
any tzinfo validation is the defect.

**Fix:**

```python
from datetime import datetime, timedelta, timezone

class SimulatedClock(Clock):

    def __init__(self, start: datetime | None = None) -> None:
        if start is None:
            self._now = datetime(2024, 1, 1, tzinfo=timezone.utc)
        elif start.tzinfo is None:
            raise ValueError(
                f"SimulatedClock start must be timezone-aware; got naive datetime {start!r}. "
                "Use e.g. datetime(2024, 1, 1, tzinfo=timezone.utc)"
            )
        else:
            self._now = start

    def set_time(self, t: datetime) -> None:
        """Jump to an arbitrary timestamp. Used in test setup."""
        if t.tzinfo is None:
            raise ValueError(
                f"SimulatedClock.set_time() requires a timezone-aware datetime; got {t!r}"
            )
        self._now = t
```

---

### CR-03: `load_settings()` error message silently produces an empty "missing keys" list when `ValidationError` contains error types other than `"missing"`

**File:** `src/trading_harness/config/settings.py:107-118`

**Issue:** The `missing` list is built by filtering `exc.errors()` for
`e["type"] in ("missing", "value_error.missing")`. `"value_error.missing"` is a Pydantic v1
error type; Pydantic v2 (which this project requires) only emits `"missing"`. This dead branch
is harmless today, but the deeper risk is the `e["loc"][0]` access on line 108: if any future
validator raises a `ValidationError` with an empty `loc` tuple (possible with root-level
`model_validator` errors), this code raises `IndexError` inside the `except ValidationError`
block, which propagates as an unhandled exception rather than the intended `SystemExit(1)`.
The user sees an opaque traceback instead of the intended human-readable error.

Additionally, when `missing` is empty (e.g. a `value_error` rather than `missing` fires), the
printed message reads:

```
[trading_harness] Startup failed — missing required settings:

Set these in your .env file or as environment variables.
```

...with a blank list of keys — actively misleading.

**Fix:**

```python
def load_settings(_env_file: str | None = None) -> Settings:
    kwargs = {}
    if _env_file is not None:
        kwargs["_env_file"] = _env_file

    try:
        return Settings(**kwargs)
    except ValidationError as exc:
        missing = []
        for e in exc.errors():
            if e["type"] == "missing" and e["loc"]:
                missing.append(str(e["loc"][0]))

        if missing:
            lines = [
                "[trading_harness] Startup failed — missing required settings:",
                *[f"  - {k}" for k in missing],
                "",
                "Set these in your .env file or as environment variables.",
                "See .env.example for the full list of required keys.",
            ]
        else:
            # ValidationError for non-missing reasons (e.g. invalid value types)
            lines = [
                "[trading_harness] Startup failed — invalid settings:",
                str(exc),
            ]
        print("\n".join(lines), file=sys.stderr)
        raise SystemExit(1) from exc
```

---

## Warnings

### WR-01: `BarEvent` accepts physically impossible OHLCV data (high < low, close outside range)

**File:** `src/trading_harness/core/events.py:44-52`

**Issue:** Individual field constraints (`gt=0`) are enforced, but no cross-field invariant
validates that `high >= low`, `high >= open`, `high >= close`, `low <= open`, or `low <= close`.
A `BarEvent(symbol='X', open=50000, high=40000, low=49000, close=50500, volume=0)` is accepted
without error. Corrupted market data that passes this will propagate through the bus to agents
and potentially trigger signals based on nonsensical prices. This is particularly dangerous in
a trading context.

**Fix:**

```python
from pydantic import model_validator

class BarEvent(Event):
    event_type: EventType = EventType.BAR
    symbol: str = Field(..., min_length=1)
    open: float = Field(..., gt=0)
    high: float = Field(..., gt=0)
    low: float = Field(..., gt=0)
    close: float = Field(..., gt=0)
    volume: float = Field(..., ge=0)

    @model_validator(mode="after")
    def check_ohlc_invariants(self) -> "BarEvent":
        if self.high < self.low:
            raise ValueError(f"high ({self.high}) must be >= low ({self.low})")
        if self.high < self.open or self.high < self.close:
            raise ValueError("high must be >= open and close")
        if self.low > self.open or self.low > self.close:
            raise ValueError("low must be <= open and close")
        return self
```

---

### WR-02: `SignalEvent.size` has no upper bound — agents can signal positions larger than 100% of capital

**File:** `src/trading_harness/core/events.py:70`

**Issue:** `size` is described as "Fractional position size, e.g. 0.1 = 10% of capital" but only
enforces `gt=0`. An agent can emit `size=10.0` (1000% of capital) and the event will pass
validation. The risk engine in later phases must catch this, but the event type itself should be
the first line of defence per the field's own documentation.

**Fix:**

```python
size: float = Field(
    ...,
    gt=0,
    le=1.0,
    description="Fractional position size (0.0–1.0]; e.g. 0.1 = 10% of capital",
)
```

---

### WR-03: `SignalEvent` requires `size > 0` even for `FLAT` (close-position) direction

**File:** `src/trading_harness/core/events.py:65-72`

**Issue:** `SignalDirection.FLAT` means "close the position" — no size concept applies. But the
`size` field requires `gt=0`, so `FLAT` signals are forced to carry a nonsensical `size` value.
A downstream consumer checking `if signal.direction == SignalDirection.FLAT` still sees a
non-zero `size` which could be misread as a sizing instruction for the close order. The fix
requires either making `size` optional/nullable when direction is FLAT, or splitting the signal
type into directional-signal vs. flat-signal.

**Fix (minimal):**

```python
from pydantic import model_validator
from typing import Optional

class SignalEvent(Event):
    event_type: EventType = EventType.SIGNAL
    symbol: str = Field(..., min_length=1)
    direction: SignalDirection
    size: Optional[float] = Field(
        default=None,
        gt=0,
        le=1.0,
        description="Fractional position size. Required for LONG/SHORT; None for FLAT.",
    )
    rationale: str = Field(..., min_length=1)
    agent_id: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def check_size_required_for_directional(self) -> "SignalEvent":
        if self.direction != SignalDirection.FLAT and self.size is None:
            raise ValueError("size is required for LONG and SHORT signals")
        return self
```

---

### WR-04: `EventBus` consumer tasks are never cancelled — they leak as zombie tasks after halt or test teardown

**File:** `src/trading_harness/core/bus.py:59-70`

**Issue:** `bus.start()` creates `asyncio.Task` objects stored in `self._consumer_tasks`. There
is no `stop()` or `close()` method that cancels them. After `bus.halt()`, the consumer tasks
remain alive (spinning in their `while True` loop, discarding events). In tests that create
and abandon an `EventBus` within a single event loop session, these tasks accumulate and may
cause "Task was destroyed but it is pending" warnings in asyncio's debug mode. In production,
a harness restart that doesn't fully reinitialize the event loop would leak tasks.

**Fix:** Add a `stop()` method and document it as the counterpart to `start()`:

```python
async def stop(self) -> None:
    """Cancel all consumer tasks. Call on harness shutdown."""
    for task in self._consumer_tasks:
        task.cancel()
    if self._consumer_tasks:
        await asyncio.gather(*self._consumer_tasks, return_exceptions=True)
    self._consumer_tasks.clear()
    self._started = False
```

---

### WR-05: `EventBus.resume()` clears the halt flag but does not reset `KillSwitch._triggered`

**File:** `src/trading_harness/core/bus.py:116-118` and `src/trading_harness/core/kill_switch.py:35-45`

**Issue:** `bus.resume()` clears the `_halt` asyncio.Event so publishing resumes. But
`KillSwitch._triggered` remains `True`. After resume, `ks.is_triggered` returns `True` while
`bus.is_halted` returns `False` — an inconsistent state. Worse, calling `ks.trigger()` again
after a resume is a no-op (idempotency guard on `_triggered`) even though the bus is now live.
The comment "For testing only — not safe in production" acknowledges this but does not prevent
misuse. The inconsistency between bus state and kill switch state is a latent correctness defect
in tests that call `resume()` followed by subsequent kill switch checks.

**Fix:** Either make `resume()` also reset `KillSwitch._triggered` (requires `KillSwitch` to
expose a reset method), or document clearly in the test that the bus fixture must be re-created
rather than resumed. The current test `test_resume_clears_halt_for_testing` passes only because
it does not assert on `ks.is_triggered` after resume.

---

### WR-06: `log_level` in `Settings` is an unvalidated free-form string

**File:** `src/trading_harness/config/settings.py:88`

**Issue:** `log_level: str = Field(default="INFO", ...)` accepts any string. Setting
`LOG_LEVEL=DEBG` (typo) silently passes validation and will fail at the point where the logging
system consumes it — likely at startup, but potentially silently (structlog ignores invalid
level names in some configurations). This should be an enum or a `Literal` type.

**Fix:**

```python
from typing import Literal

log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
    default="INFO",
    description="Logging level",
)
```

---

## Info

### IN-01: Unused `import logging` in `kill_switch.py`

**File:** `src/trading_harness/core/kill_switch.py:12`

**Issue:** `import logging` is present but never referenced. The file uses `structlog` exclusively.
Ruff lint rule `F401` would catch this.

**Fix:** Remove line 12 (`import logging`).

---

### IN-02: Legacy `typing` imports in a Python 3.11 project

**File:** `src/trading_harness/core/bus.py:13`, `src/trading_harness/core/events.py:12`,
`src/trading_harness/config/settings.py:15`, `src/trading_harness/core/risk_state.py:8`

**Issue:** The project targets Python 3.11 (`requires-python = ">=3.11"` in `pyproject.toml`).
These files use `from typing import Optional`, `Dict`, `List`, `Tuple`, `Type`, `Callable`,
`Coroutine`, `Any` — all of which can be replaced with built-in generics (`dict`, `list`,
`tuple`, `type`, `collections.abc.Callable`) and `X | None` syntax since Python 3.9/3.10.
Ruff rule `UP` (pyupgrade) is already enabled and will flag these; they should be cleaned up
to match the declared target version.

**Fix (example for bus.py):**

```python
# Replace:
from typing import Any, Callable, Coroutine, Dict, List, Tuple, Type
self._subscribers: Dict[Type, List[Tuple[asyncio.Queue, Callable]]] = {}

# With:
from collections.abc import Callable, Coroutine
self._subscribers: dict[type, list[tuple[asyncio.Queue, Callable]]] = {}
```

---

### IN-03: `_today` patchable module-level callable in `risk_state.py` is a testing seam that bypasses the `Clock` abstraction

**File:** `src/trading_harness/core/risk_state.py:12`

**Issue:** `_today: Callable[[], date] = date.today` is a module-level monkeypatching seam. This
is inconsistent with the rest of the codebase which uses injected `Clock` objects for time
control. `RiskState.reset_daily_if_new_day()` calls this bare function instead of accepting a
`Clock`. This means backtest replay (where `SimulatedClock` controls time) will call real
`date.today()` inside `RiskState`, making daily loss resets in backtests depend on wall-clock
date rather than simulated time. The module-level patch approach is also fragile in concurrent
test runs.

**Fix (deferred):** `RiskState` should accept a `Clock` and derive today's date from
`clock.now().date()`. For Phase 1 this is low-risk (no backtesting yet), but the seam should
be removed before Phase 3 when real P&L flows through `RiskState`.

---

### IN-04: `EventBus.publish()` is documented as "Returns immediately" but is declared `async`

**File:** `src/trading_harness/core/bus.py:91`

**Issue:** `async def publish(...)` performs only synchronous work (`queue.put_nowait`) and does
not `await` anything. Callers must `await bus.publish(event)` needlessly, adding syntactic noise
and implying I/O that doesn't exist. This will be a source of confusion when `CircuitBreakerMiddleware.publish()` is `async` for a different reason (it calls `await self._bus.publish(event)`).

**Fix:** Make `publish()` synchronous:

```python
def publish(self, event: Any) -> None:
    """Fan-out event to all subscribers of its exact type. Synchronous — no I/O."""
    ...
```

Note: `CircuitBreakerMiddleware.publish()` must remain `async` as it may eventually do I/O.
It can call `self._bus.publish(event)` without `await` once this change is made.

---

_Reviewed: 2026-05-02T17:20:00Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_

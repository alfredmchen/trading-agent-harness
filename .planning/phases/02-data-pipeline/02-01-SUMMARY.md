---
phase: "02"
plan: "02-01"
subsystem: "events, settings, test-scaffold"
tags: [events, pydantic, settings, tdd, phase2-schema]
dependency_graph:
  requires: []
  provides:
    - BarEvent with interval/bar_start_time/source fields
    - IndicatorEvent frozen Pydantic model
    - NewsEvent frozen Pydantic model
    - EventType.INDICATOR and EventType.NEWS enum values
    - SystemEventKind.DATA_QUALITY_VIOLATION enum value
    - IndicatorSettings nested model in Settings
    - tests/data/ test package scaffold
  affects:
    - 02-02 (BinanceAdapter uses extended BarEvent)
    - 02-03 (AlpacaAdapter uses BarEvent, NewsEvent; Settings.alpaca_api_key/secret guarded here)
    - 02-04 (IndicatorEngine uses IndicatorEvent, IndicatorSettings)
    - 02-05 (DataQualityMonitor uses DATA_QUALITY_VIOLATION)
tech_stack:
  added:
    - ccxt==4.5.51
    - alpaca-py==0.43.4
    - talipp==2.7.0
  patterns:
    - Frozen Pydantic BaseModel (Event subclass)
    - field_validator for UTC-aware datetime enforcement
    - BaseSettings nested model with env_nested_delimiter
key_files:
  created:
    - tests/data/__init__.py
    - tests/data/test_events_ext.py
  modified:
    - src/trading_harness/core/events.py
    - src/trading_harness/config/settings.py
    - tests/conftest.py
    - tests/core/test_events.py
    - tests/core/test_bus.py
    - tests/core/test_kill_switch.py
    - pyproject.toml
    - .env.example
decisions:
  - "alpaca_api_key and alpaca_api_secret remain Optional[str]=None in Settings — guarded at adapter construction time in plan 02-03"
  - "IndicatorSettings env override via INDICATORS__SMA_PERIOD and INDICATORS__RSI_PERIOD using env_nested_delimiter"
  - "field_validator (not Annotated) used for UTC-aware datetime enforcement per plan interface spec"
metrics:
  duration: "~15 minutes"
  completed: "2026-05-02"
  tasks_completed: 4
  files_modified: 9
---

# Phase 2 Plan 01: Events and Settings Extension Summary

**One-liner:** Extended event hierarchy with IndicatorEvent, NewsEvent, BarEvent fields, DATA_QUALITY_VIOLATION enum, and IndicatorSettings nested model — installed ccxt/alpaca-py/talipp dependencies and created tests/data scaffold.

## Final Event Shapes

### BarEvent (extended)
```python
class BarEvent(Event):
    event_type: EventType = EventType.BAR
    symbol: str = Field(..., min_length=1)
    open: float = Field(..., gt=0)
    high: float = Field(..., gt=0)
    low: float = Field(..., gt=0)
    close: float = Field(..., gt=0)
    volume: float = Field(..., ge=0)
    interval: str = Field(..., min_length=1)          # e.g. "1m", "5m", "1h"
    bar_start_time: datetime = Field(...)             # UTC-aware required
    source: str = Field(..., min_length=1)            # e.g. "binance", "alpaca"
```
All fields frozen (inherited from Event). `bar_start_time` must be timezone-aware.

### IndicatorEvent (new)
```python
class IndicatorEvent(Event):
    event_type: EventType = EventType.INDICATOR
    symbol: str = Field(..., min_length=1)
    interval: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    bar_start_time: datetime = Field(...)             # UTC-aware required
    values: dict[str, float] = Field(...)             # e.g. {"sma_20": 42300.5, "rsi_14": 58.2, "vwap": 42100.0}
```
Frozen. `bar_start_time` must be timezone-aware (validated via `field_validator`).

### NewsEvent (new)
```python
class NewsEvent(Event):
    event_type: EventType = EventType.NEWS
    symbol: str = Field(..., min_length=1)
    headline: str = Field(..., min_length=1)
    published_at: datetime = Field(...)               # UTC-aware required
    source: str = Field(..., min_length=1)            # e.g. "alpaca", "stub"
```
Frozen. `published_at` must be timezone-aware (validated via `field_validator`).

## IndicatorSettings Env Vars

Downstream plans should use:

| Attribute | Env Override | Default | Description |
|-----------|-------------|---------|-------------|
| `settings.indicators.sma_period` | `INDICATORS__SMA_PERIOD` | 20 | SMA lookback in bars |
| `settings.indicators.rsi_period` | `INDICATORS__RSI_PERIOD` | 14 | RSI lookback in bars |

Access pattern: `settings.indicators.sma_period`, `settings.indicators.rsi_period`.
The `env_nested_delimiter="__"` in `Settings.model_config` routes `INDICATORS__*` to the `IndicatorSettings` nested model.

## alpaca_api_key / alpaca_api_secret Status

`alpaca_api_key` and `alpaca_api_secret` remain `Optional[str] = Field(default=None, ...)` in `Settings`.
Plan 02-03 (AlpacaAdapter) **must guard at adapter construction time** — check for `None` and raise a `ValueError` before constructing `StockDataStream` / `NewsDataStream`. Do NOT promote these to required fields here.

## Test Counts

- `tests/data/test_events_ext.py`: **15 tests passing** (5 test classes)
- `tests/core/`: **60 tests passing** (Phase 1 suite — unaffected by Phase 2 changes)
- **Total:** 75 tests green

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Fixed _make_bar() helpers in Phase 1 tests after BarEvent extension**

- **Found during:** Task 3 (GREEN phase)
- **Issue:** After adding `interval`, `bar_start_time`, `source` as required fields to `BarEvent`, the existing `_make_bar()` helpers in `tests/core/test_bus.py`, `tests/core/test_events.py`, and `tests/core/test_kill_switch.py` were constructing `BarEvent` without these fields, causing `ValidationError: 3 validation errors for BarEvent` in 16 Phase 1 tests.
- **Fix:** Updated all three `_make_bar()` helpers to include `interval="1m"`, `bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc)`, `source="test"`. Also refactored `test_events.py` to use a `_bar_kwargs()` helper to avoid repetition.
- **Files modified:** `tests/core/test_bus.py`, `tests/core/test_events.py`, `tests/core/test_kill_switch.py`
- **Commit:** `5d47da3`

## Known Stubs

None — all event models are fully wired. IndicatorSettings defaults are functional.

## Threat Flags

No new security-relevant surface beyond what the plan's threat model covers (T-02-01-01 through T-02-01-05).

## Self-Check: PASSED

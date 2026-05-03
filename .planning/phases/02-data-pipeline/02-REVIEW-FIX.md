---
phase: 02-data-pipeline
fixed_at: 2026-05-02T00:00:00Z
review_path: .planning/phases/02-data-pipeline/02-REVIEW.md
iteration: 1
findings_in_scope: 10
fixed: 10
skipped: 0
status: all_fixed
---

# Phase 02: Code Review Fix Report

**Fixed at:** 2026-05-02T00:00:00Z
**Source review:** `.planning/phases/02-data-pipeline/02-REVIEW.md`
**Iteration:** 1

**Summary:**
- Findings in scope: 10 (4 Critical + 6 Warning)
- Fixed: 10
- Skipped: 0

All 110 tests pass after fixes: `uv run pytest tests/ -q --tb=short` — 110 passed, 1 warning in 14.57s.

## Fixed Issues

### WR-01: `halted_symbols` returns mutable internal set

**Files modified:** `src/trading_harness/data/quality.py`
**Commit:** 2d91f63
**Applied fix:** Changed `halted_symbols` property return type from `set[str]` to `frozenset[str]` and returns `frozenset(self._halted_symbols)` instead of the raw internal set.

---

### WR-02: Redundant violation events after first halt

**Files modified:** `src/trading_harness/data/quality.py`
**Commit:** 17f09f7
**Applied fix:** Added `already_halted` check at the top of `_emit_violation()`. If the symbol is already in `_halted_symbols`, the method logs a debug message and returns early without publishing another `SystemEvent`, suppressing event bus noise from repeated violations.

---

### WR-05: Race condition in `_stale_monitor` — Event registered inside coroutine

**Files modified:** `src/trading_harness/data/quality.py`
**Commit:** 728a65f
**Applied fix:** Added `register_symbol(symbol)` method to `DataQualityMonitor` that synchronously pre-registers the `asyncio.Event` in `self._bar_received[symbol]` before the task starts. Updated `_stale_monitor` to use the pre-registered event when available (falls back to creating one for backwards compatibility with direct test calls).

---

### CR-01: Stale-feed detection never started in production

**Files modified:** `src/trading_harness/data/pipeline.py`
**Commit:** c4df0d2
**Applied fix:** Added `_parse_interval` import from `quality.py`. In `DataPipeline.start()`, after creating the Binance adapter task, calls `quality_monitor.register_symbol(symbol)` and creates a per-symbol `asyncio.Task` for `quality_monitor._stale_monitor(symbol, interval_seconds)` for each Binance symbol. Same pattern applied for Alpaca symbols (fixed at 1m interval). All stale monitor tasks are appended to `_adapter_tasks` so they are cancelled by `stop()`.

---

### CR-02: `IndicatorEngine` feeds anomalous bars into talipp for halted symbols

**Files modified:** `src/trading_harness/data/indicators.py`, `src/trading_harness/data/pipeline.py`
**Commit:** 880c2d6
**Applied fix:** Added optional `quality_monitor` parameter to `IndicatorEngine.__init__`. In `_on_bar()`, added an early-return guard: `if self._quality_monitor and event.symbol in self._quality_monitor.halted_symbols: return`. In `DataPipeline.__init__`, construction order is now `quality_monitor` first, then `IndicatorEngine(quality_monitor=self.quality_monitor)`.

---

### CR-03: `TypeError` crash when `news.created_at` is timezone-naive

**Files modified:** `src/trading_harness/data/adapters/alpaca.py`
**Commit:** 354216f
**Applied fix:** At the top of `_on_news()`, extracts `created_at = news.created_at` and applies `created_at = created_at.replace(tzinfo=timezone.utc)` if `created_at.tzinfo is None`. Uses the coerced `created_at` variable throughout the callback (future-news comparison, SystemEvent message, and `NewsEvent.published_at`) instead of the raw `news.created_at`.

---

### CR-04: Non-`missing` `ValidationError` types silently swallowed in `load_settings()`

**Files modified:** `src/trading_harness/config/settings.py`
**Commit:** fc60e26
**Applied fix:** Replaced the narrow `e["type"] == "missing"` filter with a loop over all `exc.errors()` that builds a line per error using the full loc path (`".".join(str(p) for p in e.get("loc", []))`) and the error message and type. The error message header is updated from "missing required settings" to "settings validation error". Input values are intentionally omitted from output to avoid leaking secrets.

---

### WR-03: `AlpacaAdapter` uses private `_run_forever()` without fragility notice

**Files modified:** `src/trading_harness/data/adapters/alpaca.py`
**Commit:** 33c17d9
**Applied fix:** Added a detailed docstring to `run()` flagging `_run_forever()` as a known fragile dependency on private alpaca-py internals referencing issues #193 and #476. Added runtime `hasattr()` guards before calling `_run_forever()` on both `_stock_stream` and `_news_stream` — raises `RuntimeError` with actionable message if the method is removed in a future alpaca-py release.

---

### WR-04: `BinanceAdapter.run()` silent no-op when `symbols=[]`

**Files modified:** `src/trading_harness/data/adapters/binance.py`
**Commit:** a503949
**Applied fix:** Added an explicit `if not symbols:` guard at the top of `run()` that logs a structlog warning (`binance_adapter_no_symbols`) and returns early, making the silent no-op observable.

---

### WR-06: `settings.py` error message uses only `e["loc"][0]`

**Files modified:** `src/trading_harness/config/settings.py`
**Commit:** fc60e26 (same commit as CR-04)
**Applied fix:** WR-06 was resolved as part of the CR-04 fix. The new error handler uses `".".join(str(p) for p in e.get("loc", []))` which joins the full loc tuple for nested fields (e.g., `"risk.max_drawdown_pct"` instead of just `"risk"`).

---

_Fixed: 2026-05-02T00:00:00Z_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 1_

---
status: complete
phase: 02-data-pipeline
source: [02-01-SUMMARY.md, 02-02-SUMMARY.md, 02-03-SUMMARY.md, 02-04-SUMMARY.md, 02-05-SUMMARY.md, 02-06-SUMMARY.md]
started: 2026-05-03T00:00:00Z
updated: 2026-05-03T00:00:00Z
---

## Current Test

[testing complete]

## Tests

### 1. Full test suite passes
expected: Run `uv run pytest tests/ -q` — all 110 tests pass (1 deprecation warning OK)
result: pass

### 2. BarEvent schema has new fields
expected: interval, bar_start_time, source all in BarEvent.model_fields
result: pass

### 3. IndicatorEvent and NewsEvent importable
expected: SystemEventKind.DATA_QUALITY_VIOLATION prints without error
result: pass

### 4. BinanceAdapter emits BarEvent with correct source field
expected: 6/6 tests pass including source="binance" assertion
result: pass

### 5. AlpacaAdapter rejects future-dated news
expected: 6/6 tests pass including test_future_news_rejected
result: pass

### 6. StubNewsAdapter emits deterministic synthetic news
expected: 3/3 tests pass including determinism test
result: pass

### 7. IndicatorEngine suppresses output during warmup then emits
expected: 6/6 tests pass including no-emit-during-warmup and values-after-warmup
result: pass

### 8. DataQualityMonitor halts symbol on anomalous tick (not global bus)
expected: 9/9 tests pass, bus.is_halted stays False after per-symbol violation
result: pass

### 9. IndicatorEngine skips halted symbols (CR-02 fix)
expected: per_symbol_state_isolation test passes
result: pass

### 10. DataPipeline integration: BarEvent triggers IndicatorEvent
expected: 5/5 integration tests pass including end-to-end BarEvent → IndicatorEvent
result: pass

### 11. Stale-feed monitor wired in DataPipeline (CR-01 fix)
expected: stale-feed pipeline test passes confirming _stale_monitor launched
result: pass

### 12. IndicatorSettings configurable via env vars
expected: INDICATORS__SMA_PERIOD=50, RSI_PERIOD=21 → settings reflect values
result: pass

## Summary

total: 12
passed: 12
issues: 0
pending: 0
skipped: 0
blocked: 0

## Gaps

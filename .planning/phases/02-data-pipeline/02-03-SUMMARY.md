---
plan: "02-03"
phase: "02"
subsystem: data-pipeline
tags: [alpaca, stub-news, websocket, adapters, tdd, data-quality, future-news-gating]
dependency_graph:
  requires:
    - "02-01"  # events.py extensions (NewsEvent, SystemEvent, DATA_QUALITY_VIOLATION)
  provides:
    - "AlpacaAdapter (StockDataStream + NewsDataStream)"
    - "StubNewsAdapter (deterministic crypto news)"
  affects:
    - "02-04"  # IndicatorEngine consumes BarEvents from AlpacaAdapter
    - "02-05"  # DataQualityMonitor monitors all BarEvents including Alpaca
tech_stack:
  added:
    - "alpaca-py StockDataStream + NewsDataStream (already in pyproject.toml)"
    - "random.Random(seed) for deterministic stub output"
  patterns:
    - "__new__ skip-init pattern for callback-unit-testing adapter methods"
    - "asyncio.create_task(_run_forever()) instead of .run() (Pitfall 2)"
    - "Fixed-seed PRNG for deterministic test reproducibility"
key_files:
  created:
    - src/trading_harness/data/adapters/__init__.py
    - src/trading_harness/data/adapters/alpaca.py
    - src/trading_harness/data/adapters/stub_news.py
    - tests/data/test_alpaca_adapter.py
    - tests/data/test_stub_news.py
  modified: []
decisions:
  - "Used __new__ skip-init pattern for callback unit tests to avoid real WebSocket construction"
  - "AlpacaAdapter credential guard raises before StockDataStream/NewsDataStream construction (T-02-03-07)"
  - "StubNewsAdapter uses random.Random(seed=42) default for deterministic crypto news (D-08)"
  - "_run_forever() used instead of .run() to avoid asyncio.run() conflict (Pitfall 2)"
  - "source=alpaca appears in both _on_bar and _on_news (bar and news both need source label)"
metrics:
  duration_seconds: 206
  completed_date: "2026-05-03"
  tasks_completed: 2
  files_created: 5
  files_modified: 0
requirements:
  - DATA-01
  - DATA-02
---

# Phase 2 Plan 3: Alpaca and Stub News Adapters Summary

AlpacaAdapter (StockDataStream + NewsDataStream) with D-09 future-news gating and StubNewsAdapter with fixed-seed deterministic crypto headlines; both implemented TDD with 9 passing tests using the `__new__` skip-init callback testing pattern.

## Objective

Implement two adapters that run in parallel with the Binance adapter:
1. **AlpacaAdapter** — equity bars (DATA-01) + news (DATA-02) via alpaca-py WebSocket streams
2. **StubNewsAdapter** — synthetic deterministic crypto news for testing (D-08)

## What Was Built

### AlpacaAdapter (`src/trading_harness/data/adapters/alpaca.py`)

**Constructor signature:**
```python
AlpacaAdapter(bus: EventBus, clock: Clock, settings) -> None
```

**Credential guard** (T-02-03-07): Constructor raises `ValueError("AlpacaAdapter requires ALPACA_API_KEY and ALPACA_API_SECRET in Settings")` before `StockDataStream`/`NewsDataStream` construction when either credential is `None` or empty.

**Bar emission** (`_on_bar`):
- Coerces naive `bar.timestamp` to UTC via `.replace(tzinfo=timezone.utc)` (T-02-03-04)
- Emits `BarEvent(source="alpaca", interval="1m", bar_start_time=ts, timestamp=clock.now())`

**News emission** (`_on_news`) with D-09 future-news gating:
- If `news.created_at > clock.now()`: publishes `SystemEvent(DATA_QUALITY_VIOLATION)`, no `NewsEvent`
- If `news.symbols` is empty: returns silently (T-02-03-05, no crash)
- Otherwise: emits one `NewsEvent(source="alpaca")` per symbol in `news.symbols`

**Pitfall 2 mitigation** in `run()`:
```python
await asyncio.gather(
    asyncio.create_task(self._stock_stream._run_forever()),
    asyncio.create_task(self._news_stream._run_forever()),
)
```
`stream.run()` is NEVER called — it calls `asyncio.run()` internally which conflicts with the existing event loop.

### StubNewsAdapter (`src/trading_harness/data/adapters/stub_news.py`)

**Constructor signature:**
```python
StubNewsAdapter(bus: EventBus, clock: Clock, seed: int = 42) -> None
```

**`emit(symbol: str)` API**: Picks a headline from `_HEADLINE_TEMPLATES` using `random.Random(seed)`, formats it with the symbol, and publishes `NewsEvent(source="stub", published_at=clock.now())`.

Determinism: same `seed` value always produces the same headline sequence for the same symbol. Downstream agents MUST gate on `source="stub"` to avoid treating synthetic data as real signals (T-02-03-06).

## Test Pattern: `__new__` Skip-Init for Callback Unit Tests

To unit-test `_on_bar` and `_on_news` callbacks without establishing a real WebSocket connection:

```python
adapter = AlpacaAdapter.__new__(AlpacaAdapter)  # skip __init__
adapter._bus = bus
adapter._clock = sim_clock
await adapter._on_bar(mock_bar)
```

This avoids patching `StockDataStream`/`NewsDataStream` constructors and keeps tests fast and network-free.

## TDD Gate Compliance

- **RED commit** (`19e3b24`): `test(02-03)` — 9 tests collected, failing
- **GREEN commit** (`5e034fb`): `feat(02-03)` — all 9 tests passing

## Deviations from Plan

None — plan executed exactly as written.

## Known Stubs

None. Both adapters fully implement their specified behavior.

## Threat Surface Scan

No new threat surface beyond what the plan's threat model already covers. All mitigations from the threat register are implemented:
- T-02-03-01: D-09 future-news gating in `_on_news`
- T-02-03-02: credential guard raises fixed message without echoing key value; structlog logs only `headline` and `created_at`
- T-02-03-04: naive timestamp coercion in `_on_bar`
- T-02-03-05: empty symbols early-exit in `_on_news`
- T-02-03-06: `source="stub"` label immutable via frozen Pydantic model
- T-02-03-07: fail-fast `ValueError` before stream construction

## Self-Check: PASSED

| Item | Status |
|------|--------|
| `src/trading_harness/data/adapters/__init__.py` | FOUND |
| `src/trading_harness/data/adapters/alpaca.py` | FOUND |
| `src/trading_harness/data/adapters/stub_news.py` | FOUND |
| `tests/data/test_alpaca_adapter.py` | FOUND |
| `tests/data/test_stub_news.py` | FOUND |
| `.planning/phases/02-data-pipeline/02-03-SUMMARY.md` | FOUND |
| Commit `19e3b24` (RED) | FOUND |
| Commit `5e034fb` (GREEN) | FOUND |

---
phase: 02-data-pipeline
plan: "02-06"
subsystem: data
tags: [asyncio, event-bus, integration, pipeline, composition, pitfall-5, tdd, data-quality, indicators]

# Dependency graph
requires:
  - phase: 02-02
    provides: BinanceAdapter(bus, clock, settings).run(symbols, timeframe)
  - phase: 02-03
    provides: AlpacaAdapter(bus, clock, settings).run(symbols), StubNewsAdapter(bus, clock)
  - phase: 02-04
    provides: IndicatorEngine(bus, settings.indicators) -- subscribes BarEvent, emits IndicatorEvent
  - phase: 02-05
    provides: DataQualityMonitor(bus, clock) -- subscribes BarEvent, emits SystemEvent(DATA_QUALITY_VIOLATION)
  - phase: 02-01
    provides: BarEvent, IndicatorEvent, SystemEvent, SystemEventKind, IndicatorSettings, EventBus

provides:
  - DataPipeline class: composes all Phase 2 components in Pitfall-5-safe order
  - run_adapters=False mode for test-driven synthetic BarEvent publishing
  - stop() for clean adapter task cancellation
  - 5 end-to-end integration tests proving BarEvent flow, quality violation flow, per-symbol isolation

affects:
  - Phase 3 agents: subscribe to IndicatorEvent, gate on quality_monitor.halted_symbols
  - Harness startup: construct DataPipeline, call await pipeline.start()

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Composition pattern: DataPipeline.__init__ wires subscribers; start() defers bus.start()"
    - "Lazy adapter construction: adapters constructed in start() to avoid Alpaca ValueError on missing creds"
    - "run_adapters=False: test helper to drive BarEvents synthetically without WebSocket connections"
    - "TDD integration: RED commit with failing tests, GREEN commit with implementation"

key-files:
  created:
    - src/trading_harness/data/pipeline.py
    - tests/data/test_pipeline_integration.py
  modified:
    - src/trading_harness/data/__init__.py
    - .planning/REQUIREMENTS.md

key-decisions:
  - "Lazy adapter construction in start() avoids AlpacaAdapter ValueError when ALPACA_API_KEY absent"
  - "run_adapters=False pattern enables integration tests without real WebSocket connections"
  - "DataPipeline exposes quality_monitor as public attribute so Phase 3 agents can gate on halted_symbols"
  - "stop() clears _adapter_tasks after cancellation so the list is empty and idempotent"

patterns-established:
  - "Pipeline composition: IndicatorEngine + DataQualityMonitor in __init__, bus.start() in start()"
  - "Integration test pattern: subscribe extra handlers before pipeline.start(), then bus.publish(), then asyncio.sleep()"

requirements-completed:
  - DATA-01
  - DATA-02
  - DATA-03
  - DATA-04

# Metrics
duration: 8min
completed: 2026-05-02
---

# Phase 2 Plan 06: data-pipeline-integration Summary

**DataPipeline composition class wiring BinanceAdapter + AlpacaAdapter (optional) + StubNewsAdapter + IndicatorEngine + DataQualityMonitor in Pitfall-5-safe order; 5 end-to-end integration tests green; DATA-01..04 marked Implemented**

## Performance

- **Duration:** ~8 min
- **Started:** 2026-05-02
- **Completed:** 2026-05-02
- **Tasks:** 3 (TDD RED + GREEN for pipeline, REQUIREMENTS.md update)
- **Files modified:** 4

## Accomplishments

- Implemented `DataPipeline` class that wires all Phase 2 components correctly
- Proved Pitfall-5 ordering via tests: subscribers created before `bus.start()` so consumer tasks receive all events
- 5 integration tests pass: basic start, valid-bar e2e, anomalous-bar violation-only, per-symbol isolation, stop cancels tasks
- REQUIREMENTS.md traceability updated: DATA-01..04 status Pending → Implemented

## DataPipeline API

### Constructor

```python
pipeline = DataPipeline(bus=bus, clock=clock, settings=settings)
```

Immediately creates `IndicatorEngine` and `DataQualityMonitor` (Pitfall 5 — subscribers must register before `bus.start()`). Adapter construction is deferred to `start()`.

Public attributes set at construction:
- `pipeline.indicator_engine` — `IndicatorEngine` instance
- `pipeline.quality_monitor` — `DataQualityMonitor` instance

### start()

```python
await pipeline.start(
    binance_symbols=["BTC/USDT", "ETH/USDT"],
    binance_timeframe="1m",
    alpaca_symbols=["AAPL", "TSLA"],   # skipped if no Alpaca credentials
    stub_news_symbols=["BTC/USDT"],
    run_adapters=True,  # set False in tests
)
```

Calls `await self._bus.start()` first (spawning consumer tasks for all registered subscribers). Then launches adapter `asyncio.Task`s if `run_adapters=True`. Alpaca adapter is silently skipped (with a structlog warning) if `settings.alpaca_api_key` or `settings.alpaca_api_secret` is absent.

### stop()

```python
await pipeline.stop()
```

Cancels all adapter tasks, awaits their cancellation, and clears `_adapter_tasks`.

## Pitfall-5-Safe Composition Ordering

```
DataPipeline.__init__()
   ├── IndicatorEngine(bus, settings.indicators)   ← subscribes @bus.subscribe(BarEvent)
   └── DataQualityMonitor(bus, clock)              ← subscribes @bus.subscribe(BarEvent)

DataPipeline.start()
   ├── await bus.start()                           ← spawns consumer tasks for ALL registered queues
   └── asyncio.create_task(adapter.run(...))       ← adapters can now safely publish
```

The critical invariant: `bus.start()` must be called AFTER all `@bus.subscribe()` registrations. If any subscriber is added after `bus.start()`, its queue never gets a consumer task — events accumulate unprocessed (Pitfall 5).

## Integration Test Pattern

Tests use `run_adapters=False` to drive `BarEvent`s synthetically:

```python
async def test_end_to_end_valid_bar_produces_indicator_event(bus, sim_clock):
    pipeline = DataPipeline(bus=bus, clock=sim_clock, settings=_settings(sma_period=3, rsi_period=3))

    indicators = []
    @bus.subscribe(IndicatorEvent)
    async def i_handler(event): indicators.append(event)

    await pipeline.start(run_adapters=False)  # bus started, no WebSocket connections

    for close in [100.0, 101.0, 102.0, 103.0, 104.0]:
        await bus.publish(_make_bar(close=close))
    await asyncio.sleep(0.1)  # allow consumer tasks to drain queues

    assert len(indicators) > 0
```

Key points:
- Extra subscribers (test handlers) are registered before `pipeline.start()` — they also benefit from Pitfall-5 ordering
- `asyncio.sleep(0.1)` allows async consumer tasks to process queued events
- `_settings(sma_period=3, rsi_period=3)` uses short warmup periods so tests trigger `IndicatorEvent` within 4-5 bars

## Per-Symbol Isolation (D-13)

`test_end_to_end_per_symbol_isolation` verifies:
- 5 valid bars for `BTC/USDT` → `IndicatorEvent`s emitted for `BTC/USDT`
- 1 anomalous bar for `ETH/USDT` → `ETH/USDT` added to `halted_symbols`
- `BTC/USDT` NOT in `halted_symbols` (isolation maintained)
- `bus.is_halted` remains `False` — global kill switch NOT triggered (D-13)

## How Phase 3 Agents Should Consume the Pipeline

```python
# At harness startup (outside agent code)
pipeline = DataPipeline(bus=bus, clock=clock, settings=settings)
await pipeline.start(binance_symbols=["BTC/USDT"], binance_timeframe="1m")

# In agent constructor (subscribe before bus.start — or add to pipeline.__init__)
@bus.subscribe(IndicatorEvent)
async def on_indicator(event: IndicatorEvent):
    if event.symbol in pipeline.quality_monitor.halted_symbols:
        logger.warning("skipping_halted_symbol", symbol=event.symbol)
        return
    # Safe to act on event.values["sma_3"], event.values["rsi_3"], event.values["vwap"]
    await agent.process(event)
```

Gate on `pipeline.quality_monitor.halted_symbols` at event processing time (the set is live).

## REQUIREMENTS.md Update

All four DATA requirements flipped from Pending to Implemented:

| Requirement | Before | After |
|-------------|--------|-------|
| DATA-01 (OHLCV ingestion) | `[ ]` Pending | `[x]` Implemented |
| DATA-02 (news + timestamp gating) | `[ ]` Pending | `[x]` Implemented |
| DATA-03 (technical indicators) | `[ ]` Pending | `[x]` Implemented |
| DATA-04 (data quality) | `[ ]` Pending | `[x]` Implemented |

## TDD Gate Compliance

- RED gate: `test(02-06)` commit `f74c160` — 5 tests collected, all failing with `ModuleNotFoundError`
- GREEN gate: `feat(02-06)` commit `e449943` — all 5 tests pass, 110 total tests pass
- REFACTOR gate: not needed — implementation matched plan spec exactly

## Task Commits

1. **Task 1+2 RED: test_pipeline_integration.py** - `f74c160` (test)
2. **Task 1+2 GREEN: pipeline.py + data/__init__.py** - `e449943` (feat)
3. **Task 3: REQUIREMENTS.md DATA-01..04** - `6cf8860` (feat)

## Files Created/Modified

- `src/trading_harness/data/pipeline.py` — DataPipeline class (new)
- `tests/data/test_pipeline_integration.py` — 5 end-to-end integration tests (new)
- `src/trading_harness/data/__init__.py` — updated module docstring (modified)
- `.planning/REQUIREMENTS.md` — DATA-01..04 marked Implemented (modified)

## Decisions Made

- **Lazy adapter construction**: Alpaca requires credentials at construction time (raises `ValueError`). Deferring to `start()` avoids crashing the pipeline when running crypto-only. The credential check is explicit (`if settings.alpaca_api_key and settings.alpaca_api_secret`), not try/except.
- **`run_adapters=False` parameter**: Makes the integration tests self-contained without mocking WebSocket infrastructure. The flag is clearly named and documented in the docstring.
- **`quality_monitor` as public attribute**: Phase 3 agents need to read `halted_symbols` at event processing time. Making it public avoids requiring a separate dependency injection.
- **`stop()` clears `_adapter_tasks`**: Ensures `stop()` is idempotent — calling it twice doesn't double-await cancelled tasks.

## Deviations from Plan

None — plan executed exactly as written.

## Phase 2 Completion

**Phase 2 is complete.** All four data pipeline requirements are satisfied:
- DATA-01: BinanceAdapter + AlpacaAdapter provide OHLCV from crypto and equities
- DATA-02: AlpacaAdapter gates future-dated news; StubNewsAdapter marks events with `source="stub"`
- DATA-03: IndicatorEngine delivers SMA/RSI/VWAP via IndicatorEvent post-warmup
- DATA-04: DataQualityMonitor detects anomalous ticks, bar gaps, and stale feeds

The harness is ready for `/gsd-verify-work` and Phase 3 planning (agent loop, LLM provider abstraction, single-agent decision cycle, risk engine).

## Known Stubs

None — DataPipeline wires real components. No hardcoded or placeholder values in any event payloads.

## Threat Surface Scan

No new security-relevant surface beyond the plan's threat model. DataPipeline is a composition orchestrator — no new network endpoints, file access, or auth paths introduced. The Alpaca credential gate (T-02-06-02) logs only a reason string, not the key values.

## Self-Check: PASSED

- `src/trading_harness/data/pipeline.py` — FOUND
- `tests/data/test_pipeline_integration.py` — FOUND
- `src/trading_harness/data/__init__.py` (updated) — FOUND
- `.planning/REQUIREMENTS.md` (DATA-01..04 Implemented) — FOUND
- Commit `f74c160` (test RED) — FOUND
- Commit `e449943` (feat GREEN) — FOUND
- Commit `6cf8860` (feat REQUIREMENTS) — FOUND
- All 110 tests PASS (5 integration tests + 105 prior)

---
*Phase: 02-data-pipeline*
*Completed: 2026-05-02*

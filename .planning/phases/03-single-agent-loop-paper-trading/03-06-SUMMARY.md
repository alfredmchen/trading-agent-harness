---
phase: 03-single-agent-loop-paper-trading
plan: "06"
subsystem: trading-pipeline-composition
tags: [integration, composition, traceability, end_to_end, tdd, wave4, AGENT-01, AGENT-02, AGENT-04, RISK-01, RISK-02]
dependency_graph:
  requires:
    - "DataPipeline from trading_harness.data.pipeline (02-06)"
    - "AgentLoop from trading_harness.agents.loop (03-05)"
    - "LLMProvider from trading_harness.agents.llm_provider (03-02)"
    - "RiskEngine from trading_harness.risk.engine (03-03)"
    - "PaperBroker from trading_harness.execution.paper_broker (03-03)"
    - "DecisionLogger from trading_harness.agents.logger (03-04)"
    - "KillSwitch from trading_harness.core.kill_switch (Phase 1)"
  provides:
    - "TradingPipeline from trading_harness.agents.pipeline — single entry point for Phase 3 stack"
    - "End-to-end integration test suite covering all 5 ROADMAP Phase 3 success criteria"
    - "REQUIREMENTS.md traceability: AGENT-01, AGENT-02, AGENT-04, RISK-01, RISK-02 Implemented"
    - "ROADMAP.md: Phase 3 marked complete (6/6 plans)"
  affects:
    - "Phase 4 (Observability): builds query interface on decisions SQLite store (D-16)"
    - "Phase 5 (Live Brokers): composes against TradingPipeline entry point"
tech_stack:
  added: []
  patterns:
    - "Composition pattern: TradingPipeline mirrors DataPipeline construction order (Pitfall 5)"
    - "llm_provider_override kwarg pattern for test injection (avoids real LLM calls)"
    - "monkeypatch.chdir(tmp_path) pattern for _validate_db_path path-traversal tests"
    - "Short indicator period env vars (SMA=2, RSI=2) for fast integration test warmup"
    - "T-03-22: Never log settings object — only state booleans (run_adapters)"
    - "T-03-23: start() opens SQLite first, stop() drains bus first — lifecycle ordering"
key_files:
  created:
    - "src/trading_harness/agents/pipeline.py"
    - "tests/agents/test_trading_pipeline_integration.py"
  modified:
    - ".planning/REQUIREMENTS.md (5 requirements marked Implemented)"
    - ".planning/ROADMAP.md (Phase 3 marked complete, 6 plans listed)"
    - "src/trading_harness/execution/paper_broker.py (Rule 1 fix: _latest_prices dict)"
decisions:
  - "TradingPipeline construction order: KillSwitch → DataPipeline → PaperBroker → RiskEngine → LLMProvider → DecisionLogger → AgentLoop — all before start()"
  - "llm_provider_override kwarg follows established test injection pattern from plan 03-05"
  - "Integration tests use INDICATORS__SMA_PERIOD=2, RSI_PERIOD=2 to complete warmup in 3 bars"
  - "PaperBroker._latest_prices dict added so get_latest_price() works before first position"
metrics:
  duration: "~15 minutes"
  completed: "2026-05-03"
  tasks_completed: 2
  files_modified: 4
  files_created: 2
---

# Phase 03 Plan 06: TradingPipeline Composition + Integration Tests Summary

**One-liner:** TradingPipeline single entry point composes the full Phase 3 stack (DataPipeline + AgentLoop + RiskEngine + PaperBroker + DecisionLogger) with correct Pitfall 5 construction ordering, verified by 5 end-to-end integration tests covering all ROADMAP success criteria.

## Tasks Completed

| Task | Name | Commit (RED) | Commit (GREEN) | Tests |
|------|------|-------------|----------------|-------|
| 1 | TradingPipeline + integration tests | cf008df | 9c04d7c | 5 passing |
| 2 | REQUIREMENTS.md + ROADMAP.md traceability | — | 2f9b488 | — |

Total: 5 new integration tests + 207 existing = 212 tests green.

## TradingPipeline API (for Phase 4)

```python
from trading_harness.agents.pipeline import TradingPipeline

# Construct — all subscribers registered at construction time (Pitfall 5)
pipeline = TradingPipeline(
    bus=bus,
    clock=clock,
    settings=settings,
    llm_provider_override=None,  # inject mock for tests
)

await pipeline.start(run_adapters=True)   # agent_loop.start() FIRST (SQLite), then data_pipeline.start()
# ... trading session runs ...
await pipeline.stop()                     # data_pipeline.stop() FIRST (drain), then agent_loop.stop()
```

### Component wiring

| Component | Class | Construction Order | Subscribers |
|-----------|-------|-------------------|-------------|
| `kill_switch` | `KillSwitch` | 1 | — |
| `data_pipeline` | `DataPipeline` | 2 | BarEvent (quality_monitor), BarEvent (indicator_engine) |
| `paper_broker` | `PaperBroker` | 3 | BarEvent |
| `risk_engine` | `RiskEngine` | 4 | — |
| `llm_provider` | `LLMProvider` | 5 | — |
| `decision_logger` | `DecisionLogger` | 6 | — (opened in start()) |
| `agent_loop` | `AgentLoop` | 7 | IndicatorEvent, NewsEvent |

### start() / stop() lifecycle (T-03-23)

```
start():
  await agent_loop.start()           # opens SQLite connection
  await data_pipeline.start(...)     # starts bus → events begin flowing

stop():
  await data_pipeline.stop()         # cancels adapter tasks → drains in-flight events
  await agent_loop.stop()            # closes SQLite connection after all rows written
```

## Integration Test Coverage

| Test | Phase 3 Success Criterion | Result |
|------|--------------------------|--------|
| `test_full_loop_bar_to_fill_to_decision_row` | SC2 (structured trade signal), SC4 (fill + position), SC5 (decision log) | 5 bars → >=1 FillEvent + >=1 SQLite row |
| `test_risk_rejection_publishes_system_event_no_fill` | SC3 (risk rejection) | size=0.5 > max=0.25 → RISK_VIOLATION + 0 FillEvents |
| `test_provider_swap_no_code_change` | SC1 (provider swap = config only) | openai provider via llm_provider_override constructs |
| `test_halted_symbol_no_decision` | quality_monitor gate | halted symbol → 0 decision rows |
| `test_trading_pipeline_construction_order` | Pitfall 5 | BarEvent, IndicatorEvent, NewsEvent in bus._subscribers at construction |

## Phase 4 Starting Context: SQLite Reasoning Store Schema

Phase 4 (Observability) queries the `decisions` table populated by `DecisionLogger` (plan 03-04):

```sql
-- decisions table (WAL mode, 2 indexes)
SELECT id, ts, symbol, agent_id, snapshot, prompt, llm_response,
       signal, risk_outcome, fill_outcome
FROM decisions
WHERE symbol = 'BTC/USDT'
ORDER BY ts DESC
LIMIT 10;

-- Aggregation queries for OBS-01, OBS-02, OBS-03:
SELECT COUNT(*) FROM decisions WHERE agent_id = 'single-agent-v1';
SELECT ts, risk_outcome, fill_outcome FROM decisions WHERE ts > '2026-05-03';
```

**SQLite path:** `settings.agent.reasoning_db` (default: `data/reasoning.db`)
**Journal mode:** WAL (Pitfall 6 — allows concurrent reads from Phase 4 without blocking writes)
**Indexes:** `idx_decisions_ts` (ts), `idx_decisions_symbol` (symbol)

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] PaperBroker.get_latest_price() returns None before first position**
- **Found during:** Task 1 GREEN — integration test `test_full_loop_bar_to_fill_to_decision_row` showed `no_mid_price_skipping_fill` for all IndicatorEvents
- **Issue:** `get_latest_price()` only returned a price if `symbol in self._positions`. Positions are only created by fills. On first decision cycle, no position exists yet, so `mid_price=None` and the fill was skipped with `no_mid_price` error.
- **Fix:** Added `self._latest_prices: dict[str, float] = {}` dict to PaperBroker. `_on_bar()` always updates `_latest_prices[event.symbol]`. `get_latest_price()` checks `_latest_prices` first (all bars), falls back to `_positions` (fill-generated positions). This ensures the first BUY fill correctly gets a valid `mid_price` from the first BarEvent.
- **Files modified:** `src/trading_harness/execution/paper_broker.py`
- **Commit:** 9c04d7c

**2. [Rule 1 - Bug] Test setup: monkeypatch.chdir(tmp_path) needed for _validate_db_path**
- **Found during:** Task 1 GREEN — `DecisionLogger(_validate_db_path)` rejects paths outside `Path.cwd()`
- **Issue:** pytest's `tmp_path` resolves to `/private/var/folders/...` which is outside the project root. Same pattern as plan 03-04.
- **Fix:** Added `monkeypatch.chdir(tmp_path)` before constructing TradingPipeline in all integration tests that write to SQLite.
- **Files modified:** `tests/agents/test_trading_pipeline_integration.py`
- **Commit:** 9c04d7c

**3. [Rule 1 - Bug] Test setup: halted_symbols is frozenset — must use _halted_symbols**
- **Found during:** Task 1 GREEN — `test_halted_symbol_no_decision` failed with `AttributeError: 'frozenset' object has no attribute 'add'`
- **Issue:** `DataQualityMonitor.halted_symbols` property returns an immutable `frozenset` copy. Tests must use the internal `_halted_symbols` set directly.
- **Fix:** Changed `pipeline.data_pipeline.quality_monitor.halted_symbols.add(...)` to `pipeline.data_pipeline.quality_monitor._halted_symbols.add(...)`.
- **Files modified:** `tests/agents/test_trading_pipeline_integration.py`
- **Commit:** 9c04d7c

**4. [Rule 1 - Bug] IndicatorEngine warmup: short indicator periods needed for fast tests**
- **Found during:** Task 1 GREEN — 5 bars published but no IndicatorEvents produced (default SMA=20, RSI=14 requires 20+ bars for warmup)
- **Fix:** Added `INDICATORS__SMA_PERIOD=2` and `INDICATORS__RSI_PERIOD=2` env var overrides in integration tests so warmup completes after 3 bars.
- **Files modified:** `tests/agents/test_trading_pipeline_integration.py`
- **Commit:** 9c04d7c

## Known Stubs

None. All Phase 3 requirements are fully implemented. No stubs remain.

## Threat Surface Scan

No new external-facing surface introduced. TradingPipeline is an in-process composition class.

T-03-21: All subscribers registered at construction time (BarEvent×3, IndicatorEvent×1, NewsEvent×1) — verified by `test_trading_pipeline_construction_order`.
T-03-22: `self._settings` never logged in pipeline.py; only `run_adapters` boolean logged.
T-03-23: start/stop lifecycle ordering enforced — SQLite opens before bus, bus drains before SQLite closes.

## Self-Check: PASSED

Files verified:
- `src/trading_harness/agents/pipeline.py` — contains `class TradingPipeline`, `self.kill_switch` ×2, `self.data_pipeline` ×4, `self.agent_loop` ×3, `llm_provider_override` ×3, `await self.agent_loop.start` ×1, `await self.data_pipeline.start` ×1
- `tests/agents/test_trading_pipeline_integration.py` — 5 integration tests, all green
- `.planning/REQUIREMENTS.md` — 5 requirements marked `[x]`, 5 rows `Implemented` in traceability table
- `.planning/ROADMAP.md` — Phase 3 `[x]`, 6 plans listed, `6/6 | Complete | 2026-05-03` in progress table

Commits verified:
- cf008df (RED — failing integration tests)
- 9c04d7c (GREEN — TradingPipeline + bug fixes)
- 2f9b488 (docs — REQUIREMENTS.md + ROADMAP.md)
- Full suite: 212 tests green (all Phase 1, 2, 3 plans complete)

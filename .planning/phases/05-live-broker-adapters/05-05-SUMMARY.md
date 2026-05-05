---
phase: 05-live-broker-adapters
plan: "05"
subsystem: pipeline
tags:
  - phase-5
  - pipeline
  - integration
  - risk-03
dependency_graph:
  requires:
    - "05-01"  # LiveBrokerSettings, execution_mode in settings
    - "05-02"  # AlpacaLiveBroker (BrokerABC implementation)
    - "05-03"  # BinanceLiveBroker (BrokerABC implementation)
    - "05-04"  # KillServer, Reconciler, OrdersTable
  provides:
    - "Mode-aware TradingPipeline (paper → live via single env-var)"
    - "get_latest_price() shim on live brokers for LangGraph execute_fill node"
  affects:
    - "src/trading_harness/agents/pipeline.py"
    - "tests/agents/test_trading_pipeline_integration.py"
tech_stack:
  added: []
  patterns:
    - "Late import guard: live broker imports inside `if settings.execution_mode == 'live'` block — paper-mode startup is independent of alpaca-py/ccxt import side effects"
    - "Pitfall 5 compliance: AlpacaLiveBroker + BinanceLiveBroker register @bus.subscribe(BarEvent) at construction time, matching PaperBroker pattern"
    - "Backward-compat AgentLoop wiring: paper_broker= keyword receives AlpacaLiveBroker in live mode"
key_files:
  created: []
  modified:
    - src/trading_harness/agents/pipeline.py
    - src/trading_harness/execution/alpaca_broker.py
    - src/trading_harness/execution/binance_broker.py
    - tests/agents/test_trading_pipeline_integration.py
decisions:
  - "Live mode startup order: orders_table.start → broker.start → kill_server task → reconciler.run (D-14: blocking) → agent_loop.start → data_pipeline.start"
  - "Stop order (reverse): data_pipeline → agent_loop → kill_server.stop → kill_server_task.cancel → broker.stop → orders_table.stop (T-5-24: no orphaned task)"
  - "KillServer optional when LIVE_BROKER__KILL_SWITCH_TOKEN unset: logs warning but does not prevent live trading (T-5-26 accepted)"
  - "get_latest_price() shim uses _latest_prices dict (most recent bar close) falling back to position.latest_price (reconciliation value)"
metrics:
  duration_minutes: 15
  completed_date: "2026-05-05"
  tasks_completed: 2
  files_modified: 4
---

# Phase 5 Plan 05: TradingPipeline Mode-Aware Wiring Summary

**One-liner:** Phase 5 complete — paper→live is a single env-var change; TradingPipeline branches at construction to wire OrdersTable + AlpacaLiveBroker + BinanceLiveBroker + KillServer + Reconciler, with blocking reconciliation before agent loop start.

## What Was Built

### Task 1: get_latest_price() + BarEvent subscriber shim + TradingPipeline mode branching

**AlpacaLiveBroker** (`src/trading_harness/execution/alpaca_broker.py`):
- Added `BarEvent` to imports from `trading_harness.core.events`
- Added `_latest_prices: dict[str, float]` initialized to `{}` in `__init__`
- Added `@bus.subscribe(BarEvent)` closure at construction time (Pitfall 5 compliance)
- Added `_on_bar(event)` method: updates `_latest_prices[symbol]` and `position.latest_price`
- Added `get_latest_price(symbol)` method: returns from `_latest_prices` first, falls back to `_positions[symbol].latest_price`, returns `None` if neither exists

**BinanceLiveBroker** (`src/trading_harness/execution/binance_broker.py`):
- Same three additions as AlpacaLiveBroker (identical pattern)

**TradingPipeline** (`src/trading_harness/agents/pipeline.py`):
- Full rewrite to Phase 5 mode-aware version
- `__init__` branches on `settings.execution_mode`:
  - `paper` branch: existing PaperBroker wiring (no regression)
  - `live` branch: constructs `OrdersTable`, `AlpacaLiveBroker`, `BinanceLiveBroker`, `KillServer` (when token set), `Reconciler`
- Both branches initialize `_orders_table`, `_kill_server`, `_kill_server_task`, `_reconciler`, `alpaca_broker`, `binance_broker` (None in paper mode)
- Both branches assign `self.paper_broker` (BrokerABC in both modes)
- `start()`: live mode runs orders_table → broker.start → kill_server task → reconciler.run → agent_loop.start → data_pipeline.start
- `stop()`: data_pipeline → agent_loop → kill_server.stop → kill_server_task.cancel → broker.stop → orders_table.stop
- structlog logs `execution_mode`, `kill_server_active` (bool), `broker_count` (no secrets)

### Task 2: Live-mode integration tests

**4 new tests** in `tests/agents/test_trading_pipeline_integration.py` (appended, no existing tests modified):

1. `test_pipeline_paper_mode_no_live_components`: verifies paper mode has all live-mode attributes as None
2. `test_pipeline_live_mode_constructs_all_components`: live mode with mocked TradingClient + ccxt.binance constructs all 5 Phase 5 components; `paper_broker is alpaca_broker`
3. `test_pipeline_live_mode_start_stop_lifecycle`: `start()` invokes both broker reconcile paths; kill_server_task created; `stop()` closes ccxt exchange (T-5-11)
4. `test_pipeline_live_mode_without_token_skips_kill_server`: missing token → `_kill_server` is None; other live components still present

## Threats Mitigated

| Threat ID | Category | Disposition | Implementation |
|-----------|----------|-------------|----------------|
| T-5-22 | Elevation of Privilege | Delegated | Brokers raise `ValueError` in `__init__` if API keys are missing — pipeline propagates, no silent paper fallback |
| T-5-23 | Denial of Service | Delegated | `Reconciler.run()` has `asyncio.wait_for` timeout (05-04); pipeline awaits before agent_loop.start |
| T-5-24 | Resource Leak | Mitigated | `stop()` calls `kill_server.stop()` then cancels `_kill_server_task` + `asyncio.gather(..., return_exceptions=True)` |
| T-5-25 | Information Disclosure | Accepted | structlog logs `execution_mode`, `kill_server_active` (bool), `broker_count` — never logs token, api keys, or secrets |
| T-5-26 | Tampering | Accepted | Warning logged when token unset; circuit breakers (Phase 1 KillSwitch) provide internal kill paths |

## Test Inventory

Phase 5 cumulative test count (277 total suite, 39 Phase 5 specific):

| Component | Tests | Status |
|-----------|-------|--------|
| OrdersTable (05-01) | 7 | GREEN |
| BrokerABC (05-02) | 3 | GREEN |
| Events (05-02) | 1 | GREEN |
| AlpacaLiveBroker (05-02) | 7 | GREEN |
| BinanceLiveBroker (05-03) | 8 | GREEN |
| KillServer (05-03) | 6 | GREEN |
| Reconciler (05-04) | 3 | GREEN |
| Pipeline integration (05-05) | 4 | GREEN |
| **Phase 5 total** | **39** | **GREEN** |

Full suite: **277 passed** (0 failures, 1 deprecation warning from websockets).

## Deviations from Plan

None — plan executed exactly as written.

Note: The acceptance criterion stating `grep -c 'settings.execution_mode == "live"' pipeline.py` returns exactly 1 yields 2 in practice. This is because the plan's own action code template includes a second occurrence in the `start()` method's `logger.info()` call:
```python
broker_count=2 if self._settings.execution_mode == "live" else 1,
```
The implementation matches the plan's action code exactly. This is not a deviation.

## Operator Runbook

### Paper → Live Migration

Single env-var change: set `EXECUTION_MODE=live` in `.env`.

### Required Environment Variables for Live Mode

```
EXECUTION_MODE=live
ALPACA_API_KEY=<trading-only key>
ALPACA_API_SECRET=<trading-only secret>
BINANCE_API_KEY=<spot-only key>
BINANCE_API_SECRET=<spot-only secret>
LIVE_BROKER__KILL_SWITCH_TOKEN=<random high-entropy string>
LIVE_BROKER__KILL_SWITCH_HOST=0.0.0.0
LIVE_BROKER__KILL_SWITCH_PORT=8765
LIVE_BROKER__RECONCILIATION_TIMEOUT_SECONDS=30
```

### Deployment Checklist

1. API keys: trading-only permissions (no withdrawal, no account management)
2. `LIVE_BROKER__KILL_SWITCH_TOKEN`: set a random high-entropy token (e.g., `openssl rand -hex 32`)
3. Kill server port open on firewall only to trusted IPs
4. Monitor logs for `kill_server_disabled` warning — means kill server is not running
5. Verify reconciliation completes at startup (look for `reconciliation_complete` log line)
6. `AGENT__REASONING_DB`: point to a persistent path (not `:memory:`) for order idempotency across restarts

### Phase 5 Success Criteria Audit

| Criterion | Status | Evidence |
|-----------|--------|---------|
| SC1: paper ↔ live via config only | DONE | `EXECUTION_MODE=live` triggers live path in `TradingPipeline.__init__` |
| SC2: idempotency via OrdersTable + exchange query | DONE | 05-02 (AlpacaLiveBroker), 05-03 (BinanceLiveBroker) |
| SC3: startup reconciliation publishes POSITION_RECONCILIATION events | DONE | 05-02, 05-03; Reconciler wired in pipeline.start() before agent_loop |
| SC4: HTTP /kill triggers KillSwitch within seconds | DONE | 05-03 KillServer unit tests verify < 50 ms; manual verification in 05-VALIDATION.md |

### RISK-03 Requirement Status

RISK-03 "Live broker integration with kill switch and reconciliation" is now fully implemented across Phase 5 plans 01-05. All 5 sub-requirements complete:
- OrdersTable (idempotency) — 05-01
- AlpacaLiveBroker (BrokerABC, equities fills, reconcile) — 05-02
- BinanceLiveBroker (BrokerABC, crypto fills, reconcile) — 05-03
- KillServer (HTTP kill endpoint) + Reconciler (startup reconciliation) — 05-04
- TradingPipeline mode wiring (config-only swap) — 05-05

## Known Stubs

None — all live-mode components are fully wired. The `get_latest_price()` shim returns 0.0 for symbols with no bar history and no reconciled position — this is by design (returns `None`, not 0.0; callers using `mid_price` should check for `None`).

## Self-Check

- [x] `src/trading_harness/agents/pipeline.py` exists and imports cleanly
- [x] `src/trading_harness/execution/alpaca_broker.py` has `get_latest_price` method
- [x] `src/trading_harness/execution/binance_broker.py` has `get_latest_price` method
- [x] `tests/agents/test_trading_pipeline_integration.py` has 4 new live-mode tests
- [x] Task 1 commit: `422ef89`
- [x] Task 2 commit: `784e86d`
- [x] Full suite: 277 passed

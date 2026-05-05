---
phase: 05-live-broker-adapters
plan: "02"
subsystem: execution
tags:
  - phase-5
  - alpaca
  - live-broker
  - idempotency
  - reconciliation
  - asyncio
dependency_graph:
  requires:
    - 05-01  # broker_abc.py, order_store.py, settings.py, tests/execution/__init__.py
  provides:
    - AlpacaLiveBroker (concrete BrokerABC subclass for live equities trading)
    - GREEN test suite for AlpacaLiveBroker (7 tests)
  affects:
    - src/trading_harness/execution/ (adds alpaca_broker.py)
    - tests/execution/ (replaces RED stubs with GREEN tests)
tech_stack:
  added:
    - alpaca-py 0.43.4 TradingClient (synchronous → wrapped in asyncio.to_thread)
  patterns:
    - asyncio.to_thread wrapper for synchronous SDK calls (T-5-05)
    - client_order_id idempotency check before every submit (D-11)
    - adopt-exchange-state reconciliation with SystemEvent publishing (D-12)
    - INFRA-04 guard-at-construction for API keys
    - UUID-to-str conversion for order.id persistence (Pitfall 8)
    - APIError 404-specific handling with getattr fallback (Pitfall 5)
key_files:
  created:
    - src/trading_harness/execution/alpaca_broker.py  # 289 lines, AlpacaLiveBroker class
  modified:
    - tests/execution/test_alpaca_broker.py  # RED stubs → 7 GREEN tests
decisions:
  - "get_order_by_client_id used for idempotency (not get_order_by_id): client_order_id is deterministically computed from (symbol, timestamp) and survives restarts even if orders table is lost"
  - "APIError.status_code is a read-only property backed by _http_error.response.status_code; tests create APIError via APIError('msg', http_error=mock_http_error) rather than setting status_code directly"
  - "bus.halt() used for test cleanup (not bus.stop() which does not exist on EventBus)"
  - "outer try/except in fill() catches ALL exceptions (returns None) after the _get_order_or_none inner propagation — 422 silences submission but returns None fill"
metrics:
  duration: "~4 minutes"
  completed_date: "2026-05-05"
  tasks_completed: 2
  files_created: 1
  files_modified: 1
requirements:
  - RISK-03
---

# Phase 5 Plan 02: AlpacaLiveBroker Summary

**One-liner:** Live equities broker via alpaca-py TradingClient with asyncio.to_thread wrapping, client_order_id idempotency, and exchange-adopt reconciliation.

## New Module

**`src/trading_harness/execution/alpaca_broker.py`** (289 lines)

Key methods:
- `__init__`: Guards missing ALPACA_API_KEY/SECRET (ValueError), constructs TradingClient(paper=False), initializes empty positions and INITIAL_CAPITAL cash
- `_get_order_or_none(client_order_id)`: asyncio.to_thread wrapper for get_order_by_client_id; returns None on 404, re-raises other APIErrors
- `_submit_order(order_data)`: asyncio.to_thread wrapper for submit_order
- `_get_all_positions()`: asyncio.to_thread wrapper for get_all_positions
- `fill(signal, mid_price)`: HOLD short-circuit → idempotency check → fresh submission → OrdersTable.upsert → FillEvent publish
- `get_positions()`: returns `self._positions`
- `get_portfolio_state()`: returns `PortfolioStateImpl` snapshot (mirrors PaperBroker)
- `reconcile()`: fetches exchange positions, emits SystemEvent(POSITION_RECONCILIATION) for each discrepancy, atomically replaces `self._positions`
- `_compute_qty(signal, mid_price)`: signal.size * portfolio_value / mid_price
- `start()` / `stop()`: structlog lifecycle events only

## Threats Mitigated

| Threat ID | Description | How |
|-----------|-------------|-----|
| T-5-01 | API keys never in structlog output | Logger only receives event types and IDs; test_alpaca_api_key_not_in_logs asserts no "test-alpaca-key" or "test-alpaca-secret" in caplog |
| T-5-04 | Duplicate order submission | get_order_by_client_id called BEFORE every submit_order; idempotency test asserts submit_order.call_count == 0 when existing order found |
| T-5-05 | Sync TradingClient blocking event loop | All 3 TradingClient methods wrapped in asyncio.to_thread (8 occurrences total) |
| T-5-08 | Missing API keys fail-open | ValueError raised before TradingClient construction if either key is None or empty |
| T-5-15 | APIError 422 silently treated as 404 | getattr(e, "status_code", None) == 404 explicitly; test_alpaca_get_order_422_propagates verifies 422 bubbles |

## Test Inventory

7 GREEN tests, 0 skipped:

| Test | Behavior Covered | Threat |
|------|-----------------|--------|
| test_alpaca_init_missing_keys_raises | ValueError on missing ALPACA_API_KEY | T-5-08 |
| test_alpaca_idempotency_existing_order_not_resubmitted | submit_order never called when order exists | T-5-04, D-11 |
| test_alpaca_fresh_submit_uses_asyncio_to_thread | get_order_by_client_id and submit_order both go through asyncio.to_thread | T-5-05 |
| test_alpaca_get_order_422_propagates | Non-404 APIError: no submit, no fill returned | T-5-15, Pitfall 5 |
| test_alpaca_hold_returns_none_no_calls | HOLD direction: no exchange calls at all | — |
| test_alpaca_reconcile_adopts_exchange_state | _positions replaced; SystemEvent(POSITION_RECONCILIATION) published | D-12 |
| test_alpaca_api_key_not_in_logs | caplog has no credential values | T-5-01 |

## Idempotency Contract

- `client_order_id` format: `harness-{symbol}-{int(signal.timestamp.timestamp())}` — deterministic from (symbol, signal timestamp)
- Lookup-before-submit: `get_order_by_client_id(client_order_id)` runs BEFORE every `submit_order`
- If found with `filled_avg_price` and `filled_qty`: return reconstructed FillEvent, no re-submit
- If found but not filled: return None (order pending, no fill event)
- If not found (404): proceed with fresh `MarketOrderRequest` submission
- str(order.id) stored in OrdersTable immediately after submit (UUID Pitfall 8)

## Reconciliation Contract

- On startup: calls `get_all_positions()` via asyncio.to_thread
- Builds `exchange_map: dict[str, Position]` from Alpaca position objects
- For each symbol in exchange_map where local_pos != exchange_pos: publishes `SystemEvent(POSITION_RECONCILIATION)` with local_qty and exchange_qty
- For each symbol in local _positions NOT in exchange: publishes `SystemEvent(POSITION_RECONCILIATION)` noting the drop
- Atomically replaces `self._positions = exchange_map`
- Failures during fetch: logged and returns gracefully (no crash); risk engine bounds losses in that scenario

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] APIError.status_code is a read-only property**
- **Found during:** Task 2 (test implementation)
- **Issue:** The plan's test template used `err.status_code = 404` which fails because `APIError.status_code` is a `@property` backed by `_http_error.response.status_code` (no setter)
- **Fix:** Created `_make_api_error(status_code)` helper that constructs `APIError('test', http_error=mock_http_error)` where `mock_http_error.response.status_code = status_code`
- **Files modified:** tests/execution/test_alpaca_broker.py
- **Commit:** 4d3165a

**2. [Rule 1 - Bug] EventBus has no stop() method**
- **Found during:** Task 2 (test_alpaca_reconcile_adopts_exchange_state execution)
- **Issue:** Plan template used `await bus.stop()` but EventBus only has `start()` and `halt()` (sync) — no async `stop()` method
- **Fix:** Changed `await bus.stop()` to `bus.halt()` in the reconcile test
- **Files modified:** tests/execution/test_alpaca_broker.py
- **Commit:** 4d3165a

## Open Follow-ups

- TradingPipeline integration — handed to plan 05-05 (pipeline wiring with EXECUTION_MODE routing)
- BinanceLiveBroker (plan 05-03) follows same asyncio.to_thread + idempotency pattern
- Reconciler timeout wrapper (plan 05-05) wraps `broker.reconcile()` with asyncio.wait_for

## Known Stubs

None — all methods are fully implemented. The `_positions` dict starts empty and is populated via `reconcile()` on startup (correct behavior — not a stub).

## Threat Flags

None — no new network endpoints or trust boundaries introduced beyond what is already modeled in the plan's threat register. `TradingClient` outbound HTTPS is the pre-existing T-5-05 boundary.

## Self-Check: PASSED

| Check | Result |
|-------|--------|
| src/trading_harness/execution/alpaca_broker.py exists | FOUND |
| tests/execution/test_alpaca_broker.py exists | FOUND |
| .planning/phases/05-live-broker-adapters/05-02-SUMMARY.md exists | FOUND |
| Task 1 commit 714ac46 exists | FOUND |
| Task 2 commit 4d3165a exists | FOUND |

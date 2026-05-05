---
phase: 05-live-broker-adapters
plan: "03"
subsystem: execution
tags:
  - phase-5
  - binance
  - ccxt
  - live-broker
  - idempotency
  - reconciliation
dependency_graph:
  requires:
    - "05-01"  # BrokerABC, OrdersTable, EventBus, settings
    - ccxt.async_support
  provides:
    - BinanceLiveBroker (concrete BrokerABC subclass for live crypto trading)
  affects:
    - src/trading_harness/execution/binance_broker.py
    - tests/execution/test_binance_broker.py
tech_stack:
  added:
    - ccxt.async_support.binance (fully async, no to_thread wrapping)
  patterns:
    - fetch_order-before-create_order idempotency (D-11)
    - fetch_balance reconciliation with avg_entry_price=0.0 limitation (D-12, Pitfall 6)
    - OrderNotFound-only exception catch (Pitfall 4)
    - AsyncMock ccxt exchange patching at ccxt.binance constructor level
key_files:
  created:
    - src/trading_harness/execution/binance_broker.py
    - tests/execution/test_binance_broker.py (replaced RED stubs)
  modified: []
decisions:
  - "bus.halt() (not bus.stop()) used in reconciliation test — EventBus has no stop() method"
  - "avg_entry_price=0.0 on reconciled positions is a documented design limitation (Pitfall 6)"
  - "Stablecoins (USDT/BUSD/USDC/BNB) and ccxt reserved keys excluded from position conversion"
  - "Catch only ccxt.OrderNotFound for idempotency; ccxt.ExchangeError propagates (Pitfall 4, T-5-12)"
metrics:
  duration: "3m 53s"
  completed_date: "2026-05-05"
  tasks_completed: 2
  tasks_total: 2
  files_created: 1
  files_modified: 1
---

# Phase 5 Plan 03: BinanceLiveBroker Summary

**One-liner:** BinanceLiveBroker via ccxt.async_support with deterministic client_order_id idempotency (fetch_order before create_order), stablecoin-excluding reconciliation (avg_entry_price=0.0), and aiohttp session close on stop.

## What Was Built

### New Module: `src/trading_harness/execution/binance_broker.py` (283 lines)

Concrete `BrokerABC` subclass for live Binance spot trading via `ccxt.async_support`.

Key methods:
- `__init__`: Raises `ValueError` if `binance_api_key` or `binance_api_secret` is falsy (T-5-08, INFRA-04)
- `fill(signal, mid_price)`: HOLD short-circuit → idempotency fetch → fresh submit → upsert to OrdersTable → publish FillEvent
- `_fetch_order_or_none(client_order_id, symbol)`: Catches `ccxt.OrderNotFound` only; all other exceptions propagate (Pitfall 4)
- `reconcile()`: Calls `fetch_balance()`, converts non-zero non-stablecoin balances to `Position(avg_entry_price=0.0)`, publishes `SystemEvent(POSITION_RECONCILIATION)` for additions and drops
- `get_positions()`: Returns `self._positions` dict
- `get_portfolio_state()`: Constructs `PortfolioStateImpl` snapshot for RiskEngine
- `start()`: Logs startup
- `stop()`: Awaits `self._exchange.close()` to release aiohttp session (T-5-11)
- `_compute_amount(signal, mid_price)`: Computes base-currency amount from `signal.size` fraction

### Updated Test File: `tests/execution/test_binance_broker.py` (301 lines)

Replaced all 4 Wave 0 `@pytest.mark.skip` stubs with 8 GREEN tests covering:

| Test | Covers |
|------|--------|
| `test_binance_init_missing_keys_raises` | Empty api_key raises ValueError (T-5-08, INFRA-04) |
| `test_binance_order_not_found_triggers_fresh_submit` | OrderNotFound → create_order invoked, order_id persisted to OrdersTable (D-11, T-5-04) |
| `test_binance_existing_order_not_resubmitted` | Existing closed order → FillEvent reconstructed, create_order NOT called (D-11) |
| `test_binance_other_ccxt_errors_propagate_from_fetch` | AuthenticationError in fetch_order → None returned, no submit (Pitfall 4, T-5-12) |
| `test_binance_hold_returns_none_no_calls` | HOLD signal → returns None with zero exchange calls |
| `test_binance_reconcile_adopts_balance_excludes_stablecoins` | BTC/ETH become positions; USDT/BUSD excluded; avg_entry_price=0.0; 2+ SystemEvents (D-12, Pitfall 6) |
| `test_binance_stop_closes_exchange` | stop() calls exchange.close() exactly once (T-5-11) |
| `test_binance_api_key_not_in_logs` | "test-api-key" and "test-api-secret" absent from caplog after full lifecycle (T-5-01) |

## Threats Mitigated

| Threat ID | Mitigation |
|-----------|-----------|
| T-5-01 | API keys never passed to any structlog call; test_binance_api_key_not_in_logs verifies |
| T-5-04 | fetch_order(client_order_id, symbol) runs before every create_order; OrdersTable persists order_id |
| T-5-08 | __init__ raises ValueError if binance_api_key or binance_api_secret is falsy; test verifies |
| T-5-11 | stop() awaits exchange.close(); test_binance_stop_closes_exchange verifies single call |
| T-5-12 | Only ccxt.OrderNotFound caught at lookup; ccxt.AuthenticationError propagates then caught by outer guard, returning None — no spurious submit |
| T-5-14 | OrdersTable.upsert() called immediately after create_order; SQLite WAL durability |

## Idempotency Contract

```
client_order_id = f"harness-{signal.symbol}-{int(signal.timestamp.timestamp())}"
existing = await fetch_order(client_order_id, symbol)  # raises OrderNotFound if absent
if existing and status in ("closed", "filled") and filled and average:
    return reconstructed FillEvent  # no create_order
else:
    order = await create_order(symbol, "market", side, amount, params={"clientOrderId": client_oid})
    await orders_table.upsert(order["id"], ...)
```

Catches ONLY `ccxt.OrderNotFound` — never the broader `ccxt.ExchangeError` (Pitfall 4).

## Reconciliation Contract

```
balance = await fetch_balance()
for currency, info in balance.items():
    if currency in _QUOTE_AND_RESERVED:  # USDT, BUSD, USDC, BNB + ccxt reserved keys
        continue
    if info["total"] > 0:
        positions[f"{currency}/USDT"] = Position(avg_entry_price=0.0)  # Pitfall 6
await bus.publish(SystemEvent(POSITION_RECONCILIATION, ...))  # for each addition and drop
```

Known limitation: `avg_entry_price=0.0` because `fetch_balance()` returns no cost basis (Pitfall 6, D-12). Risk engine computes incorrect unrealized P&L until a fresh fill updates entry price.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Fixed bus.halt() vs bus.stop() in reconciliation test**
- **Found during:** Task 2 (test run)
- **Issue:** Test used `await bus.stop()` which does not exist on `EventBus`. EventBus has `halt()` (sync, no await) to stop event delivery.
- **Fix:** Changed `await bus.stop()` to `bus.halt()` matching the actual `EventBus` API (as used in the Alpaca broker tests).
- **Files modified:** `tests/execution/test_binance_broker.py`
- **Commit:** d9a7230

## Open Follow-Ups

- TradingPipeline integration (plan 05-05) — `BinanceLiveBroker` wired alongside `AlpacaLiveBroker` in live mode; `execution_mode=live` routing in `agents/pipeline.py`
- avg_entry_price=0.0 for reconciled positions is a known limitation — no upstream resolution planned for v1

## Self-Check: PASSED

Files exist:
- `src/trading_harness/execution/binance_broker.py` — FOUND
- `tests/execution/test_binance_broker.py` — FOUND
- `.planning/phases/05-live-broker-adapters/05-03-SUMMARY.md` — FOUND

Commits exist:
- `2bd72f9` — feat(05-03): implement BinanceLiveBroker — FOUND
- `d9a7230` — test(05-03): replace RED stubs with GREEN unit tests — FOUND

Tests: 8 passed, 0 skipped, 0 failed

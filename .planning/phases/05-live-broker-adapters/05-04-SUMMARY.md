---
phase: 05-live-broker-adapters
plan: "04"
subsystem: execution
tags:
  - phase-5
  - kill-switch
  - http
  - reconciliation
  - risk
dependency_graph:
  requires:
    - "05-01"  # BrokerABC contract, aiohttp installed
    - "core/kill_switch.py"  # KillSwitch.trigger() + is_triggered @property
  provides:
    - "src/trading_harness/execution/kill_server.py"
    - "src/trading_harness/execution/reconciler.py"
  affects:
    - "TradingPipeline (plan 05-05 — integration point)"
tech_stack:
  added:
    - "aiohttp 3.13.5 AppRunner + TCPSite pattern (already installed; used directly)"
    - "hmac.compare_digest (stdlib) — constant-time token comparison"
    - "asyncio.wait_for + asyncio.gather — concurrent broker reconcile with timeout"
  patterns:
    - "AppRunner+TCPSite for embedding aiohttp in existing asyncio loop (not web.run_app)"
    - "port=0 ephemeral port via next(iter(runner.sites))._server.sockets[0].getsockname()[1]"
    - "capsys (not caplog) for capturing structlog PrintLoggerFactory output in tests"
    - "await request.read() to trigger client_max_size enforcement before handler logic"
key_files:
  created:
    - src/trading_harness/execution/kill_server.py
    - src/trading_harness/execution/reconciler.py
  modified:
    - tests/execution/test_kill_server.py
    - tests/execution/test_reconciliation.py
decisions:
  - "await request.read() added before token check in _handle_kill so aiohttp enforces client_max_size=1024 (T-5-16); without reading the body the limit is never triggered"
  - "runner.sites is a set in aiohttp 3.13.5 — use next(iter(runner.sites)) not runner.sites[0] for ephemeral port discovery"
  - "structlog defaults to PrintLoggerFactory (stdout), not stdlib logging; caplog cannot capture it — tests use capsys instead"
metrics:
  duration: "~4 minutes"
  completed_date: "2026-05-05"
  tasks_completed: 3
  files_created: 2
  files_modified: 2
  tests_added: 9
  tests_passing: 125
---

# Phase 5 Plan 04: KillServer + Reconciler Summary

KillServer (aiohttp AppRunner+TCPSite, hmac.compare_digest token auth, 1 KB body cap) and Reconciler (asyncio.wait_for timeout wrapper around broker.reconcile() calls) implementing RISK-03 / D-06 / D-07 / D-08 / D-13 / D-14.

## New Modules

### `src/trading_harness/execution/kill_server.py`

Exposes two HTTP endpoints on a configurable host/port:

- **POST /kill** — requires `X-Kill-Token` header; validated via `hmac.compare_digest` (constant-time, T-5-02); calls `KillSwitch.trigger("remote_http")` on match; returns 401 on mismatch without triggering.
- **GET /status** — unauthenticated; returns `{"alive": True, "kill_switch_triggered": <bool>}`.

Security properties:
- `client_max_size=1024` caps request body at 1 KB (T-5-16 / Pitfall 7); enforced by calling `await request.read()` before token check.
- Token never appears in logs — only `host`, `port`, and event names are logged (T-5-17).
- `is_triggered` referenced as a `@property` — no parentheses (T-5-19).

Lifecycle: `AppRunner` + `TCPSite` (not `web.run_app` — that creates its own event loop and conflicts with the existing asyncio loop).

**Operator runbook:**
```bash
# Trigger kill switch remotely
curl -X POST http://host:8765/kill -H "X-Kill-Token: $KILL_SWITCH_TOKEN"

# Check status
curl http://host:8765/status
```

### `src/trading_harness/execution/reconciler.py`

Wraps concurrent `broker.reconcile()` calls with a configurable timeout:

- `asyncio.gather(*[b.reconcile() for b in brokers])` runs all reconciliations concurrently.
- `asyncio.wait_for(..., timeout=float(timeout_seconds))` bounds startup wait.
- On `asyncio.TimeoutError`: logs at `error` level and **returns without raising** (D-14). Trading begins with potentially stale positions; the risk engine bounds losses.
- Empty broker list: logs `reconciliation_skipped` and returns immediately.

## Test Inventory

### `tests/execution/test_kill_server.py` — 6 GREEN tests

| Test | What it verifies |
|------|-----------------|
| `test_kill_with_valid_token` | Correct X-Kill-Token → 200 + KillSwitch.is_triggered True |
| `test_kill_wrong_token_returns_401` | Wrong token → 401, no trigger (T-5-02) |
| `test_kill_missing_token_returns_401` | No header → 401, no trigger |
| `test_status_unauthenticated_returns_alive_and_not_triggered` | GET /status → 200 + correct JSON (D-06) |
| `test_status_reflects_triggered_state` | Status shows triggered=True after manual trigger |
| `test_kill_request_body_size_capped` | 5 KB body → 413 Request Entity Too Large (T-5-16) |

### `tests/execution/test_reconciliation.py` — 3 GREEN tests

| Test | What it verifies |
|------|-----------------|
| `test_reconciler_runs_all_brokers_concurrently` | All 3 brokers' reconcile() called exactly once |
| `test_reconciler_empty_brokers_skips_cleanly` | Empty list → no error |
| `test_reconciler_timeout_logs_error_does_not_raise` | Slow broker → timeout → error logged → no raise (D-14) |

Total: 0 skip markers, 9 new tests, 125 tests passing.

## Threats Mitigated

| Threat ID | Mitigation |
|-----------|------------|
| T-5-02 | `hmac.compare_digest(provided, self._token)` — constant-time, no timing leak |
| T-5-16 | `web.Application(client_max_size=1024)` + `await request.read()` → 413 for >1 KB |
| T-5-17 | Only `host`, `port`, event names logged — token never in structlog calls |
| T-5-19 | `self._kill_switch.is_triggered` (no parens) — @property confirmed in kill_switch.py:44 |
| T-5-20 | `asyncio.wait_for` bounds misbehaving broker.reconcile() hangs at startup |
| T-5-21 | `kill_server_triggered` logged on every successful trigger; `kill_server_unauthorized` on 401 |

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Fixed port=0 ephemeral port discovery — `sites` is a set, not a list**

- **Found during:** Task 3 (test setup for `kill_server` fixture)
- **Issue:** Plan code used `self._runner.sites[0]` but `runner.sites` is a `set` in aiohttp 3.13.5; subscript access raises `TypeError: 'set' object is not subscriptable`
- **Fix:** Changed to `next(iter(self._runner.sites), None)` then checked `._server.sockets[0].getsockname()[1]`
- **Files modified:** `src/trading_harness/execution/kill_server.py`
- **Commit:** 4443661

**2. [Rule 1 - Bug] Added `await request.read()` to trigger client_max_size enforcement**

- **Found during:** Task 3 (`test_kill_request_body_size_capped` got 200 instead of 413)
- **Issue:** aiohttp only enforces `client_max_size=1024` when the request body is actually read in the handler. Since `_handle_kill` only checked headers without reading the body, large bodies were silently accepted.
- **Fix:** Added `await request.read()` at the start of `_handle_kill` before token validation. Body content is discarded; the read purely enforces the size limit.
- **Files modified:** `src/trading_harness/execution/kill_server.py`
- **Commit:** 4443661

**3. [Rule 1 - Bug] Use `capsys` instead of `caplog` for structlog output capture**

- **Found during:** Task 3 (`test_reconciler_timeout_logs_error_does_not_raise` assertion failed despite log appearing on stdout)
- **Issue:** structlog defaults to `PrintLoggerFactory` (writes to stdout), not Python stdlib logging. `caplog` captures stdlib logging records only — structlog output bypasses it.
- **Fix:** Changed test to use `capsys` and assert `"reconciliation_timeout" in captured.out`
- **Files modified:** `tests/execution/test_reconciliation.py`
- **Commit:** 4443661

## Open Follow-ups

- **TradingPipeline integration (plan 05-05):** `KillServer` and `Reconciler` need to be wired into `TradingPipeline.start()` / `TradingPipeline.stop()`. The reconciler should only run for live brokers (D-13). The kill server should be started as a background task before the agent loop begins.

## Self-Check: PASSED

All created files found on disk:
- FOUND: src/trading_harness/execution/kill_server.py
- FOUND: src/trading_harness/execution/reconciler.py
- FOUND: tests/execution/test_kill_server.py
- FOUND: tests/execution/test_reconciliation.py
- FOUND: .planning/phases/05-live-broker-adapters/05-04-SUMMARY.md

All commits verified:
- FOUND: bcda4a2 (Task 1 — KillServer)
- FOUND: ef94fc8 (Task 2 — Reconciler)
- FOUND: 4443661 (Task 3 — GREEN tests)

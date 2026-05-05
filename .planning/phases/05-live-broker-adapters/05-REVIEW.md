---
phase: 05-live-broker-adapters
reviewed: 2026-05-04T00:00:00Z
depth: standard
files_reviewed: 18
files_reviewed_list:
  - src/trading_harness/agents/pipeline.py
  - src/trading_harness/config/settings.py
  - src/trading_harness/core/events.py
  - src/trading_harness/execution/alpaca_broker.py
  - src/trading_harness/execution/binance_broker.py
  - src/trading_harness/execution/broker_abc.py
  - src/trading_harness/execution/kill_server.py
  - src/trading_harness/execution/order_store.py
  - src/trading_harness/execution/paper_broker.py
  - src/trading_harness/execution/reconciler.py
  - tests/agents/test_trading_pipeline_integration.py
  - tests/core/test_events.py
  - tests/execution/test_alpaca_broker.py
  - tests/execution/test_binance_broker.py
  - tests/execution/test_broker_abc.py
  - tests/execution/test_kill_server.py
  - tests/execution/test_order_store.py
  - tests/execution/test_reconciliation.py
findings:
  critical: 4
  warning: 7
  info: 3
  total: 14
status: issues_found
---

# Phase 05: Code Review Report

**Reviewed:** 2026-05-04T00:00:00Z
**Depth:** standard
**Files Reviewed:** 18
**Status:** issues_found

## Summary

Phase 5 introduces live broker adapters (Alpaca equities via alpaca-py, Binance crypto via ccxt async), an HTTP kill server, an SQLite order idempotency store, a startup reconciler, and a mode-aware `TradingPipeline`. The architecture is structurally sound — key requirements (asyncio.to_thread wrapping, constant-time token comparison, parameterized SQL, idempotency checks) are correctly implemented.

Four blockers were found, covering a security misconfiguration (kill server binding to all interfaces by default), a real-money risk from the live broker never being validated to use paper mode, a position/cash state corruption in both live brokers after fills, and a data integrity issue in the order store. Seven warnings cover additional correctness risks in reconciliation, idempotency key collisions, ordering of teardown, and missing validation.

---

## Critical Issues

### CR-01: Kill Server Binds to 0.0.0.0 by Default — Exposed on All Network Interfaces

**File:** `src/trading_harness/config/settings.py:170`
**Issue:** `kill_switch_host` defaults to `"0.0.0.0"`, meaning the kill server listens on ALL network interfaces, including any external-facing NIC. The only protection is a single bearer token delivered in an HTTP header. An attacker on any network that can reach the host (cloud VMs are frequently on shared networks) can probe and brute-force the endpoint. The token length and entropy are not enforced anywhere; a weak token combined with external exposure is a RISK-03 violation. CLAUDE.md explicitly states "Kill switch and circuit breakers are prerequisites for any live trading."

**Fix:** Change the default to `"127.0.0.1"` so the server binds to loopback only. Operators who genuinely need external access must explicitly set `LIVE_BROKER__KILL_SWITCH_HOST=0.0.0.0` in their env.

```python
# settings.py line 170
kill_switch_host: str = Field(default="127.0.0.1")
```

Add a minimum token length validator to `LiveBrokerSettings`:
```python
from pydantic import field_validator

@field_validator("kill_switch_token")
@classmethod
def _token_length(cls, v: Optional[str]) -> Optional[str]:
    if v is not None and len(v) < 32:
        raise ValueError("kill_switch_token must be at least 32 characters")
    return v
```

---

### CR-02: Live Brokers Never Update _cash or _positions After a Fill — Portfolio State Silently Stale

**File:** `src/trading_harness/execution/alpaca_broker.py:108-196`, `src/trading_harness/execution/binance_broker.py:100-186`
**Issue:** Both `AlpacaLiveBroker.fill()` and `BinanceLiveBroker.fill()` submit orders to the exchange and publish `FillEvent`, but neither updates `self._cash`, `self._positions`, or `self._realized_pnl_today` after a fill. Contrast with `PaperBroker.fill()`, which carefully calls `_update_position_buy` / `_update_position_sell` and adjusts `self._cash`.

The consequence: after the very first BUY fill, `get_portfolio_state()` still reflects `_cash = INITIAL_CAPITAL` and zero positions. `_compute_qty` / `_compute_amount` will compute subsequent order sizes against phantom capital, potentially submitting orders for more capital than actually available. The risk engine's `position_pct` check will also read 0% for all positions, bypassing the `max_position_pct` circuit breaker permanently in live mode.

**Fix:** After a successful fill, update internal state identically to `PaperBroker`:

```python
# In AlpacaLiveBroker.fill(), after publishing FillEvent:
notional = filled_qty * fill_price
if signal.direction == "BUY":
    self._update_position_buy(signal.symbol, filled_qty, fill_price)
    self._cash -= notional
else:  # SELL
    if signal.symbol in self._positions:
        avg_entry = self._positions[signal.symbol].avg_entry_price
        self._realized_pnl_today += (fill_price - avg_entry) * filled_qty
    self._update_position_sell(signal.symbol, filled_qty)
    self._cash += notional
```

Add `_update_position_buy` and `_update_position_sell` helpers (mirroring `PaperBroker`) to both live brokers, or extract them into a shared mixin.

---

### CR-03: Idempotency Key Collision Between BUY and SELL for Same Symbol in Same Second

**File:** `src/trading_harness/execution/alpaca_broker.py:122`, `src/trading_harness/execution/binance_broker.py:114`
**Issue:** The client order ID is `f"harness-{signal.symbol}-{int(signal.timestamp.timestamp())}"`. If an agent emits a BUY and a SELL for the same symbol within the same clock second (e.g., during rapid signal turnaround, or if `Clock` has second-level resolution), both orders receive an identical `client_order_id`. The second submit will match the first order on the exchange's idempotency lookup and return the existing order as if it were already filled — silently executing the wrong side or quantity.

Additionally, there is no `side` component in the key. Two BUY signals for the same symbol one second apart have different keys, but a BUY followed immediately by a SELL collide.

**Fix:** Include the direction in the key to prevent same-symbol cross-side collision, and consider microsecond precision:

```python
client_oid = (
    f"harness-{signal.symbol}-{signal.direction}-"
    f"{int(signal.timestamp.timestamp() * 1_000_000)}"
)
```

Also validate the key is within Alpaca's 48-character limit and Binance's client order ID constraints.

---

### CR-04: INSERT OR REPLACE Resets submitted_at on Status Updates — Audit Trail Destroyed

**File:** `src/trading_harness/execution/order_store.py:90-103`
**Issue:** `upsert()` uses `INSERT OR REPLACE`, which SQLite implements as DELETE + INSERT. Every call — including status updates (e.g., changing `"submitted"` to `"filled"`) — deletes the old row and inserts a new one with `submitted_at = datetime.now(tz=timezone.utc)`. The original submission timestamp is permanently lost.

The OrdersTable is described as an audit trail for idempotency recovery. If the process crashes and restarts, `submitted_at` will reflect the restart time, not the original submission time. For regulatory and debugging purposes this is a data integrity failure.

**Fix:** Use `INSERT OR IGNORE` for the initial insert and a separate `UPDATE` for status changes, or use `INSERT ... ON CONFLICT(order_id) DO UPDATE SET status=excluded.status` (SQLite upsert syntax) to preserve `submitted_at`:

```python
await self._conn.execute(
    "INSERT INTO orders "
    "(order_id, symbol, side, quantity, status, submitted_at, exchange) "
    "VALUES (?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(order_id) DO UPDATE SET "
    "  status=excluded.status, "
    "  quantity=excluded.quantity",
    (order_id, symbol, side, quantity, status,
     datetime.now(tz=timezone.utc).isoformat(), exchange),
)
```

---

## Warnings

### WR-01: BinanceLiveBroker Reconciled Positions Have latest_price=0.0 — Risk Engine Position Cap Is Bypassed

**File:** `src/trading_harness/execution/binance_broker.py:239`
**Issue:** After `reconcile()`, all positions have `latest_price=0.0` (documented as Pitfall 6 for `avg_entry_price`, but `latest_price` has the same flaw). `PortfolioStateImpl.position_pct()` computes `notional / portfolio_value` where `notional = quantity * latest_price`. With `latest_price=0.0`, every reconciled position reports `position_pct=0.0`, making the `max_position_pct` check ineffective until a BarEvent arrives for that symbol.

In a gap scenario (no new bars before the first trade), the risk engine will approve an order that exceeds the position cap.

**Fix:** After reconciliation, attempt to populate `latest_price` from `fetch_ticker()` for each reconciled position, falling back to `0.0` only on error:

```python
for symbol, pos in exchange_map.items():
    try:
        ticker = await self._exchange.fetch_ticker(symbol)
        pos.latest_price = float(ticker.get("last") or 0.0)
    except Exception:
        pass  # Pitfall 6 extended: log warning but proceed
```

---

### WR-02: AlpacaLiveBroker Accepts SELL Signals Without Checking for Existing Position

**File:** `src/trading_harness/execution/alpaca_broker.py:151`
**Issue:** `AlpacaLiveBroker.fill()` does not check whether a position exists before placing a SELL order. `PaperBroker.fill()` explicitly rejects SELL for symbols with no open position (line 142 of paper_broker.py). On a live account, submitting a SELL with no position is a short-sell order — this could open an unintended short position depending on the account's margin/options permissions. On a paper-restricted Alpaca account it would return a 422 error (which is swallowed and returns `None`), but on a live margin-enabled account it silently opens a short.

`BinanceLiveBroker` has the same issue but Binance spot does not support shorting, so it would produce an exchange error rather than a position — still undesirable behavior.

**Fix:** Add position guard matching PaperBroker:

```python
# In AlpacaLiveBroker.fill(), before the idempotency check:
if signal.direction == "SELL" and signal.symbol not in self._positions:
    logger.warning("alpaca_sell_without_position_rejected", symbol=signal.symbol)
    return None
```

---

### WR-03: stop() Calls kill_server.stop() Before Cancelling kill_server_task — Double-Stop Race

**File:** `src/trading_harness/agents/pipeline.py:172-175`
**Issue:** In `stop()`, `await self._kill_server.stop()` is called first (line 172), which calls `runner.cleanup()` and shuts down the HTTP server. Then `self._kill_server_task.cancel()` is called (line 174). The task is running `await self._kill_server.start()`, which itself called `await site.start()` and returned. After `runner.cleanup()`, `self._kill_server.start()` has already returned, so the task is likely already in a completed state. However, if `start()` is modified in the future to loop or block, there will be a sequencing issue. More concretely: the task should be cancelled first (to stop any pending `start()` iteration), and then `stop()` called.

Additionally, if `_kill_server.stop()` raises an exception, `_kill_server_task.cancel()` and the subsequent `gather()` are never reached, leaving the task unreferenced and leaking resources.

**Fix:** Reverse the order and guard:

```python
if self._kill_server_task is not None:
    self._kill_server_task.cancel()
    await asyncio.gather(self._kill_server_task, return_exceptions=True)
if self._kill_server is not None:
    await self._kill_server.stop()
```

---

### WR-04: execution_mode Has No Value Constraint — Silently Activates Paper Mode for Typos

**File:** `src/trading_harness/config/settings.py:230-233`
**Issue:** `execution_mode` is declared as `str` with no `Literal`, `pattern`, or `field_validator`. If the operator sets `EXECUTION_MODE=liv` (typo), the harness silently falls through to the `else` branch in `TradingPipeline.__init__()` and runs in paper mode with no error. In a live-trading deployment this means real signals are silently discarded rather than sent to the exchange.

**Fix:** Use `Literal` or a validator:

```python
from typing import Literal
execution_mode: Literal["paper", "live"] = Field(
    default="paper",
    description="paper | live — selects broker at startup",
)
```

---

### WR-05: Reconciler Uses asyncio.wait_for(gather(...)) — Cancelled Tasks May Continue Running

**File:** `src/trading_harness/execution/reconciler.py:37-39`
**Issue:** `asyncio.wait_for(asyncio.gather(*coros), timeout=...)` creates coroutines passed directly to `gather`. When the timeout fires, `wait_for` cancels the `gather` coroutine, which sends `CancelledError` to the currently-awaited inner coroutine. However, the other tasks that have already been wrapped inside `gather` may not be cancelled promptly — `gather` schedules them as Tasks internally, and cancellation propagation depends on the asyncio version. In Python 3.11+, cancelled `gather` cancels all child tasks; in 3.10 and earlier this is not guaranteed.

More critically: after the timeout the `Reconciler.run()` returns, but one or more `broker.reconcile()` coroutines may still be running as orphaned tasks in the background, potentially mutating `self._positions` after `run()` has returned and trading has started.

**Fix:** Explicitly create tasks so they can be cancelled reliably:

```python
tasks = [asyncio.create_task(b.reconcile()) for b in self._brokers]
try:
    await asyncio.wait_for(asyncio.gather(*tasks), timeout=float(self._timeout_seconds))
except asyncio.TimeoutError:
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    logger.error(...)
    return
```

---

### WR-06: KillServer Uses Private aiohttp Internals for Port Discovery

**File:** `src/trading_harness/execution/kill_server.py:101-105`
**Issue:** Port discovery when `port=0` accesses `first_site._server.sockets` — `_server` is a private attribute of `aiohttp.web.TCPSite` with no stability guarantee. This pattern will silently break on aiohttp version upgrades. If `_server` is `None` or the attribute is renamed, `self._port` stays `0`, causing test failures and potentially confusing operators.

**Fix:** Use the public API. In aiohttp 3.x, `TCPSite` exposes `site.name` which includes the bound address, or capture the socket before passing it to `TCPSite`:

```python
import socket
if self._port == 0:
    sock = socket.socket()
    sock.bind((self._host, 0))
    self._port = sock.getsockname()[1]
    sock.close()
    site = web.TCPSite(self._runner, self._host, self._port)
else:
    site = web.TCPSite(self._runner, self._host, self._port)
await site.start()
```

---

### WR-07: Live Mode Binance Signals Routed Only Through AlpacaLiveBroker — BinanceLiveBroker Fills Never Executed by AgentLoop

**File:** `src/trading_harness/agents/pipeline.py:88`
**Issue:** In live mode, `self.paper_broker = self.alpaca_broker`, and `AgentLoop` is wired with `paper_broker=self.paper_broker`. This means ALL fills from the agent loop — including signals for crypto symbols like `BTC/USDT` — are routed through `AlpacaLiveBroker`. `BinanceLiveBroker` is constructed and reconciled but never receives `fill()` calls from the agent loop. It only subscribes to `BarEvent` for price tracking.

This is potentially by design (the comment says "AgentLoop wiring: still uses keyword `paper_broker=` for backward compat"), but it is undocumented whether BTC/USDT signals are intentionally routed through Alpaca (which does not support crypto in the same way as Binance), and it means `BinanceLiveBroker` never executes any trades. If this is a known architectural limitation it should be explicitly documented and a test should assert it. If it is a bug, the AgentLoop needs a routing layer that selects the broker based on the symbol's exchange.

**Fix (if by design):** Add a prominent comment and an assertion test. **Fix (if a bug):** Implement a broker routing layer:

```python
# In live mode, route by symbol:
class BrokerRouter(BrokerABC):
    def __init__(self, alpaca: BrokerABC, binance: BrokerABC):
        self._alpaca = alpaca
        self._binance = binance

    async def fill(self, signal, mid_price):
        if "/" in signal.symbol:  # crypto pairs use / notation
            return await self._binance.fill(signal, mid_price)
        return await self._alpaca.fill(signal, mid_price)
```

---

## Info

### IN-01: OrdersTable.upsert() Does Not Expose a Status-Update-Only Path

**File:** `src/trading_harness/execution/order_store.py:77`
**Issue:** As noted in CR-04, every call to `upsert()` rewrites all fields including `submitted_at`. Even if CR-04's INSERT-ON-CONFLICT fix is adopted, there is no API for callers to do a targeted `status`-only update (e.g., from `"submitted"` to `"filled"` after a post-reconciliation check). This forces callers to pass all fields redundantly on status updates.

**Fix:** Add an `update_status(order_id, status)` method or document that `upsert()` is insert-only.

---

### IN-02: Flaky Integration Tests Use Fixed Sleep Durations

**File:** `tests/agents/test_trading_pipeline_integration.py:141,144,215`
**Issue:** Tests publish BarEvents and then `await asyncio.sleep(0.3)` to allow the indicator engine and agent loop to process. On slow CI machines or under load, 300 ms may be insufficient, causing sporadic failures. The tests do not use event-driven synchronization (e.g., an `asyncio.Event` set when a fill is published).

**Fix:** Subscribe to `FillEvent` before publishing bars and use `asyncio.wait_for` with a generous timeout on a `Future` that is resolved by the subscriber:

```python
fill_future = asyncio.get_event_loop().create_future()

@bus.subscribe(FillEvent)
async def _on_fill(event):
    if not fill_future.done():
        fill_future.set_result(event)

# ... publish bars ...
await asyncio.wait_for(fill_future, timeout=5.0)
```

---

### IN-03: Commented-Out `if TYPE_CHECKING` Block in paper_broker.py

**File:** `src/trading_harness/execution/paper_broker.py:24-25`
**Issue:** Lines 24-25 are:
```python
if TYPE_CHECKING:
    pass
```
This is dead code — a `TYPE_CHECKING` block containing only `pass` does nothing. It is likely a leftover from a refactor where imports were moved out of the guard.

**Fix:** Remove the `TYPE_CHECKING` block and the `TYPE_CHECKING` import from `typing`.

---

_Reviewed: 2026-05-04T00:00:00Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_

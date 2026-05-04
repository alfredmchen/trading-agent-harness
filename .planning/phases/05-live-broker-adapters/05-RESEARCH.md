# Phase 5: Live Broker Adapters - Research

**Researched:** 2026-05-03
**Domain:** Exchange connectivity (alpaca-py, ccxt), aiohttp HTTP server, SQLite idempotency, BrokerABC design
**Confidence:** HIGH (all API shapes verified against installed packages; library behavior confirmed by introspection)

---

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

- **D-01:** `EXECUTION_MODE=paper|live` env var selects broker at `TradingPipeline` startup — no code change to swap modes.
- **D-02:** `BrokerABC` with at minimum `fill()` and `get_positions()`. `PaperBroker` retrofitted to implement it.
- **D-03:** Crypto live broker targets Binance via ccxt (already installed for Phase 2 OHLCV).
- **D-04:** API keys are trading-only — withdrawal permissions explicitly disabled. Deployment requirement, not code enforcement. Document in `.env.example`.
- **D-05:** Credentials follow INFRA-04 — env-only. `ALPACA_API_KEY/SECRET` already stubbed in Settings. `BINANCE_API_KEY/SECRET` already required. `KILL_SWITCH_TOKEN` added as Optional.
- **D-06:** HTTP server (aiohttp): `POST /kill` (X-Kill-Token auth), `GET /status` (unauthenticated). Runs as asyncio background task.
- **D-07:** Auth is static `X-Kill-Token` header. 401 on wrong/missing token.
- **D-08:** Bind address configurable — `KILL_SWITCH_HOST` (default `0.0.0.0`) / `KILL_SWITCH_PORT` (default `8765`).
- **D-09:** Telegram bot deferred.
- **D-10:** SQLite `orders` table in same DB as `decisions` (`AGENT__REASONING_DB`). Schema: `order_id TEXT PRIMARY KEY, symbol TEXT, side TEXT, quantity REAL, status TEXT, submitted_at TEXT, exchange TEXT`.
- **D-11:** Idempotency flow: query exchange by `order_id` first; submit only if not found.
- **D-12:** Reconciliation adopts exchange state; logs `SystemEvent(kind=POSITION_RECONCILIATION)`.
- **D-13:** Reconcile only active broker; paper mode skips.
- **D-14:** Reconciliation blocking on startup; timeout configurable (default 30 s).

### Claude's Discretion

None documented in CONTEXT.md.

### Deferred Ideas (OUT OF SCOPE)

- Telegram bot kill switch
- Multi-exchange routing
- Backtesting mode (`EXECUTION_MODE=backtest`)
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| RISK-03 | Harness connects to live brokers (Alpaca equities, ccxt crypto) and routes approved orders to real markets — requires kill switch and risk engine active | BrokerABC interface, AlpacaLiveBroker (asyncio.to_thread wrapping sync TradingClient), BinanceLiveBroker (ccxt.async_support), HTTP kill server (aiohttp AppRunner+TCPSite), SQLite orders table (idempotency), startup reconciliation |
</phase_requirements>

---

## Summary

Phase 5 wires the harness to real exchanges. The key findings that affect planning:

**alpaca-py TradingClient is synchronous.** `submit_order()`, `get_order_by_id()`, and `get_all_positions()` are all blocking HTTP calls. The harness runs a single asyncio event loop; any blocking call will stall it. Every call to `TradingClient` must be wrapped with `asyncio.to_thread()`. There is no `AsyncTradingClient` in alpaca-py 0.43.4. [VERIFIED: introspection of installed alpaca-py 0.43.4]

**ccxt async_support Binance is fully async.** `create_order()`, `fetch_order()`, and `fetch_balance()` are all coroutines in `ccxt.async_support`. Use `import ccxt.async_support as ccxt` — the same import already used in `BinanceAdapter`. Rate limiting is enabled by default (50 ms minimum between requests). [VERIFIED: introspection of installed ccxt 4.5.51]

**aiohttp is already installed (3.13.5 as ccxt transitive dep).** The HTTP kill server does not require adding a new dependency — just declare it in `pyproject.toml` as a direct dep to make the requirement explicit and pin-safe. The `AppRunner + TCPSite` pattern is the correct way to run an aiohttp server alongside an existing asyncio event loop without blocking it. [VERIFIED: introspection, Context7 docs]

**`SystemEventKind.POSITION_RECONCILIATION` does not exist yet** — must be added to `events.py` as part of this phase. The existing `SystemEventKind` enum currently has six values (STARTUP, SHUTDOWN, KILL_SWITCH_TRIGGERED, CIRCUIT_BREAKER_TRIGGERED, DATA_QUALITY_VIOLATION, RISK_VIOLATION). [VERIFIED: reading src/trading_harness/core/events.py]

**Primary recommendation:** Implement `AlpacaLiveBroker` with `asyncio.to_thread()` wrappers around every TradingClient call. Use `ccxt.async_support` natively for `BinanceLiveBroker`. Run the HTTP server via `AppRunner + TCPSite` as a persistent background asyncio Task. Token comparison must use `hmac.compare_digest()`.

---

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| BrokerABC interface | API / Backend | — | Defines the contract between TradingPipeline and all broker implementations |
| AlpacaLiveBroker (equities fills) | API / Backend | — | All exchange I/O lives in the backend execution layer; PaperBroker follows the same pattern |
| BinanceLiveBroker (crypto fills) | API / Backend | — | ccxt async calls are backend concerns; no frontend involvement |
| HTTP kill server | API / Backend | — | Receives external operator signals, calls KillSwitch.trigger() — no UI layer |
| SQLite orders table (idempotency) | Database / Storage | — | Persistent cross-restart state, same DB as decisions table |
| Position reconciliation | API / Backend | Database / Storage | Fetch from exchange (backend), compare to DB/in-memory (storage) |
| Mode switching (EXECUTION_MODE) | API / Backend | — | Consumed by TradingPipeline at startup, not at request time |

---

## Standard Stack

### Core (all already installed)

| Library | Installed Version | Purpose | Source |
|---------|-------------------|---------|--------|
| alpaca-py | 0.43.4 | `TradingClient` for equities order submission and position fetch | [VERIFIED: `uv run python -c "import alpaca; print(alpaca.__version__)"`] |
| ccxt | 4.5.51 | `ccxt.async_support.binance` for crypto order submission and balance fetch | [VERIFIED: `uv run python -c "import ccxt; print(ccxt.__version__)"`] |
| aiohttp | 3.13.5 | HTTP kill server (`AppRunner + TCPSite`) | [VERIFIED: `uv run python -c "import aiohttp; print(aiohttp.__version__)"` — pulled in by ccxt dependency] |
| aiosqlite | 0.22.1 | Async SQLite for `orders` table (same pattern as `DecisionLogger`) | [VERIFIED: `uv run python -c "import aiosqlite; print(aiosqlite.__version__)"`] |

### Supporting (stdlib)

| Library | Purpose |
|---------|---------|
| `asyncio.to_thread` | Wrap synchronous `TradingClient` calls in a thread pool so they don't block the event loop. Available in Python 3.9+; project requires 3.11+. [VERIFIED: `hasattr(asyncio, 'to_thread')`] |
| `hmac.compare_digest` | Constant-time comparison of kill switch tokens — prevents timing attacks. Available in stdlib. [VERIFIED] |
| `concurrent.futures.TimeoutError` | Raised by `asyncio.wait_for()` when reconciliation exceeds configured timeout. |

### New Direct Dependency to Declare

`aiohttp` must be added to `pyproject.toml` as a direct dependency (currently only transitive via ccxt). This makes the version requirement explicit and survives future ccxt refactors.

```bash
uv add aiohttp
```

---

## Architecture Patterns

### System Architecture Diagram

```
TradingPipeline.start()
  │
  ├─── EXECUTION_MODE=paper  ──────────────────► PaperBroker (in-memory, no reconcile)
  │
  └─── EXECUTION_MODE=live
         │
         ├── asyncio.create_task(KillServer.start())
         │     └── aiohttp AppRunner + TCPSite
         │           POST /kill   ──► hmac.compare_digest(token) ──► KillSwitch.trigger()
         │           GET  /status ──► {"alive": true, "kill_switch_triggered": false}
         │
         ├── AlpacaLiveBroker.reconcile()  ─────────────────────────────────────────────┐
         │     asyncio.to_thread(client.get_all_positions)                              │
         │     compare to _positions ──► adopt exchange state                          │
         │     log SystemEvent(POSITION_RECONCILIATION)  ─────────────────────────────►│
         │                                                                              │
         ├── BinanceLiveBroker.reconcile()                                             EventBus
         │     await exchange.fetch_balance()                                           │
         │     iterate non-zero totals ──► compare to _positions                       │
         │     log SystemEvent(POSITION_RECONCILIATION)  ─────────────────────────────►│
         │                                                                              │
         └── agent loop begins ───────────────────────────────────────────────────────►│
               TradeSignal ──► RiskEngine ──► broker.fill(signal, mid_price)           │
                                                │                                      │
                         ┌──────────────────────┴────────────────────────┐             │
                         │                                               │             │
                   AlpacaLiveBroker.fill()                  BinanceLiveBroker.fill()   │
                         │                                               │             │
                  1. query orders table (idempotency)         1. query orders table    │
                  2. asyncio.to_thread(                        2. await fetch_order()  │
                       client.get_order_by_id)                   ──► if found: return  │
                  3. if not found:                            3. if not found:         │
                       asyncio.to_thread(                         await create_order() │
                         client.submit_order)                  4. upsert orders table  │
                  4. upsert orders table                       5. await FillEvent ────►│
                  5. publish FillEvent ──────────────────────────────────────────────►│
```

### Recommended Project Structure

```
src/trading_harness/
├── execution/
│   ├── broker_abc.py          # BrokerABC abstract base class
│   ├── paper_broker.py        # Retrofitted to implement BrokerABC (existing)
│   ├── alpaca_live_broker.py  # AlpacaLiveBroker
│   ├── binance_live_broker.py # BinanceLiveBroker
│   └── orders_table.py        # OrdersTable (async SQLite, same pattern as DecisionLogger)
├── core/
│   ├── events.py              # Add POSITION_RECONCILIATION to SystemEventKind (existing)
│   └── kill_switch.py         # Existing — HTTP server calls .trigger() on this
├── http/
│   └── kill_server.py         # KillServer (aiohttp AppRunner + TCPSite)
└── config/
    └── settings.py            # Add LiveBrokerSettings sub-model, EXECUTION_MODE enum
```

### Pattern 1: BrokerABC Interface

**What:** Abstract base class with exactly the methods PaperBroker already implements.
**When to use:** TradingPipeline is typed as `BrokerABC`; all three brokers implement it.

```python
# Source: introspection of paper_broker.py + decisions D-02
from abc import ABC, abstractmethod
from trading_harness.core.events import FillEvent, TradeSignal
from trading_harness.execution.paper_broker import Position

class BrokerABC(ABC):
    @abstractmethod
    async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
        """Submit or simulate a fill. Returns FillEvent or None (HOLD/reject)."""

    @abstractmethod
    def get_positions(self) -> dict[str, Position]:
        """Return current harness-internal position map."""

    async def start(self) -> None:  # optional lifecycle hook
        pass

    async def stop(self) -> None:
        pass

    async def reconcile(self) -> None:  # called by TradingPipeline before loop
        pass
```

Note: `PaperBroker` currently has `get_portfolio_state()` not `get_positions()`. The retrofit task must add `get_positions()` returning `self._positions`. The ABC also needs `get_portfolio_state()` if `RiskEngine` is typed against it — check `risk/engine.py` to confirm scope.

### Pattern 2: AlpacaLiveBroker — Sync-to-Async Wrapping

**What:** Every `TradingClient` call must be wrapped with `asyncio.to_thread()`.
**Why:** `TradingClient` is synchronous HTTP (confirmed by introspection). Calling it directly in an async context blocks the event loop.

```python
# Source: [VERIFIED: inspect.iscoroutinefunction(TradingClient.submit_order) == False]
# Source: [CITED: asyncio docs https://docs.python.org/3/library/asyncio-eventloop.html#asyncio.loop.run_in_executor]

import asyncio
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import MarketOrderRequest
from alpaca.trading.enums import OrderSide, TimeInForce
from alpaca.common.exceptions import APIError

class AlpacaLiveBroker(BrokerABC):

    def __init__(self, settings) -> None:
        self._client = TradingClient(
            api_key=settings.live_broker.alpaca_api_key,
            secret_key=settings.live_broker.alpaca_api_secret,
            paper=False,   # live trading
        )

    async def _get_order_or_none(self, order_id: str):
        """Return Order if found, None if 404."""
        try:
            return await asyncio.to_thread(self._client.get_order_by_id, order_id)
        except APIError as e:
            if e.status_code == 404:
                return None
            raise

    async def _get_all_positions(self):
        return await asyncio.to_thread(self._client.get_all_positions)

    async def _submit_order(self, order_data):
        return await asyncio.to_thread(self._client.submit_order, order_data=order_data)
```

**Order submission flow for equities:**

```python
from alpaca.trading.requests import MarketOrderRequest
from alpaca.trading.enums import OrderSide, TimeInForce

order_data = MarketOrderRequest(
    symbol="AAPL",
    qty=10,                      # base qty; use notional= for dollar amount
    side=OrderSide.BUY,
    time_in_force=TimeInForce.DAY,
    client_order_id=client_oid,  # set to harness order_id for idempotency
)
order = await asyncio.to_thread(client.submit_order, order_data=order_data)
# order.id is UUID; order.status is OrderStatus enum; order.filled_avg_price is Optional[float|str]
```

**Position response fields** (from `alpaca.trading.models.Position`):
- `position.symbol` — e.g. `"AAPL"`
- `position.qty` — string or float (cast to float)
- `position.avg_entry_price` — string or float (cast to float)
- `position.current_price` — string or float

[VERIFIED: `Position.model_fields` introspection on alpaca-py 0.43.4]

### Pattern 3: BinanceLiveBroker — ccxt.async_support

**What:** Fully async via `ccxt.async_support`. Same exchange instance as `BinanceAdapter` in Phase 2, but used for order execution not OHLCV streaming.
**Important:** Spot balance from `fetch_balance()` — iterate currencies with `total > 0` to derive positions.

```python
# Source: [VERIFIED: ccxt.async_support.binance.create_order is coroutinefunction]
# Source: [CITED: https://github.com/ccxt/ccxt/wiki/Manual - Balance Structure]

import ccxt.async_support as ccxt

class BinanceLiveBroker(BrokerABC):

    def __init__(self, settings) -> None:
        self._exchange = ccxt.binance({
            "apiKey": settings.live_broker.binance_api_key,
            "secret": settings.live_broker.binance_api_secret,
            "enableRateLimit": True,   # already default — explicit for clarity
            "options": {"defaultType": "spot"},
        })

    async def _submit_market_order(self, symbol: str, side: str, amount: float):
        # side: 'buy' | 'sell'
        order = await self._exchange.create_order(symbol, "market", side, amount)
        # order['id']: str, order['status']: str, order['filled']: float, order['average']: float
        return order

    async def _fetch_order(self, order_id: str, symbol: str):
        try:
            return await self._exchange.fetch_order(order_id, symbol)
        except ccxt.OrderNotFound:
            return None

    async def _get_balances(self):
        balance = await self._exchange.fetch_balance()
        # Returns dict: {currency: {free, used, total}, 'free': {...}, 'used': {...}, 'total': {...}}
        return {
            currency: info
            for currency, info in balance.items()
            if isinstance(info, dict) and info.get("total", 0) > 0
            and currency not in ("free", "used", "total", "debt", "info", "timestamp", "datetime")
        }

    async def stop(self) -> None:
        await self._exchange.close()
```

**ccxt create_order response fields** (from `ccxt.base.types.Order`):
- `order['id']` — `Optional[str]`
- `order['status']` — `Optional[str]` — `"open"`, `"closed"`, `"canceled"`, `"expired"`
- `order['filled']` — base quantity filled
- `order['average']` — average fill price
- `order['symbol']` — e.g. `"BTC/USDT"`

[VERIFIED: `ccxt.base.types.Order.__annotations__` introspection on ccxt 4.5.51]

### Pattern 4: aiohttp Kill Server — AppRunner + TCPSite

**What:** Run aiohttp alongside an existing asyncio event loop without blocking it. `web.run_app()` is wrong here — it creates its own event loop. Use `AppRunner + TCPSite` instead.

```python
# Source: [CITED: https://github.com/aio-libs/aiohttp/blob/master/docs/web_advanced.md]
import hmac
from aiohttp import web

class KillServer:
    def __init__(self, kill_switch, token: str, host: str = "0.0.0.0", port: int = 8765):
        self._kill_switch = kill_switch
        self._token = token
        self._host = host
        self._port = port
        self._runner: web.AppRunner | None = None

    def _build_app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/kill", self._handle_kill)
        app.router.add_get("/status", self._handle_status)
        return app

    async def _handle_kill(self, request: web.Request) -> web.Response:
        provided = request.headers.get("X-Kill-Token", "")
        # Constant-time comparison prevents timing attacks (D-07)
        if not hmac.compare_digest(provided, self._token):
            return web.json_response({"error": "unauthorized"}, status=401)
        self._kill_switch.trigger("remote_http")
        return web.json_response({"status": "triggered"})

    async def _handle_status(self, request: web.Request) -> web.Response:
        return web.json_response({
            "alive": True,
            "kill_switch_triggered": self._kill_switch.is_triggered,
        })

    async def start(self) -> None:
        app = self._build_app()
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self._host, self._port)
        await site.start()

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()
```

**Integration in TradingPipeline:**

```python
# TradingPipeline.start() — kill server runs as a background task
self._kill_server_task = asyncio.create_task(self._kill_server.start())
# TradingPipeline.stop()
await self._kill_server.stop()
if self._kill_server_task:
    self._kill_server_task.cancel()
    await asyncio.gather(self._kill_server_task, return_exceptions=True)
```

Note: `KillSwitch.is_triggered` is a `@property` (not `is_triggered()`) — confirmed by reading `kill_switch.py`. HTTP handler must call `self._kill_switch.is_triggered` without parentheses.

### Pattern 5: OrdersTable — SQLite Idempotency

**What:** Persistent order log in the same DB as `decisions`. Uses identical lifecycle pattern to `DecisionLogger` (WAL mode, persistent connection, `CREATE IF NOT EXISTS`).

```python
# Source: established pattern from src/trading_harness/agents/logger.py

CREATE_ORDERS_TABLE = """
CREATE TABLE IF NOT EXISTS orders (
    order_id     TEXT PRIMARY KEY,
    symbol       TEXT NOT NULL,
    side         TEXT NOT NULL,
    quantity     REAL NOT NULL,
    status       TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    exchange     TEXT NOT NULL
)
"""

class OrdersTable:
    def __init__(self, db_path: str) -> None: ...

    async def start(self) -> None:
        self._conn = await aiosqlite.connect(db_path)
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute(CREATE_ORDERS_TABLE)
        await self._conn.commit()

    async def upsert(self, order_id, symbol, side, quantity, status, exchange) -> None:
        await self._conn.execute(
            "INSERT OR REPLACE INTO orders VALUES (?,?,?,?,?,?,?)",
            (order_id, symbol, side, quantity, status,
             datetime.now(tz=timezone.utc).isoformat(), exchange)
        )
        await self._conn.commit()

    async def exists(self, order_id: str) -> bool:
        row = await self._conn.execute_fetchall(
            "SELECT 1 FROM orders WHERE order_id=?", (order_id,)
        )
        return bool(row)
```

**Migration note:** The `decisions` DB may already exist with only the `decisions` table. `CREATE TABLE IF NOT EXISTS` is safe — it is a no-op if the table exists. No migration script needed.

### Pattern 6: Position Reconciliation

**Alpaca reconciliation:**

```python
# Source: [VERIFIED: alpaca-py Position.model_fields — qty, avg_entry_price, symbol, current_price]
async def reconcile(self) -> None:
    exchange_positions = await self._get_all_positions()
    exchange_map = {
        p.symbol: Position(
            symbol=p.symbol,
            quantity=float(p.qty),
            avg_entry_price=float(p.avg_entry_price),
            latest_price=float(p.current_price or p.avg_entry_price),
        )
        for p in exchange_positions
    }
    # Adopt exchange state (D-12); log discrepancies
    for symbol, ex_pos in exchange_map.items():
        local_pos = self._positions.get(symbol)
        if local_pos != ex_pos:
            await self._bus.publish(SystemEvent(
                kind=SystemEventKind.POSITION_RECONCILIATION,
                message=f"Adopted exchange state for {symbol}: "
                        f"local_qty={getattr(local_pos, 'quantity', None)} "
                        f"exchange_qty={ex_pos.quantity}",
            ))
    self._positions = exchange_map
```

**Binance spot reconciliation:**

```python
# ccxt fetch_balance returns {currency: {free, used, total}, ...}
# For spot, non-zero total = open position (typically in base currency)
async def reconcile(self) -> None:
    balance = await self._exchange.fetch_balance()
    exchange_map: dict[str, Position] = {}
    for currency, info in balance.items():
        if isinstance(info, dict) and info.get("total", 0) > 0:
            # Skip stable/quote currencies (USDT, BUSD, etc.) — only track base assets
            if currency in ("USDT", "BUSD", "USDC", "BNB"):  # configurable
                continue
            # Construct synthetic symbol (base/USDT) for internal tracking
            symbol = f"{currency}/USDT"
            exchange_map[symbol] = Position(
                symbol=symbol,
                quantity=info["total"],
                avg_entry_price=0.0,   # fetch_balance doesn't return avg entry
                latest_price=0.0,      # will be updated on next BarEvent
            )
    self._positions = exchange_map
```

**Caveat:** `fetch_balance()` does not return `avg_entry_price` for spot positions. Binance reconciliation cannot reconstruct cost basis. Reconciled positions will have `avg_entry_price=0.0`. This is a known limitation — log it clearly. Future work can use trade history to reconstruct cost basis.

**Reconciliation timeout wrapper (D-14):**

```python
# TradingPipeline.start()
try:
    await asyncio.wait_for(
        asyncio.gather(
            self._alpaca_broker.reconcile(),
            self._binance_broker.reconcile(),
        ),
        timeout=settings.live_broker.reconciliation_timeout_seconds,  # default 30
    )
except asyncio.TimeoutError:
    logger.error("reconciliation_timeout", timeout=30)
    # Do NOT raise — proceed with potentially stale positions, risk engine will bound losses
```

### Anti-Patterns to Avoid

- **Calling `TradingClient` methods directly in async code:** Blocks the event loop. Always use `asyncio.to_thread()`.
- **Using `web.run_app()` for the kill server:** Creates its own event loop and will conflict. Use `AppRunner + TCPSite`.
- **Using `==` for token comparison:** `if token == provided_token` is vulnerable to timing attacks. Always use `hmac.compare_digest()`.
- **Logging `settings.live_broker.*` fields:** API keys must never appear in logs. Follow INFRA-04: never log the Settings object or its children (established pattern in `settings.py`).
- **Not calling `await exchange.close()` on BinanceLiveBroker shutdown:** ccxt holds a session; not closing it causes ResourceWarning and may leak connections.
- **Querying orders table and then the exchange separately without an in-process lock:** If two fills race (unlikely in single-agent loop but possible with retries), two queries could both find "not found" before either inserts. Mitigate with `INSERT OR REPLACE` — the unique primary key constraint prevents duplicate submissions at the DB level.
- **Forgetting that `Order.id` from alpaca-py is a `UUID` object:** Must be `str(order.id)` when storing in SQLite or comparing strings.

---

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Constant-time token comparison | `if token == request_token` | `hmac.compare_digest()` | Timing attack: string `==` short-circuits on first mismatch character, leaking token length/prefix info |
| Thread-safe async-sync bridging | Thread + Queue + asyncio.Future | `asyncio.to_thread()` | Python 3.9+ stdlib, tested, correct cancellation semantics |
| HTTP server lifecycle | Raw `asyncio` socket management | `aiohttp AppRunner + TCPSite` | Handles HTTP/1.1 keepalive, partial reads, connection cleanup |
| Idempotency via in-memory set | `seen_order_ids: set[str]` in RAM | SQLite `orders` table | Doesn't survive process restart — precisely when retry-on-crash matters |
| Exchange reconnection logic | `while True: try/except sleep` | ccxt built-in `enableRateLimit` + retry | ccxt handles rate limit backoff; broker reconnect logic adds complexity for marginal gain |

---

## Runtime State Inventory

> This phase is not a rename/refactor phase. However, the orders table IS new persistent state that must be initialized.

| Category | Items Found | Action Required |
|----------|-------------|-----------------|
| Stored data | `decisions` table in `data/reasoning.db` (if DB exists from prior runs) — no `orders` table yet | `CREATE TABLE IF NOT EXISTS orders` in `OrdersTable.start()` — safe no-op if table already exists |
| Live service config | No external services pre-configured for Phase 5 features | None — new phase |
| OS-registered state | None | None |
| Secrets/env vars | `ALPACA_API_KEY`, `ALPACA_API_SECRET` already in Settings (Optional[str]). `KILL_SWITCH_TOKEN`, `KILL_SWITCH_HOST`, `KILL_SWITCH_PORT` are new. | Add to Settings in `LiveBrokerSettings` sub-model; update `.env.example` |
| Build artifacts | None | None |

---

## Common Pitfalls

### Pitfall 1: Calling Synchronous alpaca-py in Async Context

**What goes wrong:** `TradingClient.submit_order()` is a blocking synchronous HTTP call. Awaiting it directly or calling it without `asyncio.to_thread()` will block the event loop, freezing all other asyncio tasks (kill server, bar events, etc.) for the duration of the HTTP round trip (typically 50–500 ms).
**Why it happens:** alpaca-py has no `AsyncTradingClient`. The existing `AlpacaAdapter` works around a different alpaca-py issue (`_run_forever()` hack) — the live broker faces the sync/async mismatch directly.
**How to avoid:** Wrap every `TradingClient` call: `await asyncio.to_thread(client.submit_order, order_data=order_data)`.
**Warning signs:** Other asyncio tasks (BarEvent processing, kill server requests) show increased latency during order submission.

### Pitfall 2: Token Comparison Timing Attack on Kill Server

**What goes wrong:** Using `if provided_token == self._token` leaks information about the secret via response latency — a timing attack can recover the token byte-by-byte.
**Why it happens:** Python's `str.__eq__` short-circuits on the first mismatched character, making comparisons faster for wrong tokens that share no prefix.
**How to avoid:** Always use `hmac.compare_digest(provided, self._token)`. Both arguments must be the same type (both `str` or both `bytes`).
**Warning signs:** None at runtime — this is a security design flaw, not a runtime error.

### Pitfall 3: POSITION_RECONCILIATION Missing from SystemEventKind

**What goes wrong:** Publishing `SystemEvent(kind=SystemEventKind.POSITION_RECONCILIATION, ...)` raises `AttributeError` because the enum value doesn't exist yet.
**Why it happens:** `events.py` was written through Phase 4 without Phase 5's new event kind.
**How to avoid:** Add `POSITION_RECONCILIATION = "position_reconciliation"` to `SystemEventKind` in `events.py` as Wave 0 / first task.
**Warning signs:** `AttributeError: 'POSITION_RECONCILIATION' is not a valid SystemEventKind`.

### Pitfall 4: ccxt OrderNotFound vs Generic ExchangeError

**What goes wrong:** Catching `ccxt.ExchangeError` for "order not found" will also catch network errors, authentication failures, and rate limit errors — incorrectly treating them as "order not found, submit fresh".
**Why it happens:** `ccxt.OrderNotFound` is a subclass of `ccxt.ExchangeError`. Catching the broad parent swallows unrelated errors.
**How to avoid:** Catch `ccxt.OrderNotFound` specifically for the idempotency check. Let `ccxt.ExchangeError` and other exceptions propagate.
**Warning signs:** Orders silently double-submitted after authentication errors.

### Pitfall 5: alpaca-py APIError 404 vs Other Status Codes

**What goes wrong:** `APIError` is raised for all HTTP errors (auth failures → 403, validation errors → 422, not just 404). Catching all `APIError` in `get_order_by_id` as "not found" will misinterpret auth failures as "order not found" and submit a fresh order.
**How to avoid:** Check `e.status_code == 404` before returning `None`. Re-raise for all other status codes.
**Warning signs:** Order submitted successfully but reconciliation later shows double position.

### Pitfall 6: Binance spot fetch_balance Does Not Return avg_entry_price

**What goes wrong:** Assuming `fetch_balance()` returns cost basis or average entry price for positions. It only returns `free`, `used`, `total` quantities per currency.
**Why it happens:** ccxt unified balance interface only covers quantity, not trade history. Avg entry is in trade history, not the balance endpoint.
**How to avoid:** Set `avg_entry_price=0.0` on reconciled Binance positions and document this clearly. Do not compute P&L for reconciled Binance positions until an actual fill updates `avg_entry_price`.
**Warning signs:** Risk engine shows incorrect unrealized P&L for crypto positions after restart.

### Pitfall 7: aiohttp Client Request Size DoS

**What goes wrong:** An attacker sends a `POST /kill` with a large body (e.g., 100 MB), exhausting memory before the token check executes.
**How to avoid:** Set `client_max_size` on `web.Application`:
```python
app = web.Application(client_max_size=1024)  # 1 KB max — kill request body is tiny
```
**Warning signs:** Memory spike on `/kill` requests before 401 response.

### Pitfall 8: Order ID Type Mismatch (UUID vs str)

**What goes wrong:** `alpaca.trading.models.Order.id` is a Python `uuid.UUID` object. SQLite `TEXT` column and string comparisons will fail or silently mismatch if UUID objects are inserted without `str()` conversion.
**How to avoid:** Always `str(order.id)` before storing in SQLite or using in string comparisons.
**Warning signs:** Idempotency check always returns "not found" even though the order was submitted.

---

## Code Examples

Verified patterns from official sources and introspection:

### AlpacaLiveBroker — Full Idempotency Flow

```python
# Source: [VERIFIED: alpaca-py 0.43.4 introspection + Context7 /alpacahq/alpaca-py]
async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
    if signal.direction == "HOLD":
        return None

    # Generate a deterministic client_order_id from the signal
    # (use UUID or hash of signal fields for deduplication)
    client_oid = f"harness-{signal.symbol}-{signal.timestamp.timestamp():.0f}"

    # D-11: query exchange first
    existing = await self._get_order_or_none(client_oid)
    if existing is not None:
        logger.info("alpaca_order_already_exists", order_id=client_oid, status=str(existing.status))
        # Reconstruct FillEvent from existing order if filled
        if existing.filled_avg_price and existing.filled_qty:
            return FillEvent(
                symbol=signal.symbol,
                direction=signal.direction,
                quantity=float(existing.filled_qty),
                fill_price=float(existing.filled_avg_price),
            )
        return None

    # Submit fresh
    side = OrderSide.BUY if signal.direction == "BUY" else OrderSide.SELL
    order_data = MarketOrderRequest(
        symbol=signal.symbol,
        qty=self._compute_qty(signal, mid_price),
        side=side,
        time_in_force=TimeInForce.DAY,
        client_order_id=client_oid,
    )
    order = await asyncio.to_thread(self._client.submit_order, order_data=order_data)

    # Persist to orders table
    await self._orders_table.upsert(
        order_id=str(order.id),
        symbol=signal.symbol,
        side=signal.direction,
        quantity=float(order.qty or 0),
        status=str(order.status),
        exchange="alpaca",
    )
    # Publish FillEvent and return
    ...
```

### BinanceLiveBroker — Market Order with Idempotency

```python
# Source: [VERIFIED: ccxt 4.5.51 async_support introspection + Context7 /ccxt/ccxt]
async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
    if signal.direction == "HOLD":
        return None

    # Check orders table first (survives restart)
    existing_in_db = await self._orders_table.exists(client_oid)
    if existing_in_db:
        # Try to fetch from exchange by stored order_id
        ...

    # D-11: fetch from exchange by order_id
    existing = await self._fetch_order(stored_order_id, signal.symbol)
    if existing is not None:
        # Order already on exchange — do not re-submit
        ...

    # Submit fresh
    side = "buy" if signal.direction == "BUY" else "sell"
    amount = self._compute_amount(signal, mid_price)
    order = await self._exchange.create_order(signal.symbol, "market", side, amount)
    # order['id']: str, order['filled']: float, order['average']: float
    await self._orders_table.upsert(order_id=order["id"], ..., exchange="binance")
    ...
```

### aiohttp Kill Server — Minimal Complete Example

```python
# Source: [CITED: https://github.com/aio-libs/aiohttp/blob/master/docs/web_advanced.md]
# Source: [VERIFIED: aiohttp 3.13.5 web.AppRunner, web.TCPSite, web.Application]
import hmac
from aiohttp import web

async def start_kill_server(kill_switch, token, host, port):
    app = web.Application(client_max_size=1024)  # 1 KB max body (Pitfall 7)

    async def handle_kill(request):
        provided = request.headers.get("X-Kill-Token", "")
        if not hmac.compare_digest(provided, token):
            return web.json_response({"error": "unauthorized"}, status=401)
        kill_switch.trigger("remote_http")
        return web.json_response({"status": "triggered"})

    async def handle_status(request):
        return web.json_response({
            "alive": True,
            "kill_switch_triggered": kill_switch.is_triggered,  # property, no ()
        })

    app.router.add_post("/kill", handle_kill)
    app.router.add_get("/status", handle_status)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()
    return runner  # caller must call runner.cleanup() on shutdown
```

### LiveBrokerSettings Sub-Model

```python
# Source: established pattern from ObservabilitySettings in settings.py
class LiveBrokerSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    alpaca_api_key: Optional[str] = Field(default=None, description="INFRA-04")
    alpaca_api_secret: Optional[str] = Field(default=None, description="INFRA-04")
    kill_switch_token: Optional[str] = Field(default=None, description="INFRA-04")
    kill_switch_host: str = Field(default="0.0.0.0")
    kill_switch_port: int = Field(default=8765)
    reconciliation_timeout_seconds: int = Field(default=30)

class Settings(BaseSettings):
    ...
    live_broker: LiveBrokerSettings = Field(default_factory=LiveBrokerSettings)
    execution_mode: str = Field(default="paper", description="paper | live")
```

Note: `BINANCE_API_KEY` and `BINANCE_API_SECRET` are already required top-level fields in `Settings` (not Optional). They stay there — `LiveBrokerSettings` does not duplicate them. Alpaca keys move from top-level Optional fields to `LiveBrokerSettings` (or stay top-level to avoid breaking existing tests — verify with planner).

---

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `alpaca-trade-api` (deprecated) | `alpaca-py` | Alpaca deprecated old SDK ~2023 | alpaca-py is the required library; old SDK is unmaintained |
| `ccxt` (sync) | `ccxt.async_support` | ccxt bundled async since v3+ | Must use `ccxt.async_support` (or `ccxt.pro`) for async event loops |
| `web.run_app()` for embedded servers | `AppRunner + TCPSite` | aiohttp 3.x | `run_app()` creates its own loop — unusable when embedding in existing asyncio app |

**Deprecated/outdated:**
- `alpaca-trade-api`: Do not use. Officially deprecated by Alpaca.
- `ccxt.pro` (separate package, v3 era): Bundled into main `ccxt` package as of v4; import as `ccxt.pro` or `ccxt.async_support` from the same package.

---

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | `KillSwitch.is_triggered` is a `@property` (no parentheses) | Pattern 4, Code Examples | `kill_switch.is_triggered` would return the bound method object (truthy), not the bool — status endpoint always returns `triggered: true` |
| A2 | Binance spot `fetch_balance` excludes stablecoin positions using a hardcoded filter list | Pattern 3, Pitfall 6 | If user holds meaningful USDT as a non-position asset, filtering it is correct. If user expects USDT tracked as a position, this will miss it. |
| A3 | `client_order_id` on alpaca-py `MarketOrderRequest` is the field to use for idempotency (vs the exchange-assigned `order.id`) | Pattern 3, Code Examples | alpaca-py may enforce uniqueness on `client_order_id` — submitting same CID twice returns an error rather than the existing order. Verify in alpaca docs. |

A1 can be verified by inspection: `kill_switch.py` line 46 shows `@property def is_triggered`. [VERIFIED]
A2 is a design choice documented in the plan.
A3 should be verified before implementation. The D-11 flow queries `get_order_by_id` using the exchange-assigned ID stored in the `orders` table — if the local table is lost, fallback is to not have a `client_order_id` to query. Consider using `client_order_id` as primary idempotency key and accepting that alpaca may reject a second submission with the same CID as a feature, not a bug.

---

## Open Questions (RESOLVED)

1. **Does `PaperBroker.get_portfolio_state()` need to be replaced by `get_positions()`?**
   - What we know: `BrokerABC` requires `get_positions()`. `PaperBroker` currently has `get_portfolio_state()` which returns a `PortfolioStateImpl`. `RiskEngine` may be typed against `PortfolioState` protocol (check `risk/engine.py`).
   - What's unclear: Whether `get_positions()` and `get_portfolio_state()` are separate requirements or if the ABC should include both.
   - Recommendation: Add both to the ABC; `get_positions()` returns `dict[str, Position]` (simple internal view); `get_portfolio_state()` returns the protocol object for RiskEngine. This is additive and non-breaking.
   - **RESOLVED:** Plan 05-01 Task 2 adds both `get_positions()` and `get_portfolio_state()` as abstract methods to `BrokerABC`. PaperBroker is retrofitted to implement both.

2. **Where do `BINANCE_API_KEY/SECRET` live in Settings after Phase 5?**
   - What we know: They are currently required top-level fields in `Settings`. Moving them to `LiveBrokerSettings` would break existing tests (mock_env fixture sets them at top level).
   - Recommendation: Leave them as top-level fields. Add `KILL_SWITCH_TOKEN`, `KILL_SWITCH_HOST`, `KILL_SWITCH_PORT`, `RECONCILIATION_TIMEOUT_SECONDS` to a new `LiveBrokerSettings` sub-model accessed via `settings.live_broker.*`. Add `EXECUTION_MODE` as a top-level field.
   - **RESOLVED:** Plan 05-01 Task 1 keeps `BINANCE_API_KEY/SECRET` at top level (per mock_env compatibility) and adds `LiveBrokerSettings` sub-model for kill server / reconciliation config.

3. **How are Alpaca keys guarded before AlpacaLiveBroker construction?**
   - What we know: They are currently `Optional[str] = None` in `Settings`. `AlpacaAdapter` raises `ValueError` if they are `None` at construction time (established INFRA-04 pattern).
   - Recommendation: Follow the same pattern — raise `ValueError` (or `SystemExit`) in `AlpacaLiveBroker.__init__()` if keys are None, with a message pointing to `.env.example`.
   - **RESOLVED:** Plan 05-02 Task 1 implements `ValueError` guard in `AlpacaLiveBroker.__init__()` matching the `AlpacaAdapter` INFRA-04 pattern.

---

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| alpaca-py | AlpacaLiveBroker | ✓ | 0.43.4 | — |
| ccxt | BinanceLiveBroker | ✓ | 4.5.51 | — |
| aiohttp | HTTP Kill Server | ✓ | 3.13.5 (transitive) | Add as direct dep |
| aiosqlite | OrdersTable | ✓ | 0.22.1 | — |
| Alpaca paper API | AlpacaLiveBroker integration test | Paper account required | — | Mock TradingClient |
| Binance testnet | BinanceLiveBroker integration test | Configurable | — | Mock ccxt exchange |

**Missing dependencies with no fallback:** None that block core implementation.
**Missing dependencies with fallback:** `aiohttp` is present but not a declared direct dependency — should be added to `pyproject.toml`.

---

## Validation Architecture

### Test Framework

| Property | Value |
|----------|-------|
| Framework | pytest 9.0.3 + pytest-asyncio 1.3.0 |
| Config file | `pyproject.toml` → `[tool.pytest.ini_options]` with `asyncio_mode = "auto"` |
| Quick run command | `uv run pytest tests/execution/ tests/http/ -x -q` |
| Full suite command | `uv run pytest tests/ -q` |

### RISK-03 → Test Map

| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| RISK-03 | BrokerABC is abstract; concrete classes fail if fill/get_positions not implemented | unit | `uv run pytest tests/execution/test_broker_abc.py -x` | ❌ Wave 0 |
| RISK-03 | AlpacaLiveBroker.fill() calls asyncio.to_thread (not blocking) | unit | `uv run pytest tests/execution/test_alpaca_live_broker.py -x` | ❌ Wave 0 |
| RISK-03 | AlpacaLiveBroker idempotency: second fill with same order_id returns existing fill, does not submit | unit | `uv run pytest tests/execution/test_alpaca_live_broker.py::test_idempotency -x` | ❌ Wave 0 |
| RISK-03 | BinanceLiveBroker.fill() uses ccxt.async_support.create_order | unit | `uv run pytest tests/execution/test_binance_live_broker.py -x` | ❌ Wave 0 |
| RISK-03 | BinanceLiveBroker idempotency: OrderNotFound causes fresh submit; existing order returns fill | unit | `uv run pytest tests/execution/test_binance_live_broker.py::test_idempotency -x` | ❌ Wave 0 |
| RISK-03 | KillServer POST /kill with correct token triggers KillSwitch | unit | `uv run pytest tests/http/test_kill_server.py::test_kill_with_valid_token -x` | ❌ Wave 0 |
| RISK-03 | KillServer POST /kill with wrong token returns 401 | unit | `uv run pytest tests/http/test_kill_server.py::test_kill_wrong_token_401 -x` | ❌ Wave 0 |
| RISK-03 | KillServer GET /status returns alive+kill_switch_triggered | unit | `uv run pytest tests/http/test_kill_server.py::test_status_unauthenticated -x` | ❌ Wave 0 |
| RISK-03 | OrdersTable upsert then exists() returns True | unit | `uv run pytest tests/execution/test_orders_table.py -x` | ❌ Wave 0 |
| RISK-03 | Reconciliation adopts exchange positions and emits SystemEvent(POSITION_RECONCILIATION) | unit | `uv run pytest tests/execution/test_alpaca_live_broker.py::test_reconcile -x` | ❌ Wave 0 |
| RISK-03 | TradingPipeline selects PaperBroker when EXECUTION_MODE=paper | integration | `uv run pytest tests/agents/test_trading_pipeline_integration.py::test_paper_mode -x` | ❌ Wave 0 |
| RISK-03 | POSITION_RECONCILIATION is a valid SystemEventKind value | unit | `uv run pytest tests/core/test_events.py::test_position_reconciliation_kind -x` | ❌ Wave 0 |

### Mock Strategy

Both live brokers must be unit-testable without real API calls. Follow the existing `BinanceAdapter` test pattern (`test_binance_adapter.py` uses `AsyncMock` with `patch`):

```python
# AlpacaLiveBroker — patch asyncio.to_thread
from unittest.mock import AsyncMock, MagicMock, patch

@pytest.mark.asyncio
async def test_alpaca_fill_submits_order():
    mock_client = MagicMock()
    mock_order = MagicMock()
    mock_order.id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    mock_order.status = OrderStatus.FILLED
    mock_order.filled_avg_price = "150.25"
    mock_order.filled_qty = "10"
    mock_order.qty = "10"
    mock_client.get_order_by_id.side_effect = APIError('{"code":40410000,"message":"order not found"}', ...)
    mock_client.submit_order.return_value = mock_order
    # patch asyncio.to_thread so it calls the mock synchronously
    with patch("asyncio.to_thread", side_effect=lambda fn, *args, **kwargs: asyncio.coroutine(lambda: fn(*args, **kwargs))()):
        ...

# BinanceLiveBroker — AsyncMock ccxt exchange
@pytest.mark.asyncio
async def test_binance_fill_submits_order():
    mock_exchange = AsyncMock()
    mock_exchange.fetch_order.side_effect = ccxt.OrderNotFound()
    mock_exchange.create_order.return_value = {
        "id": "12345", "status": "closed", "filled": 0.1, "average": 50000.0, "symbol": "BTC/USDT"
    }
    broker = BinanceLiveBroker.__new__(BinanceLiveBroker)
    broker._exchange = mock_exchange
    ...
```

### Sampling Rate

- **Per task commit:** `uv run pytest tests/execution/ tests/http/ -x -q`
- **Per wave merge:** `uv run pytest tests/ -q`
- **Phase gate:** Full suite green before `/gsd-verify-work`

### Wave 0 Gaps

- [ ] `tests/execution/test_broker_abc.py` — covers BrokerABC contract enforcement
- [ ] `tests/execution/test_alpaca_live_broker.py` — covers fill, idempotency, reconcile, asyncio.to_thread wrapping
- [ ] `tests/execution/test_binance_live_broker.py` — covers fill, idempotency, reconcile, ccxt mock
- [ ] `tests/execution/test_orders_table.py` — covers SQLite upsert, exists, WAL mode
- [ ] `tests/http/__init__.py` — new test subdirectory
- [ ] `tests/http/test_kill_server.py` — covers POST /kill (valid token, invalid token), GET /status, AppRunner lifecycle
- [ ] `tests/core/test_events.py` extended — covers POSITION_RECONCILIATION enum value

---

## Security Domain

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | Yes — kill server auth | Static token via `hmac.compare_digest()` |
| V3 Session Management | No — stateless HTTP endpoints | — |
| V4 Access Control | Yes — `/kill` requires token, `/status` open | Route-level auth check in handler |
| V5 Input Validation | Yes — request body size, token format | `client_max_size=1024` on app; `hmac.compare_digest` |
| V6 Cryptography | No — token is a static secret, not derived | — |

### Known Threat Patterns

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Timing attack on token comparison | Information Disclosure | `hmac.compare_digest()` — constant-time comparison |
| Large request body DoS on kill server | Denial of Service | `web.Application(client_max_size=1024)` |
| API key in logs | Information Disclosure | Never log `settings.*` fields; structlog context keys must not include credentials |
| Unauthorized order submission (stolen key) | Elevation of Privilege | D-04: trading-only API keys; withdrawal disabled at exchange level |
| Kill server exposed without auth | Elevation of Privilege | D-07: 401 on missing/wrong X-Kill-Token; consider firewall rules to restrict `/kill` to local network |

---

## Project Constraints (from CLAUDE.md)

| Directive | How It Affects Phase 5 |
|-----------|------------------------|
| Python only | No change — all libraries are Python |
| Risk engine pure Python, never LLM-gated | Fill submission goes through existing RiskEngine (already built Phase 3) |
| Kill switch and circuit breakers are prerequisites for live trading | KillSwitch already built Phase 1; HTTP kill server is the new external trigger (satisfies this) |
| API keys never in source code or plain env vars | All new keys (`KILL_SWITCH_TOKEN`) follow INFRA-04 — Optional[str] with no default, `.env` only |
| Use `uv` | All install commands use `uv add` |
| `alpaca-py` not `alpaca-trade-api` | Already enforced — TradingClient from `alpaca.trading.client` |
| `ccxt 4.5.51` | Use `ccxt.async_support` as in Phase 2 BinanceAdapter |

---

## Sources

### Primary (HIGH confidence)
- [VERIFIED: introspection of alpaca-py 0.43.4] — `TradingClient.submit_order` is synchronous; `Order.model_fields`; `Position.model_fields`; `APIError.status_code`
- [VERIFIED: introspection of ccxt 4.5.51] — `ccxt.async_support.binance.create_order` is coroutinefunction; `ccxt.OrderNotFound`; `Balances` type; `Order.__annotations__`
- [VERIFIED: introspection of aiohttp 3.13.5] — `web.AppRunner`, `web.TCPSite`, `web.Application`, `web.json_response`
- [VERIFIED: reading src/trading_harness/core/kill_switch.py] — `is_triggered` is `@property`
- [VERIFIED: reading src/trading_harness/core/events.py] — `SystemEventKind` enum current values
- [VERIFIED: reading src/trading_harness/agents/logger.py] — WAL mode, persistent connection pattern
- Context7 `/alpacahq/alpaca-py` — TradingClient initialization, order submission, position management
- Context7 `/ccxt/ccxt` — `create_order`, `fetch_order`, `fetch_balance` patterns, balance structure
- Context7 `/aio-libs/aiohttp` — `AppRunner + TCPSite` embedded server pattern

### Secondary (MEDIUM confidence)
- [CITED: https://github.com/aio-libs/aiohttp/blob/master/docs/web_advanced.md] — AppRunner + TCPSite for embedded async HTTP server
- [CITED: https://github.com/ccxt/ccxt/wiki/Manual] — Balance structure reference
- [CITED: https://github.com/alpacahq/alpaca-py/blob/master/docs/trading.rst] — TradingClient order submission reference

### Tertiary (LOW confidence / ASSUMED)
- A2: Stablecoin filter list for Binance balance → positions conversion [ASSUMED based on common practice]
- A3: `client_order_id` idempotency behavior on alpaca re-submission [ASSUMED — needs alpaca docs verification]

---

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — all versions verified by introspection of installed packages
- Architecture: HIGH — API shapes verified; async/sync boundary confirmed
- Pitfalls: HIGH — timing attack (verified by code review), blocking call (verified by introspection), type mismatch (verified by model introspection)
- Binance avg_entry_price gap: HIGH — confirmed by fetch_balance type annotation

**Research date:** 2026-05-03
**Valid until:** 2026-06-03 (stable libraries; check alpaca-py changelog if updating past 0.43.4)

---

## RESEARCH COMPLETE

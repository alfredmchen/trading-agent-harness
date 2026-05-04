# Phase 5: Live Broker Adapters - Pattern Map

**Mapped:** 2026-05-03
**Files analyzed:** 11 new/modified files
**Analogs found:** 11 / 11

---

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|-------------------|------|-----------|----------------|---------------|
| `src/trading_harness/core/events.py` | model | event-driven | `src/trading_harness/core/events.py` (self) | exact — enum extension |
| `src/trading_harness/config/settings.py` | config | request-response | `src/trading_harness/config/settings.py` (self) | exact — sub-model extension |
| `src/trading_harness/execution/broker_abc.py` | service | request-response | `src/trading_harness/execution/paper_broker.py` | role-match — defines contract paper_broker already satisfies |
| `src/trading_harness/execution/paper_broker.py` | service | request-response | `src/trading_harness/execution/paper_broker.py` (self) | exact — retrofit to implement BrokerABC |
| `src/trading_harness/execution/alpaca_broker.py` | service | request-response | `src/trading_harness/data/adapters/alpaca.py` | role-match — same lib, same async-in-sync problem |
| `src/trading_harness/execution/binance_broker.py` | service | request-response | `src/trading_harness/data/adapters/binance.py` | role-match — same ccxt.async_support pattern |
| `src/trading_harness/execution/order_store.py` | service | CRUD | `src/trading_harness/agents/logger.py` | exact — identical aiosqlite lifecycle pattern |
| `src/trading_harness/execution/kill_server.py` | middleware | request-response | `src/trading_harness/core/kill_switch.py` | partial — exposes kill_switch externally via HTTP |
| `src/trading_harness/execution/reconciler.py` | service | batch | `src/trading_harness/agents/logger.py` | partial — same start/stop lifecycle, same structlog pattern |
| `src/trading_harness/agents/pipeline.py` | service | event-driven | `src/trading_harness/agents/pipeline.py` (self) | exact — extends existing construction order pattern |
| `tests/execution/` (package + stubs) | test | — | `tests/execution/test_paper_broker.py` + `tests/data/test_binance_adapter.py` | exact — same fixture + AsyncMock patterns |

---

## Pattern Assignments

### `src/trading_harness/core/events.py` (model, event-driven — MODIFY)

**Analog:** `src/trading_harness/core/events.py` (self)

**Existing SystemEventKind block** (lines 188–194):
```python
class SystemEventKind(str, Enum):
    STARTUP = "startup"
    SHUTDOWN = "shutdown"
    KILL_SWITCH_TRIGGERED = "kill_switch_triggered"
    CIRCUIT_BREAKER_TRIGGERED = "circuit_breaker_triggered"
    DATA_QUALITY_VIOLATION = "data_quality_violation"
    RISK_VIOLATION = "risk_violation"
```

**Modification — add one member at end of enum:**
```python
    POSITION_RECONCILIATION = "position_reconciliation"
```

**No other changes to this file.** `SystemEvent` and `FillEvent` shapes are already correct.

---

### `src/trading_harness/config/settings.py` (config, request-response — MODIFY)

**Analog:** `src/trading_harness/config/settings.py` (self) — `ObservabilitySettings` sub-model (lines 121–151)

**Sub-model imports pattern** (lines 1–18):
```python
import sys
from typing import Optional

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
```

**Sub-model pattern to copy** (lines 121–151 — `ObservabilitySettings`):
```python
class ObservabilitySettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    langfuse_public_key: Optional[str] = Field(
        default=None,
        description="Langfuse public key (INFRA-04: env only)",
    )
    langfuse_secret_key: Optional[str] = Field(
        default=None,
        description="Langfuse secret key (INFRA-04: env only)",
    )
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        description="Langfuse endpoint. Change when self-hosting.",
    )
    enabled: bool = Field(
        default=True,
        description="Set False to disable tracing (e.g., for local-only dev)",
    )
```

**New `LiveBrokerSettings` to add (before `Settings` class):**
```python
class LiveBrokerSettings(BaseSettings):
    """Live broker and kill server configuration (Phase 5: RISK-03).

    Override via .env using double-underscore delimiter:
        LIVE_BROKER__KILL_SWITCH_TOKEN=secret
        LIVE_BROKER__KILL_SWITCH_HOST=0.0.0.0
        LIVE_BROKER__KILL_SWITCH_PORT=8765
        LIVE_BROKER__RECONCILIATION_TIMEOUT_SECONDS=30

    Security (INFRA-04): Token is Optional[str] with default=None — never hardcoded.
    """
    model_config = SettingsConfigDict(extra="ignore")

    kill_switch_token: Optional[str] = Field(
        default=None,
        description="Kill server auth token (INFRA-04: env only). Required in live mode.",
    )
    kill_switch_host: str = Field(default="0.0.0.0")
    kill_switch_port: int = Field(default=8765)
    reconciliation_timeout_seconds: int = Field(default=30)
```

**Additions to root `Settings` class** (after `observability` field, line 202):
```python
    # --- Live broker settings (Phase 5: RISK-03) ---
    live_broker: LiveBrokerSettings = Field(default_factory=LiveBrokerSettings)

    # --- Execution mode (Phase 5: D-01) ---
    execution_mode: str = Field(
        default="paper",
        description="paper | live — selects broker at startup, no code change needed",
    )
```

**Note on existing Alpaca keys (lines 183–191):** `alpaca_api_key` and `alpaca_api_secret` are already top-level `Optional[str]` fields and must stay there (they are already in `mock_env` fixture). Do NOT move them to `LiveBrokerSettings`. `binance_api_key/secret` also stay at top-level (required fields with no default).

---

### `src/trading_harness/execution/broker_abc.py` (service, request-response — CREATE)

**Analog:** `src/trading_harness/execution/paper_broker.py` — defines the exact interface already in use

**Imports pattern** (modeled on paper_broker.py lines 1–26):
```python
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from trading_harness.core.events import FillEvent, TradeSignal
from trading_harness.execution.paper_broker import Position
```

**Core ABC pattern:**
```python
class BrokerABC(ABC):
    """Abstract base class for all broker implementations (Phase 5: D-02).

    PaperBroker, AlpacaLiveBroker, and BinanceLiveBroker all implement this.
    TradingPipeline is typed as BrokerABC — enforces config-only swap (D-01).
    """

    @abstractmethod
    async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
        """Submit or simulate a fill. Returns FillEvent or None (HOLD/reject)."""

    @abstractmethod
    def get_positions(self) -> dict[str, Position]:
        """Return current harness-internal position map."""

    @abstractmethod
    def get_portfolio_state(self):
        """Return PortfolioState snapshot for RiskEngine consumption.

        Keep this method — RiskEngine is typed against the PortfolioState protocol
        (risk/engine.py line 26). BrokerABC must include it so all implementations
        satisfy the protocol.
        """

    async def start(self) -> None:
        """Optional lifecycle hook — called by TradingPipeline.start()."""
        pass

    async def stop(self) -> None:
        """Optional lifecycle hook — called by TradingPipeline.stop()."""
        pass

    async def reconcile(self) -> None:
        """Optional startup reconciliation — called before agent loop begins.

        Default no-op; only live brokers override (D-13: paper mode skips).
        """
        pass
```

**Note on `get_portfolio_state` vs `get_positions`:** `RiskEngine.check()` (risk/engine.py line 56) accepts a `PortfolioState` protocol object with `daily_loss_pct` and `position_pct(symbol)`. This is returned by `get_portfolio_state()`, not `get_positions()`. Both methods are needed in the ABC: `get_positions()` for reconciliation (returns `dict[str, Position]`); `get_portfolio_state()` for the risk engine (returns `PortfolioStateImpl`). Add `get_positions()` as a concrete delegation in `PaperBroker` (`return self._positions`).

---

### `src/trading_harness/execution/paper_broker.py` (service, request-response — MODIFY)

**Analog:** `src/trading_harness/execution/paper_broker.py` (self)

**Minimal retrofit — two changes only:**

1. Import and inherit from BrokerABC (add to top-level imports + class definition line 84):
```python
from trading_harness.execution.broker_abc import BrokerABC

class PaperBroker(BrokerABC):
```

2. Add `get_positions()` method (after `get_portfolio_state()` at line 242):
```python
    def get_positions(self) -> dict[str, Position]:
        """Return current in-memory positions (BrokerABC requirement)."""
        return self._positions
```

**No other changes.** The existing `fill()` and `get_portfolio_state()` signatures remain identical — they already satisfy BrokerABC.

---

### `src/trading_harness/execution/alpaca_broker.py` (service, request-response — CREATE)

**Primary analog:** `src/trading_harness/data/adapters/alpaca.py` — same alpaca-py lib, same guard-at-construction pattern
**Secondary analog:** `src/trading_harness/execution/paper_broker.py` — same fill/position/bus lifecycle

**Imports pattern** (modeled on alpaca.py lines 1–25):
```python
from __future__ import annotations

import asyncio
import hmac
from datetime import datetime, timezone
from typing import Optional

import structlog
from alpaca.common.exceptions import APIError
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, TimeInForce
from alpaca.trading.requests import MarketOrderRequest

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import FillEvent, SystemEvent, SystemEventKind, TradeSignal
from trading_harness.execution.broker_abc import BrokerABC
from trading_harness.execution.order_store import OrdersTable
from trading_harness.execution.paper_broker import Position, PortfolioStateImpl, INITIAL_CAPITAL

logger = structlog.get_logger(__name__)
```

**Guard-at-construction pattern** (from alpaca.py lines 35–38):
```python
    def __init__(self, bus: EventBus, clock: Clock, settings, orders_table: OrdersTable) -> None:
        # Guard (INFRA-04): fail fast if Alpaca keys are missing
        if not settings.alpaca_api_key or not settings.alpaca_api_secret:
            raise ValueError(
                "AlpacaLiveBroker requires ALPACA_API_KEY and ALPACA_API_SECRET in Settings"
            )
        self._bus = bus
        self._clock = clock
        self._client = TradingClient(
            api_key=settings.alpaca_api_key,
            secret_key=settings.alpaca_api_secret,
            paper=False,
        )
        self._orders_table = orders_table
        self._positions: dict[str, Position] = {}
        self._cash: float = INITIAL_CAPITAL
        self._realized_pnl_today: float = 0.0
```

**asyncio.to_thread wrapping pattern** (RESEARCH.md Pattern 2 — verified by introspection):
```python
    async def _get_order_or_none(self, order_id: str):
        """Return Order if found on exchange, None if 404. Re-raise all other APIErrors."""
        try:
            return await asyncio.to_thread(self._client.get_order_by_id, order_id)
        except APIError as e:
            if e.status_code == 404:
                return None
            raise  # Pitfall 5: only catch 404, never swallow auth/validation errors

    async def _get_all_positions(self):
        return await asyncio.to_thread(self._client.get_all_positions)

    async def _submit_order(self, order_data):
        return await asyncio.to_thread(self._client.submit_order, order_data=order_data)
```

**Error handling pattern** (modeled on binance.py lines 65–74 — CancelledError re-raise):
```python
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("alpaca_fill_error", symbol=signal.symbol, exc=str(e))
            return None
```

**structlog pattern** (from paper_broker.py lines 183–188):
```python
        logger.info(
            "alpaca_fill",
            symbol=fill.symbol,
            direction=fill.direction,
            quantity=fill.quantity,
            fill_price=fill.fill_price,
        )
```

**Idempotency flow** (RESEARCH.md Code Examples — AlpacaLiveBroker Full Idempotency Flow):
```python
    async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
        if signal.direction == "HOLD":
            return None

        client_oid = f"harness-{signal.symbol}-{signal.timestamp.timestamp():.0f}"

        # D-11: query exchange by client_order_id first
        existing = await self._get_order_or_none(client_oid)
        if existing is not None:
            logger.info("alpaca_order_already_exists", order_id=client_oid,
                        status=str(existing.status))
            if existing.filled_avg_price and existing.filled_qty:
                return FillEvent(
                    symbol=signal.symbol,
                    direction=signal.direction,
                    quantity=float(existing.filled_qty),
                    fill_price=float(existing.filled_avg_price),
                )
            return None

        # Fresh submission
        side = OrderSide.BUY if signal.direction == "BUY" else OrderSide.SELL
        order_data = MarketOrderRequest(
            symbol=signal.symbol,
            qty=self._compute_qty(signal, mid_price),
            side=side,
            time_in_force=TimeInForce.DAY,
            client_order_id=client_oid,
        )
        order = await self._submit_order(order_data)

        # Persist — note str(order.id) for Pitfall 8 (UUID → str)
        await self._orders_table.upsert(
            order_id=str(order.id),
            symbol=signal.symbol,
            side=signal.direction,
            quantity=float(order.qty or 0),
            status=str(order.status),
            exchange="alpaca",
        )
        # ... publish FillEvent and return
```

**Reconciliation pattern** (RESEARCH.md Pattern 6 — Alpaca reconciliation):
```python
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

**Lifecycle pattern** (modeled on paper_broker.py — no explicit start/stop needed unless opening connections):
```python
    async def start(self) -> None:
        logger.info("alpaca_live_broker_started")

    async def stop(self) -> None:
        logger.info("alpaca_live_broker_stopped")
```

---

### `src/trading_harness/execution/binance_broker.py` (service, request-response — CREATE)

**Primary analog:** `src/trading_harness/data/adapters/binance.py` — same ccxt.async_support, same `close()` in stop()

**Imports pattern** (modeled on binance.py lines 1–24):
```python
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import ccxt.async_support as ccxt
import structlog

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import FillEvent, SystemEvent, SystemEventKind, TradeSignal
from trading_harness.execution.broker_abc import BrokerABC
from trading_harness.execution.order_store import OrdersTable
from trading_harness.execution.paper_broker import Position, PortfolioStateImpl, INITIAL_CAPITAL

logger = structlog.get_logger(__name__)
```

**ccxt exchange construction** (modeled on binance.py lines 33–37):
```python
    def __init__(self, bus: EventBus, clock: Clock, settings, orders_table: OrdersTable) -> None:
        if not settings.binance_api_key or not settings.binance_api_secret:
            raise ValueError(
                "BinanceLiveBroker requires BINANCE_API_KEY and BINANCE_API_SECRET in Settings"
            )
        self._bus = bus
        self._clock = clock
        self._exchange = ccxt.binance({
            "apiKey": settings.binance_api_key,
            "secret": settings.binance_api_secret,
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
        })
        self._orders_table = orders_table
        self._positions: dict[str, Position] = {}
```

**Exchange close pattern** (from binance.py lines 86–88):
```python
    async def stop(self) -> None:
        await self._exchange.close()
```

**ccxt OrderNotFound catch pattern** (RESEARCH.md Pitfall 4 — specific exception only):
```python
    async def _fetch_order(self, order_id: str, symbol: str):
        try:
            return await self._exchange.fetch_order(order_id, symbol)
        except ccxt.OrderNotFound:
            return None
        # Let ccxt.ExchangeError and other exceptions propagate (Pitfall 4)
```

**Exception recovery pattern** (from binance.py lines 65–74):
```python
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("binance_fill_error", symbol=signal.symbol, exc=str(e))
            return None
```

**Balance-to-positions conversion pattern** (RESEARCH.md Pattern 3):
```python
    async def _get_balances(self) -> dict[str, dict]:
        balance = await self._exchange.fetch_balance()
        return {
            currency: info
            for currency, info in balance.items()
            if isinstance(info, dict) and info.get("total", 0) > 0
            and currency not in ("free", "used", "total", "debt", "info",
                                  "timestamp", "datetime", "USDT", "BUSD", "USDC", "BNB")
        }
```

**Reconciliation pattern** (RESEARCH.md Pattern 6 — Binance spot, avg_entry_price=0.0 known limitation):
```python
    async def reconcile(self) -> None:
        balance = await self._exchange.fetch_balance()
        exchange_map: dict[str, Position] = {}
        for currency, info in balance.items():
            if not isinstance(info, dict) or info.get("total", 0) <= 0:
                continue
            if currency in ("USDT", "BUSD", "USDC", "BNB", "free", "used",
                            "total", "debt", "info", "timestamp", "datetime"):
                continue
            symbol = f"{currency}/USDT"
            exchange_map[symbol] = Position(
                symbol=symbol,
                quantity=info["total"],
                avg_entry_price=0.0,  # Pitfall 6: fetch_balance has no cost basis
                latest_price=0.0,
            )
        for symbol, ex_pos in exchange_map.items():
            local_pos = self._positions.get(symbol)
            if local_pos != ex_pos:
                await self._bus.publish(SystemEvent(
                    kind=SystemEventKind.POSITION_RECONCILIATION,
                    message=f"Adopted exchange state for {symbol}: "
                            f"exchange_qty={ex_pos.quantity} avg_entry_price=unknown",
                ))
        self._positions = exchange_map
```

---

### `src/trading_harness/execution/order_store.py` (service, CRUD — CREATE)

**Analog:** `src/trading_harness/agents/logger.py` — identical aiosqlite lifecycle (exact match)

**Imports pattern** (from logger.py lines 1–26):
```python
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import aiosqlite
import structlog

logger = structlog.get_logger(__name__)
```

**SQL definition pattern** (from logger.py lines 32–45):
```python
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
```

**start() lifecycle pattern** (from logger.py lines 121–132):
```python
    async def start(self) -> None:
        """Open persistent connection, create table, enable WAL."""
        target = ":memory:" if self._db_path is None else str(self._db_path)
        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(target)
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute(CREATE_ORDERS_TABLE)
        await self._conn.commit()
        logger.info("orders_table_started", db_path=str(self._db_path))
```

**write/upsert pattern** (from logger.py lines 134–160 — INSERT replaced by INSERT OR REPLACE):
```python
    async def upsert(
        self,
        order_id: str,
        symbol: str,
        side: str,
        quantity: float,
        status: str,
        exchange: str,
    ) -> None:
        if self._conn is None:
            raise RuntimeError("OrdersTable.start() must be called before upsert()")
        await self._conn.execute(
            "INSERT OR REPLACE INTO orders VALUES (?,?,?,?,?,?,?)",
            (order_id, symbol, side, quantity, status,
             datetime.now(tz=timezone.utc).isoformat(), exchange),
        )
        await self._conn.commit()

    async def exists(self, order_id: str) -> bool:
        if self._conn is None:
            raise RuntimeError("OrdersTable.start() must be called before exists()")
        async with self._conn.execute(
            "SELECT 1 FROM orders WHERE order_id=?", (order_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return row is not None
```

**stop() pattern** (from logger.py lines 162–167):
```python
    async def stop(self) -> None:
        """Close the connection. Idempotent — safe to call multiple times."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            logger.info("orders_table_stopped")
```

**Path validation** — copy `_validate_db_path()` from logger.py verbatim (lines 78–92). It already handles `:memory:` for tests and prevents path traversal (T-03-12).

---

### `src/trading_harness/execution/kill_server.py` (middleware, request-response — CREATE)

**Analog:** `src/trading_harness/core/kill_switch.py` — exposes the same `KillSwitch` interface via HTTP

**Imports pattern:**
```python
from __future__ import annotations

import hmac

import structlog
from aiohttp import web

from trading_harness.core.kill_switch import KillSwitch

logger = structlog.get_logger(__name__)
```

**Core aiohttp AppRunner + TCPSite pattern** (RESEARCH.md Pattern 4 — verified against aiohttp 3.13.5):
```python
class KillServer:
    """HTTP kill switch server (Phase 5: D-06, D-07, D-08).

    POST /kill   — requires X-Kill-Token header, calls KillSwitch.trigger()
    GET  /status — unauthenticated, returns alive + kill_switch_triggered

    Lifecycle:
        server = KillServer(kill_switch=ks, token="secret", host="0.0.0.0", port=8765)
        await server.start()
        # ... runs as background task ...
        await server.stop()
    """

    def __init__(
        self,
        kill_switch: KillSwitch,
        token: str,
        host: str = "0.0.0.0",
        port: int = 8765,
    ) -> None:
        self._kill_switch = kill_switch
        self._token = token
        self._host = host
        self._port = port
        self._runner: web.AppRunner | None = None

    def _build_app(self) -> web.Application:
        # Pitfall 7: 1 KB max body — kill request needs no body at all
        app = web.Application(client_max_size=1024)
        app.router.add_post("/kill", self._handle_kill)
        app.router.add_get("/status", self._handle_status)
        return app

    async def _handle_kill(self, request: web.Request) -> web.Response:
        provided = request.headers.get("X-Kill-Token", "")
        # D-07: constant-time comparison — prevents timing attacks (Pitfall 2)
        if not hmac.compare_digest(provided, self._token):
            return web.json_response({"error": "unauthorized"}, status=401)
        self._kill_switch.trigger("remote_http")
        logger.info("kill_server_triggered", source="remote_http")
        return web.json_response({"status": "triggered"})

    async def _handle_status(self, request: web.Request) -> web.Response:
        # Note: is_triggered is a @property (kill_switch.py line 44) — no parentheses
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
        logger.info("kill_server_started", host=self._host, port=self._port)

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            logger.info("kill_server_stopped")
```

**Integration in TradingPipeline.start()** (RESEARCH.md Pattern 4 — asyncio.create_task):
```python
self._kill_server_task = asyncio.create_task(self._kill_server.start())
```

**Integration in TradingPipeline.stop():**
```python
await self._kill_server.stop()
if self._kill_server_task:
    self._kill_server_task.cancel()
    await asyncio.gather(self._kill_server_task, return_exceptions=True)
```

---

### `src/trading_harness/execution/reconciler.py` (service, batch — CREATE)

**Analog:** `src/trading_harness/agents/logger.py` — same start/stop lifecycle, same structlog pattern

**Note:** RESEARCH.md places reconciliation logic directly inside each broker's `reconcile()` method. The `reconciler.py` file serves as the timeout wrapper that calls multiple brokers' `reconcile()` methods. It is thin — primarily the `asyncio.wait_for` + `asyncio.gather` shell.

**Imports pattern:**
```python
from __future__ import annotations

import asyncio
from typing import Sequence

import structlog

from trading_harness.execution.broker_abc import BrokerABC

logger = structlog.get_logger(__name__)
```

**Core reconciliation timeout pattern** (RESEARCH.md Pattern 6 — timeout wrapper):
```python
class Reconciler:
    """Calls reconcile() on each live broker and enforces a configurable timeout.

    D-14: reconciliation is blocking on startup. D-13: only runs in live mode.
    """

    def __init__(self, brokers: Sequence[BrokerABC], timeout_seconds: int = 30) -> None:
        self._brokers = brokers
        self._timeout_seconds = timeout_seconds

    async def run(self) -> None:
        """Run all broker reconcile() calls concurrently with timeout.

        Does NOT raise on timeout — logs error and continues with potentially stale
        positions. The risk engine bounds losses in that scenario (RESEARCH.md Pattern 6).
        """
        try:
            await asyncio.wait_for(
                asyncio.gather(*[b.reconcile() for b in self._brokers]),
                timeout=float(self._timeout_seconds),
            )
            logger.info("reconciliation_complete", broker_count=len(self._brokers))
        except asyncio.TimeoutError:
            logger.error(
                "reconciliation_timeout",
                timeout_seconds=self._timeout_seconds,
                broker_count=len(self._brokers),
            )
```

---

### `src/trading_harness/agents/pipeline.py` (service, event-driven — MODIFY)

**Analog:** `src/trading_harness/agents/pipeline.py` (self)

**Existing construction order pattern** (lines 57–94) — Phase 5 inserts between existing steps:

**Modified `__init__` — conditional broker instantiation** (after existing `kill_switch` construction at line 64):
```python
        # Phase 5: EXECUTION_MODE routing (D-01)
        if settings.execution_mode == "live":
            from trading_harness.execution.order_store import OrdersTable
            from trading_harness.execution.alpaca_broker import AlpacaLiveBroker
            from trading_harness.execution.binance_broker import BinanceLiveBroker
            from trading_harness.execution.kill_server import KillServer
            from trading_harness.execution.reconciler import Reconciler

            self._orders_table = OrdersTable(db_path=settings.agent.reasoning_db)
            self.alpaca_broker = AlpacaLiveBroker(
                bus=bus, clock=clock, settings=settings,
                orders_table=self._orders_table,
            )
            self.binance_broker = BinanceLiveBroker(
                bus=bus, clock=clock, settings=settings,
                orders_table=self._orders_table,
            )
            # TradingPipeline is typed as BrokerABC — satisfies D-02
            # Note: AgentLoop currently uses paper_broker attribute — see Note below
            self.paper_broker = self.alpaca_broker  # temporary alias for AgentLoop wiring

            self._kill_server = KillServer(
                kill_switch=self.kill_switch,
                token=settings.live_broker.kill_switch_token or "",
                host=settings.live_broker.kill_switch_host,
                port=settings.live_broker.kill_switch_port,
            )
            self._reconciler = Reconciler(
                brokers=[self.alpaca_broker, self.binance_broker],
                timeout_seconds=settings.live_broker.reconciliation_timeout_seconds,
            )
            self._kill_server_task: asyncio.Task | None = None
        else:
            # paper mode (default) — no reconciliation, no kill server
            self.paper_broker = PaperBroker(bus=bus, clock=clock)
            self._orders_table = None
            self._kill_server = None
            self._reconciler = None
            self._kill_server_task = None
```

**Modified `start()` — reconciliation before agent loop** (after line 102):
```python
    async def start(self, *, run_adapters: bool = True) -> None:
        # Phase 5: start orders table and kill server in live mode
        if self._orders_table is not None:
            await self._orders_table.start()
        if self._kill_server is not None:
            self._kill_server_task = asyncio.create_task(self._kill_server.start())
        # D-14: reconcile before agent loop begins
        if self._reconciler is not None:
            await self._reconciler.run()

        await self.agent_loop.start()
        await self.data_pipeline.start(run_adapters=run_adapters)
        logger.info("trading_pipeline_started", run_adapters=run_adapters,
                    execution_mode=self._settings.execution_mode)
```

**Modified `stop()`** (before line 112):
```python
    async def stop(self) -> None:
        await self.data_pipeline.stop()
        await self.agent_loop.stop()
        # Phase 5: tear down live mode components
        if self._kill_server is not None:
            await self._kill_server.stop()
        if self._kill_server_task is not None:
            self._kill_server_task.cancel()
            await asyncio.gather(self._kill_server_task, return_exceptions=True)
        if self._orders_table is not None:
            await self._orders_table.stop()
        logger.info("trading_pipeline_stopped")
```

---

### `tests/execution/` (test package — CREATE)

**Analog:** `tests/execution/test_paper_broker.py` + `tests/data/test_binance_adapter.py`

**`tests/execution/__init__.py`** — empty file (matches existing `tests/execution/__init__.py` which already exists).

**Fixture pattern** (from conftest.py lines 14–57):
```python
# All tests use the shared conftest.py fixtures: bus, sim_clock, mock_env
# No new shared fixtures needed — mock_env already sets BINANCE_API_KEY/SECRET and ALPACA_API_KEY/SECRET
```

**Factory helper pattern** (from test_paper_broker.py lines 11–40):
```python
def _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT"):
    from trading_harness.core.events import TradeSignal
    return TradeSignal(
        symbol=symbol,
        direction=direction,
        size=size,
        rationale="test signal",
        agent_id="test-agent",
    )
```

**AsyncMock pattern for ccxt** (from test_binance_adapter.py lines 26–36):
```python
def _make_mock_exchange(side_effect_list):
    mock_exchange = AsyncMock()
    mock_exchange.watch_ohlcv.side_effect = side_effect_list
    mock_exchange.close = AsyncMock()
    return mock_exchange
```

**asyncio.to_thread patch pattern** (RESEARCH.md Mock Strategy — for AlpacaLiveBroker):
```python
from unittest.mock import AsyncMock, MagicMock, patch

async def test_alpaca_fill_submits_order(bus, sim_clock, mock_env):
    mock_client = MagicMock()
    mock_order = MagicMock()
    mock_order.id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    mock_order.status = "filled"
    mock_order.filled_avg_price = "150.25"
    mock_order.filled_qty = "10"
    mock_order.qty = "10"

    # Raise 404 on first call (no existing order), return mock on submit
    from alpaca.common.exceptions import APIError
    mock_client.get_order_by_id.side_effect = APIError(
        '{"code":40410000,"message":"order not found"}', status_code=404
    )
    mock_client.submit_order.return_value = mock_order

    # Patch asyncio.to_thread so sync mock functions are called in tests
    async def fake_to_thread(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    with patch("asyncio.to_thread", side_effect=fake_to_thread):
        with patch("trading_harness.execution.alpaca_broker.TradingClient",
                   return_value=mock_client):
            # ... test body
```

**SQLite `:memory:` pattern** (from test_decision_logger.py lines 108–122):
```python
async def test_orders_table_upsert_then_exists(tmp_path, monkeypatch):
    """upsert() then exists() returns True."""
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    await table.start()
    try:
        await table.upsert("order-1", "AAPL", "BUY", 10.0, "filled", "alpaca")
        assert await table.exists("order-1") is True
        assert await table.exists("order-99") is False
    finally:
        await table.stop()
```

**aiohttp test client pattern** (for kill_server tests — no analog in codebase, use aiohttp.test_utils):
```python
from aiohttp.test_utils import TestClient, TestServer

async def test_kill_with_valid_token():
    from trading_harness.execution.kill_server import KillServer
    from trading_harness.core.kill_switch import KillSwitch
    from trading_harness.core.bus import EventBus

    bus = EventBus()
    ks = KillSwitch(bus=bus)
    server = KillServer(kill_switch=ks, token="test-token", host="127.0.0.1", port=0)
    await server.start()
    try:
        # Use aiohttp ClientSession directly against bound address
        import aiohttp
        async with aiohttp.ClientSession() as session:
            resp = await session.post(
                f"http://127.0.0.1:{server._port}/kill",
                headers={"X-Kill-Token": "test-token"},
            )
            assert resp.status == 200
            assert ks.is_triggered is True
    finally:
        await server.stop()
```

---

### `tests/http/` (new test package — CREATE)

**Location:** `tests/http/__init__.py` (empty) + `tests/http/test_kill_server.py`

**Pattern:** Same as `tests/execution/` — uses bus/sim_clock fixtures from conftest.py. Kill server tests follow the pattern above (aiohttp ClientSession against actual bound port or TestServer).

---

## Shared Patterns

### structlog Logger Instantiation
**Source:** `src/trading_harness/execution/paper_broker.py` line 26
**Apply to:** All new execution files, kill_server.py, reconciler.py
```python
import structlog
logger = structlog.get_logger(__name__)
```

### INFRA-04: Guard at Construction for API Keys
**Source:** `src/trading_harness/data/adapters/alpaca.py` lines 35–38
**Apply to:** `alpaca_broker.py`, `binance_broker.py`
```python
if not settings.alpaca_api_key or not settings.alpaca_api_secret:
    raise ValueError(
        "AlpacaLiveBroker requires ALPACA_API_KEY and ALPACA_API_SECRET in Settings"
    )
```

### asyncio.CancelledError Re-Raise
**Source:** `src/trading_harness/data/adapters/binance.py` lines 65–66
**Apply to:** `alpaca_broker.py`, `binance_broker.py` fill() methods
```python
except asyncio.CancelledError:
    raise
```

### async start() / stop() Lifecycle
**Source:** `src/trading_harness/agents/logger.py` lines 121–167
**Apply to:** `order_store.py`, `kill_server.py`, `alpaca_broker.py`, `binance_broker.py`
Pattern: open resource in `start()`, close idempotently in `stop()`, guard methods that require started state with `RuntimeError`.

### SystemEvent Publishing
**Source:** `src/trading_harness/data/adapters/alpaca.py` lines 91–95
**Apply to:** `alpaca_broker.py` (reconciliation), `binance_broker.py` (reconciliation)
```python
await self._bus.publish(SystemEvent(
    kind=SystemEventKind.POSITION_RECONCILIATION,
    message=f"...",
))
```

### `mock_env` Fixture Coverage
**Source:** `tests/conftest.py` lines 41–57
**Apply to:** All new `tests/execution/` and `tests/http/` tests that need Settings

The `mock_env` fixture already provides `BINANCE_API_KEY`, `BINANCE_API_SECRET`, `ALPACA_API_KEY`, `ALPACA_API_SECRET`. Phase 5 tests need to additionally monkeypatch `EXECUTION_MODE=live` and `LIVE_BROKER__KILL_SWITCH_TOKEN` for live-mode tests.

### `asyncio_mode = "auto"` Test Config
**Source:** `pyproject.toml` (`[tool.pytest.ini_options]`)
**Apply to:** All new test files — `@pytest.mark.asyncio` decorator is optional when mode is auto, but include it for clarity (existing tests use it inconsistently).

---

## No Analog Found

All files have close analogs in the codebase. No files require RESEARCH.md patterns as the only reference.

---

## Metadata

**Analog search scope:** `src/trading_harness/` (all subdirectories), `tests/` (all subdirectories)
**Files scanned:** 34 source files, 23 test files
**Pattern extraction date:** 2026-05-03

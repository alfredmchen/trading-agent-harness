# Phase 5: Live Broker Adapters - Context

**Gathered:** 2026-05-04
**Status:** Ready for planning

<domain>
## Phase Boundary

Phase 5 replaces PaperBroker with real exchange connections for live order execution. Delivers: a `BrokerABC` interface that both PaperBroker and LiveBrokers implement; an `AlpacaLiveBroker` (equities) and a `BinanceLiveBroker` (crypto via ccxt); an `EXECUTION_MODE` config switch that selects paper vs. live at startup with no code changes; order idempotency via a SQLite `orders` table; startup position reconciliation that adopts exchange state; and an HTTP-based external kill switch (`POST /kill`, `GET /status`) alongside the existing `KillSwitch`.

Does NOT deliver: Telegram bot integration, withdrawal capability (API keys are trading-only), multi-exchange routing, backtesting mode, or any changes to agent/risk logic.

</domain>

<decisions>
## Implementation Decisions

### Mode Switching
- **D-01:** `EXECUTION_MODE=paper|live` env var (added to `Settings` as an enum field). `TradingPipeline` reads it at startup and instantiates the appropriate broker. No code changes required to swap modes — satisfies SC1.
- **D-02:** Introduce `BrokerABC` (abstract base class) with at minimum `fill()` and `get_positions()` abstract methods. `PaperBroker`, `AlpacaLiveBroker`, and `BinanceLiveBroker` all implement it. `TradingPipeline` is typed as `Broker`, not `PaperBroker` — enforces the config-only-swap guarantee structurally.
- **D-03:** Crypto live broker targets **Binance** via ccxt (same exchange and library already used in Phase 2 for OHLCV data). No new exchange credentials needed if user already has Binance API keys.

### API Key Security
- **D-04:** Live broker API keys are trading-only — withdrawal permissions must be explicitly disabled when creating keys in Alpaca and Binance dashboards. The harness has no withdrawal capability and does not request it. This is a deployment requirement, not a code enforcement — document clearly in `.env.example` and README.
- **D-05:** Credentials follow INFRA-04: env-only, never in source code. Alpaca keys (`ALPACA_API_KEY`, `ALPACA_API_SECRET`) are already stubbed as Optional in Settings. Binance keys (`BINANCE_API_KEY`, `BINANCE_API_SECRET`) added the same way. Kill switch token (`KILL_SWITCH_TOKEN`) added as Optional.

### Kill Switch External Trigger
- **D-06:** External trigger is an **HTTP server** (lightweight aiohttp) running as a background task alongside the harness. No external service dependency. Two endpoints:
  - `POST /kill` — triggers `KillSwitch.trigger("remote_http")`. Requires `X-Kill-Token: <KILL_SWITCH_TOKEN>` header.
  - `GET /status` — returns `{"alive": true, "kill_switch_triggered": false}`. Unauthenticated (read-only).
- **D-07:** Authentication is a **static secret header** (`X-Kill-Token`). Value sourced from `KILL_SWITCH_TOKEN` env var via Settings. Follows INFRA-04. Requests missing or wrong token receive 401.
- **D-08:** HTTP server bind address configurable via `KILL_SWITCH_HOST` (default `0.0.0.0`) and `KILL_SWITCH_PORT` (default `8765`). SC4 (30-second response) is satisfied by the synchronous trigger path — no queue, no async delay.
- **D-09:** Telegram bot integration is deferred to a future phase. HTTP endpoint is sufficient for SC4.

### Order Idempotency
- **D-10:** In-flight order IDs are persisted to a **SQLite `orders` table** (same database as `decisions` — path from `AGENT__REASONING_DB`). Schema: `order_id TEXT PRIMARY KEY, symbol TEXT, side TEXT, quantity REAL, status TEXT, submitted_at TEXT, exchange TEXT`. Survives process restart, which is precisely when retry-on-crash matters.
- **D-11:** Idempotency check flow on retry: query the exchange by `order_id` first (Alpaca: `get_order_by_id`; Binance: `fetch_order`). If found (any status) → do not re-submit, log outcome and return existing fill data. If not found → submit fresh, record new `order_id` to the orders table. This handles timeouts and mid-fill crashes cleanly.

### Position Reconciliation
- **D-12:** On startup (live mode only), fetch current positions from each active exchange and compare against harness internal state. Policy: **adopt exchange state** — exchange is the source of truth. Harness updates `_positions` to match, logs each discrepancy as a `SystemEvent(kind=POSITION_RECONCILIATION, ...)` with before/after values.
- **D-13:** Reconciliation runs only for the **active broker** — if `EXECUTION_MODE=live`, reconcile both Alpaca and Binance. If `EXECUTION_MODE=paper`, skip reconciliation entirely (PaperBroker state is always fresh on startup).
- **D-14:** Reconciliation is blocking on startup — trading does not begin until reconciliation completes (or explicitly times out after a configurable `RECONCILIATION_TIMEOUT_SECONDS`, default 30).

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Existing execution layer (Phase 3)
- `src/trading_harness/execution/paper_broker.py` — `PaperBroker` implementation. `BrokerABC` must be compatible with this class's `fill()` and `get_positions()` signatures. Phase 5 retrofits PaperBroker to implement the ABC.
- `src/trading_harness/core/kill_switch.py` — `KillSwitch.trigger(reason: str)` — the HTTP endpoint calls this directly. Read before implementing the HTTP server.
- `src/trading_harness/core/events.py` — `OrderEvent` (has `order_id` field), `FillEvent`, `SystemEvent`, `SystemEventKind` — new `POSITION_RECONCILIATION` kind should be added here.
- `src/trading_harness/config/settings.py` — `Settings` class, `BaseSettings` sub-model pattern, `env_nested_delimiter="__"`. New `LiveBrokerSettings` sub-model follows this pattern.

### Requirements
- `.planning/REQUIREMENTS.md` §RISK-03 — the single requirement this phase satisfies.

### Tech stack decisions
- `.planning/research/STACK.md` §Exchange — ccxt rationale, Binance as primary crypto exchange. Phase 5 reuses ccxt for execution (same library used for data in Phase 2).

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `PaperBroker.fill(signal, mid_price)` → `FillEvent | None` — this signature becomes the ABC's required interface. LiveBrokers must match it.
- `KillSwitch.trigger(reason: str)` and `KillSwitch.is_triggered() → bool` — HTTP `/kill` endpoint calls trigger(); `/status` endpoint calls is_triggered().
- `SystemEvent` + `SystemEventKind` — extend with `POSITION_RECONCILIATION` for reconciliation logging.
- `ccxt` already installed (Phase 2 data adapters use it) — no new dependency for BinanceLiveBroker.
- `alpaca-py` already installed (Phase 2 AlpacaAdapter) — no new dependency for AlpacaLiveBroker.
- `aiosqlite` already installed — orders table uses same async pattern as `DecisionLogger`.

### Established Patterns
- **BaseSettings sub-model**: `ObservabilitySettings(BaseSettings)` pattern from Phase 4. New `LiveBrokerSettings` follows the same pattern with `SettingsConfigDict(extra="ignore")` and `Optional[str]` for API keys.
- **Lifecycle (start/stop)**: All components use `async start() / async stop()`. HTTP server and LiveBrokers follow the same pattern.
- **structlog**: Project-wide logger. All reconciliation and idempotency events log through structlog.
- **INFRA-04**: API keys env-only, `Optional[str] = Field(default=None)`. `AliveError` / guard on None before connecting.

### Integration Points
- `TradingPipeline.__init__` — conditionally instantiates `AlpacaLiveBroker` + `BinanceLiveBroker` (live) or `PaperBroker` (paper) based on `Settings.execution_mode`.
- `TradingPipeline.start()` — runs position reconciliation before starting the agent loop.
- HTTP kill server runs as `asyncio.Task` inside `TradingPipeline.start()`, torn down in `stop()`.

</code_context>

<specifics>
## Specific Ideas

- Kill switch HTTP trigger: `curl -X POST http://host:8765/kill -H "X-Kill-Token: <token>"` — simple enough to run from a phone's SSH app or any HTTP client.
- Status check: `curl http://host:8765/status` → `{"alive": true, "kill_switch_triggered": false}` — no auth required.
- `.env.example` and comments must warn: "Create Binance/Alpaca API keys with TRADING permissions only — disable Withdrawals."

</specifics>

<deferred>
## Deferred Ideas

- **Telegram bot kill switch** — `/kill` command via Telegram bot. Deferred to future phase — HTTP endpoint satisfies SC4. Same SDK (`KILL_SWITCH_TOKEN` → `TELEGRAM_BOT_TOKEN`) when ready.
- **Multi-exchange routing** — sending different symbols to different exchanges based on asset class. Future phase — Phase 5 uses Alpaca for equities and Binance for crypto as fixed assignment.
- **Backtesting mode** — `EXECUTION_MODE=backtest`. Future phase — paper trading is the v1 simulation mode.

</deferred>

---

*Phase: 5-Live Broker Adapters*
*Context gathered: 2026-05-04*

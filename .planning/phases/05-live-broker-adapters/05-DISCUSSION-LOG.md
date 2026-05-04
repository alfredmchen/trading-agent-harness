# Phase 5: Live Broker Adapters - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-05-04
**Phase:** 5-Live Broker Adapters
**Areas discussed:** Mode switching, Kill switch trigger, Idempotency store, Reconciliation policy

---

## Mode Switching

| Option | Description | Selected |
|--------|-------------|----------|
| Env var EXECUTION_MODE=paper\|live | Add to Settings as enum. TradingPipeline reads it at startup. Follows INFRA-04 env-only pattern. | ✓ |
| Separate entry points (run_paper.py vs run_live.py) | Two distinct launch scripts. Violates SC1 — identical code paths not guaranteed. | |
| You decide | Claude picks based on codebase. | |

**User's choice:** EXECUTION_MODE env var

| Option | Description | Selected |
|--------|-------------|----------|
| BrokerABC with fill() and get_positions() | PaperBroker and LiveBrokers implement the same ABC. TradingPipeline typed as Broker. | ✓ |
| Duck typing | Same method signatures, no formal ABC. | |

**User's choice:** Introduce BrokerABC

| Option | Description | Selected |
|--------|-------------|----------|
| Binance | Already used in Phase 2 for data. Same credentials, same library. | ✓ |
| Exchange-agnostic (CCXT_EXCHANGE env var) | Selects exchange at runtime. More flexible but more surface area. | |

**User's choice:** Binance

---

## Kill Switch Trigger

| Option | Description | Selected |
|--------|-------------|----------|
| HTTP endpoint | POST /kill with secret header. Lightweight aiohttp server. No external service dependency. | ✓ |
| Telegram bot command | /kill via Telegram bot. Needs TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID. External service dependency. | |
| Both — HTTP primary, Telegram secondary | Covers both use cases. More to build and test. | |

**User's choice:** HTTP endpoint only

| Option | Description | Selected |
|--------|-------------|----------|
| Static secret header — X-Kill-Token | KILL_SWITCH_TOKEN env var. Follows INFRA-04. | ✓ |
| No auth — bind to localhost only | Doesn't satisfy SC4 (non-SSH interface). | |

**User's choice:** X-Kill-Token header

| Option | Description | Selected |
|--------|-------------|----------|
| Yes — GET /status returns {alive, kill_switch_triggered} | Useful for health checks and confirming kill succeeded. | ✓ |
| No — /kill only | Simpler. Can't confirm kill remotely. | |

**User's choice:** Include /status endpoint

**Notes:** User asked about brokerage account access and withdrawal rights. Clarified: API keys are trading-only (no withdrawal permission), harness cannot move money. User should explicitly disable withdrawal permission when creating Binance/Alpaca API keys.

---

## Idempotency Store

| Option | Description | Selected |
|--------|-------------|----------|
| SQLite orders table | Persistent across crashes. Consistent with Phase 3's SQLite-first approach. | ✓ |
| In-memory dict | Fast but lost on crash — which is when idempotency matters most. | |
| Redis | Already in stack. Persistent and fast but adds Redis to execution path. | |

**User's choice:** SQLite orders table

| Option | Description | Selected |
|--------|-------------|----------|
| Query exchange by order_id first, submit only if not found | Exchange is source of truth for order status. Handles timeouts and crashes. | ✓ |
| Submit with client_order_id, let exchange deduplicate | Simpler on harness side, but ccxt/Binance support is inconsistent. | |

**User's choice:** Query exchange by order_id first

---

## Reconciliation Policy

| Option | Description | Selected |
|--------|-------------|----------|
| Log discrepancy and adopt exchange state | Exchange is source of truth. Harness recovers automatically. | ✓ |
| Log discrepancy and halt — require manual confirmation | Safest but requires operator at every startup. | |
| Log only — harness continues with its own state | Risky — decisions based on stale position data. | |

**User's choice:** Adopt exchange state

| Option | Description | Selected |
|--------|-------------|----------|
| Only the active broker | If live mode, reconcile Alpaca + Binance. If paper, skip. | ✓ |
| Always reconcile both | Defensive but adds startup latency and requires all API keys. | |

**User's choice:** Only the active broker

---

## Claude's Discretion

- HTTP server bind address defaults (`0.0.0.0:8765`) — user didn't specify, Claude chose sensible defaults with env var overrides.
- SQLite orders table schema — user approved SQLite, Claude determines column names.
- Reconciliation timeout (30s default) — user approved blocking reconciliation, Claude chose timeout value.

## Deferred Ideas

- **Telegram bot kill switch** — mentioned in the gray areas as an alternative. HTTP endpoint chosen instead. Noted for future phase.
- **Multi-exchange routing** — different symbols to different exchanges based on asset class. Out of scope for Phase 5.
- **Backtesting mode** — `EXECUTION_MODE=backtest`. Paper trading is the v1 simulation mode. Future phase.

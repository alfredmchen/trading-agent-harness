# Requirements: Trading Agent Harness

**Defined:** 2026-05-02
**Core Value:** A flexible agent framework where LLM agents can be composed, evaluated, and deployed — with the harness handling all orchestration, risk, and execution concerns so agents only need to reason and signal.

## v1 Requirements

### Core Infrastructure

- [ ] **INFRA-01**: Harness has a typed event bus that all components communicate through (market data events, signal events, order events, system events)
- [ ] **INFRA-02**: Harness has a clock abstraction that provides unified real or simulated time — same agent code runs in backtesting and live without modification
- [ ] **INFRA-03**: Harness has a kill switch and circuit breakers: manual kill, max drawdown halt, and daily loss limit enforced in pure Python before any order is submitted
- [ ] **INFRA-04**: API keys and secrets are stored securely — never in source code or plain environment variables; key management supports multiple exchanges

### Data Pipeline

- [x] **DATA-01**: Harness ingests OHLCV bar data from at least one crypto exchange and one equities feed (required dependency for indicators and agent reasoning)
- [x] **DATA-02**: Harness ingests news and sentiment feeds with validated timestamps — news items are gated to prevent future-data leakage
- [x] **DATA-03**: Harness computes configurable technical indicators (moving averages, RSI, volume metrics) on bar data and delivers them as agent inputs
- [x] **DATA-04**: Data pipeline validates data quality: detects stale feeds, gaps in bar data, and anomalous ticks before delivering to agents

### Agent Framework

- [x] **AGENT-01**: Agent interface abstracts over LLM providers — any agent can use Claude, GPT-4o, Gemini, or any OpenAI-compatible model by changing a config value, not code
- [x] **AGENT-02**: Harness runs a single-agent decision loop: agent receives market data + indicators + news context, produces a structured trade signal (symbol, direction, size, rationale)
- [ ] **AGENT-03**: Harness supports multi-agent coordination: multiple agents can run concurrently, share signals, and pass reasoning to each other via the event bus
- [x] **AGENT-04**: Every agent decision is logged to a persistent reasoning store: inputs received, reasoning steps, signal emitted, timestamp

### Risk & Execution

- [x] **RISK-01**: Harness has a risk engine that enforces hard position limits, per-trade size caps, and daily loss halts in deterministic Python code — risk rules are never delegated to LLM judgment
- [x] **RISK-02**: Harness runs in paper trading mode: agents execute against a simulated broker with configurable slippage and fill modeling using live market data
- [ ] **RISK-03**: Harness connects to live brokers (Alpaca for equities, ccxt-compatible exchange for crypto) and routes approved orders to real markets — live trading requires kill switch and risk engine active

### Observability

- [x] **OBS-01**: Reasoning traces are stored persistently and reviewable: per-agent logs of inputs, reasoning, decisions, and outcomes with timestamps
- [x] **OBS-02**: Decision replay: user can step back through any historical agent decision cycle and review the exact data and reasoning at that point in time
- [x] **OBS-03**: LLM cost tracking: token usage and estimated cost is recorded per agent per decision cycle and queryable in aggregate

## v2 Requirements

### Backtesting

- **BACK-01**: Harness replays historical OHLCV + news data through the live agent pipeline with a simulated clock — backtesting uses the same agent code as live trading
- **BACK-02**: Backtesting generates performance metrics: Sharpe ratio, max drawdown, win rate, average trade P&L, total return
- **BACK-03**: Backtesting enforces point-in-time data discipline — no future-data leakage; news and indicators only reflect what was known at bar time

### Observability

- **OBS-04**: Position and P&L dashboard: current holdings across all markets, unrealized and realized P&L, open orders

### Advanced Agent Patterns

- **AGENT-05**: Hierarchical coordinator: a manager agent delegates to specialist sub-agents (technical analyst, sentiment analyst, risk assessor) and synthesizes their outputs
- **AGENT-06**: Bull/bear debate protocol: two agents with opposing market views argue before a final decision is made — reduces LLM sycophancy
- **AGENT-07**: Agent memory: agents recall prior decisions and outcomes over a configurable lookback window to inform current reasoning

## Out of Scope

| Feature | Reason |
|---------|--------|
| Custom LLM training or fine-tuning | Agents use existing model APIs; training is a separate discipline |
| High-frequency trading (sub-second) | LLM inference latency (100ms–2s) makes HFT structurally infeasible |
| Multi-user / SaaS platform | Personal infrastructure only; multi-tenancy adds complexity without personal value |
| Portfolio optimization algorithms | Agent logic owns strategy; harness owns safety — no overlap |
| Withdrawal API key permissions | Security non-negotiable: key compromise should only risk unauthorized trades, not fund drain |
| LLM backtesting as signal validation | LLM training data memorizes historical events — backtests on pre-cutoff data are contaminated by lookahead bias; use paper trading for signal quality checks |

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| INFRA-01 | Phase 1 | Pending |
| INFRA-02 | Phase 1 | Pending |
| INFRA-03 | Phase 1 | Pending |
| INFRA-04 | Phase 1 | Pending |
| DATA-01 | Phase 2 | Implemented |
| DATA-02 | Phase 2 | Implemented |
| DATA-03 | Phase 2 | Implemented |
| DATA-04 | Phase 2 | Implemented |
| AGENT-01 | Phase 3 | Implemented |
| AGENT-02 | Phase 3 | Implemented |
| AGENT-04 | Phase 3 | Implemented |
| RISK-01 | Phase 3 | Implemented |
| RISK-02 | Phase 3 | Implemented |
| OBS-01 | Phase 4 | Complete |
| OBS-02 | Phase 4 | Complete |
| OBS-03 | Phase 4 | Complete |
| RISK-03 | Phase 5 | Pending |
| AGENT-03 | Phase 6 | Pending |

**Coverage:**
- v1 requirements: 18 total
- Mapped to phases: 18 (100%)
- Unmapped: 0

---
*Requirements defined: 2026-05-02*
*Last updated: 2026-05-03 after Phase 3 implementation (AGENT-01, AGENT-02, AGENT-04, RISK-01, RISK-02 Implemented)*

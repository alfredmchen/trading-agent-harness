# Trading Agent Harness

## What This Is

A Python-based harness for running LLM-powered trading agents across crypto and equities markets. The system orchestrates multiple AI agents that reason over price/OHLCV data and news/sentiment signals, can share reasoning with each other, and execute trades within a risk-controlled envelope. Built as a personal learning project that also runs real agents.

## Core Value

A flexible agent framework where LLM agents can be composed, evaluated, and deployed — with the harness handling all orchestration, risk, and execution concerns so agents only need to reason and signal.

## Requirements

### Validated

- [x] LLM provider abstraction: agents use a provider-agnostic interface — swap Claude, GPT-4o, Gemini, or any OpenAI-compatible model per agent without rewriting agent logic — *Validated in Phase 3: LLMProvider wraps init_chat_model; provider swap via env var only*
- [x] Risk guardrails: position limits, stop losses, max drawdown enforced by harness (not agent) — *Validated in Phase 3: RiskEngine enforces 3 hard rules in deterministic Python; rejects violations before broker*
- [x] Paper trading: agents trade in simulation against live market data — *Validated in Phase 3: PaperBroker with 5 bps slippage, position tracking, FillEvent publishing*
- [x] Data ingestion: OHLCV price data + news/sentiment feeds as agent inputs — *Validated in Phase 2: BinanceAdapter, AlpacaAdapter, IndicatorEngine, DataQualityMonitor*

### Active

- [ ] Agent interface: pluggable agent contract (inputs, outputs, reasoning traces)
- [ ] Multi-agent coordination: agents can share signals and reasoning with other agents
- [ ] Backtesting: run agents against historical data and measure performance
- [ ] Crypto exchange integration: connect to at least one crypto exchange (e.g. Binance/Coinbase)
- [ ] Equities broker integration: connect to at least one equities broker (e.g. Alpaca)
- [x] Observability: view what agents are thinking and why they made decisions — *Validated in Phase 4: Langfuse tracing, CLI decisions list/show, passive replay with 7 panels*
- [ ] Live trading: agents can execute real orders end-to-end

### Out of Scope

- Custom LLM training or fine-tuning — agents use existing models via API
- High-frequency trading (sub-second execution) — latency is not a priority
- Multi-user / SaaS — personal infrastructure only
- Portfolio optimization algorithms — agent logic owns strategy, harness owns safety

## Context

This is a learning project first: the goal is to understand how a production-grade agent harness is structured — event loops, agent lifecycle, state management, market adapters, risk layers — before the system manages real capital. Python is the natural choice given the ecosystem (pandas, ccxt, alpaca-trade-api, LangChain/LlamaIndex). The user is comfortable with Python.

Multi-agent collaboration design is deliberately left flexible — the framework should support hierarchical (coordinator + specialists), peer-to-peer (agents share signals), and ensemble patterns without committing to one upfront.

## Constraints

- **Tech stack**: Python — ecosystem fit for trading/AI (pandas, ccxt, alpaca, LLM SDKs)
- **User**: Solo developer / learner — no team coordination overhead needed
- **Capital risk**: Real money eventually in scope — risk guardrails are non-negotiable, not optional
- **Scope**: Agent framework is v1 priority; backtesting, paper trading, live trading build on top

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| Agent framework first, exchanges second | Understanding the agent layer is the primary learning goal; exchange integrations are more mechanical | — Pending |
| Full risk guardrails owned by harness | Real capital at risk; agents should not be trusted to self-limit | — Pending |
| Python | Rich trading + AI ecosystem; standard for quant/ML work | — Pending |
| Flexible multi-agent topology | Don't commit to hierarchical vs. ensemble before understanding requirements | — Pending |
| LLM provider abstraction layer | User wants to swap Claude, GPT-4o, Gemini freely; no vendor lock-in; enables per-agent model selection and cost optimization | — Pending |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
## Current State

Phase 4 complete (2026-05-04) — observability layer added. Langfuse v3 tracing wired into AgentLoop via LangChain callbacks; CLI decisions list/show with rich rendering; QueryEngine over existing decisions SQLite table. 238 tests passing.

Next: Phase 5 (Live Broker Adapters) — connect Alpaca and ccxt for real-money execution.

---
*Last updated: 2026-05-04

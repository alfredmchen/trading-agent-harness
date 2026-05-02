# Project Research Summary

**Project:** Trading Agent Harness
**Domain:** Python LLM multi-agent trading harness (crypto + equities)
**Researched:** 2026-05-02
**Confidence:** HIGH

## Executive Summary

This project is a Python harness for running LLM-based trading agents across crypto and equities markets. The research consensus is clear: the pattern is well-established (TradingAgents, FinCon, FinMem all validate it), the recommended toolchain is converged, and the primary failure modes are known and avoidable. LangGraph is the de-facto standard for multi-agent orchestration in this space; the TradingAgents framework uses it as the reference implementation. The recommended build strategy is to ship a complete, safe single-agent loop first — market data in, structured decision out, risk-gated execution — before adding multi-agent coordination. Getting the single-agent loop right is the hard part; adding analysts and debate protocols later is incremental.

The most important architectural decision is treating the risk engine as an uncrossable Python boundary: every LLM decision passes through deterministic if/else rules before touching a broker. This is non-negotiable. The TradeTrap paper demonstrates that LLMs can be adversarially manipulated through market data and news content; prompt-based risk enforcement has no guarantee. The second most important decision is the broker abstraction: a single `BrokerInterface` ABC that paper, backtest, and live adapters all implement means the agent and risk layers never know which mode they are running in — enabling real backtest/live parity and making the paper-to-live transition a one-line config change.

The key risk to the project is not technical complexity — it is behavioral: building confidence in agent output prematurely, skipping the kill switch "until later," and treating paper trading P&L as signal quality evidence (it is not, due to slippage and LLM lookahead bias). The recommended mitigation is to mandate the full safety stack (kill switch, daily loss limit, position size caps, order idempotency) as Phase 1 prerequisites, and to treat paper trading performance as a risk mechanics validator only, not an alpha measurement.

---

## Key Findings

### Recommended Stack

The stack is well-converged with high confidence. LangGraph 1.1.10 is the correct orchestration layer; it maps naturally to trading workflows (signal → debate → decision → risk gate → execute) and is used by the leading open-source LLM trading framework. Pydantic v2 is required for all inter-agent messages and LLM structured outputs — it is 5-50x faster than v1 and all major dependencies now require it. For exchange connectivity, ccxt 4.5.51 covers 100+ crypto exchanges and alpaca-py 0.43.4 is the official (non-deprecated) Alpaca SDK for equities.

For storage, QuestDB is the recommended TSDB for OHLCV and tick data (12-36x faster ingestion than InfluxDB 3, purpose-built for trading patterns), with SQLite/PostgreSQL via SQLAlchemy for relational records. Redis 7.x handles agent working memory and pub/sub event fan-out. For observability, Langfuse 4.5.1 is self-hostable and MIT-licensed — critical for a system making real trade decisions that must not depend on a third-party cloud for audit trails.

**Core technologies:**
- **LangGraph 1.1.10**: Multi-agent orchestration, stateful graph execution — de-facto standard, used by TradingAgents reference implementation
- **LangChain 1.2.17**: Tool bindings, prompt management — companion to LangGraph; use only for building blocks, never AgentExecutor
- **Pydantic 2.13.3**: All inter-agent message schemas and structured outputs — required for type-safe hot path; v2 is non-negotiable
- **ccxt 4.5.51**: Crypto exchange connectivity (Binance, Coinbase, 100+ exchanges) — industry standard, async-capable, includes WebSocket (ccxt.pro)
- **alpaca-py 0.43.4**: Equities broker (stocks, paper trading, market data) — official replacement for deprecated alpaca-trade-api
- **anthropic 0.97.0 / openai 2.33.0**: LLM provider SDKs — use both; route deep-reasoning to Claude Sonnet/Opus, fast classification to GPT-4o-mini
- **QuestDB (OSS)**: Timeseries storage for OHLCV/tick data — fastest open-source TSDB for financial data patterns
- **Redis 7.x**: Agent working memory, inter-agent pub/sub — sub-millisecond reads, first-class LangGraph checkpointer
- **Langfuse 4.5.1**: LLM observability, self-hosted decision tracing — MIT licensed, framework-agnostic via OpenTelemetry
- **uv**: Package manager — use over poetry for this application project; 10-100x faster iteration cycles

**Hard avoids:** backtrader (dead), Zipline (no async/crypto), alpaca-trade-api (deprecated), InfluxDB 3 (regression vs v1/v2), LangChain AgentExecutor (legacy), yfinance in production (unofficial scraper, no SLA).

### Expected Features

The feature research identifies a clean two-tier split: v1 must deliver a safely operable single-agent loop; multi-agent coordination is a v1.x addition after the single-agent behavior is understood.

**Must have (table stakes for v1):**
- Agent decision loop with timeout, retry limits, and structured output — the core function
- Structured order model (Pydantic-validated) — malformed orders must never reach a broker
- Paper trading mode — Alpaca exposes this natively; must be identical code path to live
- Risk layer: hard position size cap, daily loss limit, max drawdown circuit breaker, kill switch — enforced in Python, not prompts
- Live trading bridge to Alpaca (supports both equities and crypto, paper + live)
- Position tracking (in-memory + persisted) — source of truth for all risk calculations
- Market data pipeline (OHLCV + news for crypto and equities)
- Agent reasoning log (structured JSON per cycle) — required to audit decisions after the fact
- Config-driven parameters (watchlist, risk limits, model, cadence) — nothing hardcoded

**Should have (v1.x after single-agent validation):**
- Multi-agent analyst team (fundamental, technical, sentiment) — add when single-agent decisions feel uninformed
- Bull/bear debate protocol — add when agent overconfidence is visible in reasoning logs
- Human-in-the-loop approval gate — add before increasing position sizes above comfort threshold
- Per-position stop-loss orders — add when moving to larger sizes where manual monitoring is insufficient
- Basic observability UI (CLI or web page) — add when JSON log browsing becomes the daily bottleneck
- Agent memory with episodic recall — add when agent is clearly repeating the same mistakes

**Defer to v2+:**
- Hierarchical manager-analyst coordination (complex orchestration; only worthwhile after analyst team is validated)
- Post-trade reflection loop with belief updates
- Cross-asset portfolio management across crypto and equities simultaneously
- Short selling, options trading, HFT execution (disproportionate risk/complexity for v1)

**Critical anti-feature to avoid:** Do NOT use LLM backtests to measure signal quality. LLMs trained on internet data have memorized historical financial events — backtests are contaminated by structural lookahead bias. Use backtesting only to validate risk mechanics and data pipeline correctness.

### Architecture Approach

The architecture research converges on a layered event-driven system with five hard separation concerns: data ingestion, signal/context building, agent reasoning, risk enforcement, and execution. The canonical pattern is borrowed from NautilusTrader and validated by TradingAgents: an event bus carries typed events (MarketBar, Signal, Order, Fill, RiskBreach) between components that never call each other directly. The broker abstraction (hexagonal/ports-and-adapters pattern) is the single most load-bearing structural decision — it is what makes paper-to-live switching a config change rather than a code change.

**Major components:**
1. **DataEngine** — normalizes raw feeds (WebSocket ticks), aggregates into OHLCV bars, emits typed events to the bus
2. **ContextBuilder** — assembles prompt-ready input from market state, indicators, and news; agent concern, not data concern
3. **Analyst Agents** — specialized LLM agents (fundamental, technical, sentiment, macro); return typed Pydantic reports, not free-text strings
4. **Orchestrator / Trader Agent** — fans out to analysts, runs debate/synthesis, produces TradingDecision
5. **RiskEngine** — pure Python, no LLM involvement; validates every order; the uncrossable boundary before real money moves
6. **ExecutionEngine + BrokerInterface** — routes approved orders to the correct broker adapter; paper, backtest, and live all implement the same ABC
7. **PortfolioTracker** — single source of truth for positions, cash, equity curve; updated only on confirmed fills
8. **MessageBus** — synchronous pub/sub; decouples all components; enables backtest/live parity

**Build order (from architecture research):** Core infrastructure (events, bus, clock, portfolio) → Data layer → Backtest infrastructure → Risk + Execution → Agent layer → Live broker adapters → Multi-agent + Memory. This ordering is non-negotiable: you cannot test execution without the broker interface, and you should validate the pipeline on historical data before risking live capital.

### Critical Pitfalls

Research surfaced 11 pitfalls. The top 5 that affect the v1 build directly:

1. **No kill switch / runaway bot** — Day-1 requirement. Implement a hard daily loss limit that halts all agents and cancels all open orders before placing a single real trade. Kill switch must be reachable in under 30 seconds from any device (Telegram command, HTTP endpoint) — not SSH-only. Test it weekly.

2. **LLM risk rules in prompts instead of code** — Never. Risk logic in prompts has no enforcement guarantee; LLMs hallucinate, misread state, and can be adversarially injected via news content. All risk rules are Python if statements in RiskEngine, running after the LLM decision, before any order touches the broker.

3. **Duplicate orders from retry logic** — Assign a client-generated UUID to every order before submission. Before any retry, query order status by clientOrderId first — only retry if the exchange returns "order not found." A centralized order manager that all agents submit through is the only architecture that prevents multi-agent duplicates.

4. **Stale data feeding bad signals** — Implement data freshness timestamps on every signal. If price data is older than 30 seconds or news is older than the current cycle window: halt trading, alert, and log. Never proceed with a stale snapshot. Implement WebSocket application-level heartbeat (PING/PONG) — TCP keepalive does not guarantee data delivery.

5. **API key security** — Never enable withdrawal permissions on any API key used by the trading system. API keys live in a secrets manager, never in .env files, never in code, never in any file that touches git. .gitignore the .env file on day 1. Separate key pairs per environment (dev/paper/live).

Additional high-priority pitfalls: lookahead bias in backtests (use backtests for risk mechanics validation only), slippage modeling (mandatory penalty of 0.1-1% per side depending on asset), and prompt injection via news content (sanitize and summarize external text in an isolated LLM call before the decision agent sees it).

---

## Implications for Roadmap

Based on the dependency graph in ARCHITECTURE.md and the feature tiers in FEATURES.md, the natural build order is 6 phases:

### Phase 1: Core Infrastructure + Safety Layer
**Rationale:** The event bus, clock abstraction, portfolio tracker, and risk engine have no dependencies but everything else depends on them. The kill switch and API key security belong here as day-1 prerequisites — no live connection to any exchange before these exist. The risk engine is built here (empty rules initially) to establish the boundary early.
**Delivers:** Event bus, typed events, unified clock abstraction, portfolio tracker, risk engine skeleton, kill switch, secrets management
**Features addressed:** Kill switch, max position size limit, daily loss limit, max drawdown circuit breaker, config-driven parameters
**Pitfalls prevented:** No kill switch (P5), API key security (P11), LLM-gated risk rules (anti-pattern)
**Research flag:** Standard patterns — no deeper research needed

### Phase 2: Data Pipeline
**Rationale:** Agents need data before they can do anything. Data feeds must be built and validated before any agent code is written, or agents will be tested against incorrect data. This phase also establishes the data freshness validation required to prevent stale-data trades.
**Delivers:** DataEngine, feed adapters (Binance WebSocket, Alpaca market data), bar aggregator, technical indicators (RSI/MACD/BB via pandas-ta), news ingestion with timestamp validation, historical OHLCV cached to Parquet
**Features addressed:** OHLCV data ingestion, news/sentiment signal ingestion
**Pitfalls prevented:** Stale data (P8), lookahead bias groundwork (P3)
**Stack:** ccxt 4.5.51 (Binance), alpaca-py 0.43.4 (equities), pandas-ta 0.3.14b, QuestDB (OHLCV storage)
**Research flag:** Needs research — data normalization across ccxt and alpaca-py tick/bar format differences; survivorship-bias-free historical data source selection and pricing

### Phase 3: Single-Agent Decision Loop + Broker Abstraction
**Rationale:** This is the core v1 deliverable. Build the BrokerInterface ABC and paper broker first so the full pipeline can be exercised before any real money is involved. Get one agent producing reliable structured output — structured Pydantic order output, reasoning log, paper execution — before adding any coordination overhead.
**Delivers:** BrokerInterface ABC, PaperBroker (with mandatory slippage simulation), ExecutionEngine, single LLM agent decision loop, ContextBuilder, structured order model (Pydantic), agent reasoning log (JSON per cycle), risk rules populated
**Features addressed:** Agent decision loop, structured order output, paper trading mode, live trading bridge (paper only initially), position tracking, agent reasoning log
**Pitfalls prevented:** Agents calling broker APIs directly (anti-pattern), duplicate orders (P7), slippage modeling (P6), LLM hallucinated rationales (P2)
**Stack:** LangGraph 1.1.10, LangChain 1.2.17, Pydantic 2.13.3, anthropic/openai SDKs, Langfuse 4.5.1
**Research flag:** Standard patterns — LangGraph StateGraph for single-agent is well-documented

### Phase 4: Backtest Infrastructure
**Rationale:** Before connecting to live markets, validate the pipeline end-to-end on historical data. Build the BacktestBroker and BacktestClock here. The unified clock abstraction from Phase 1 makes this a matter of injecting a different clock and broker — no agent or risk code changes. Explicitly: backtesting is for validating risk mechanics and data pipeline correctness, not for measuring LLM signal quality.
**Delivers:** BacktestClock, BacktestBroker (historical fill simulation with slippage model), backtest runner (drives clock, replays events), backtest metrics (Sharpe, max drawdown, CAGR, win rate)
**Features addressed:** Pipeline validation, risk mechanics verification
**Pitfalls prevented:** Look-ahead bias (P3), survivorship bias (P4), slippage modeling (P6), different code paths for backtest and live (anti-pattern)
**Stack:** Parquet files for OHLCV replay
**Research flag:** Needs research — point-in-time data options for equities backtesting; crypto universe construction from exchange listing history

### Phase 5: Live Broker Adapters + Hardening
**Rationale:** Only after the full pipeline has been validated on historical data and paper trading should live broker adapters be built. Live adapters implement the same BrokerInterface already defined in Phase 3 — this phase is surgical. Hardening includes order idempotency (clientOrderId + status check before retry), position reconciliation against exchange state on startup, and the kill switch wired to an external trigger (Telegram/HTTP).
**Delivers:** BinanceBroker, AlpacaBroker (live), order idempotency layer (UUID + status-before-retry), position reconciliation on startup, external kill switch endpoint (Telegram bot or HTTP), structured logging with PII scrubbing
**Features addressed:** Live trading bridge, position tracking (reconciled against exchange), kill switch (externally triggerable)
**Pitfalls prevented:** Duplicate orders in production (P7), runaway bot (P5), API key security final audit (P11), stale data in live (P8)
**Stack:** ccxt.pro WebSocket for Binance, alpaca-py streaming, Redis pub/sub for kill switch broadcast, structlog
**Research flag:** Needs research — Alpaca paper-to-live API behavioral differences; Binance rate limit token-bucket behavior under parallel analyst fan-out

### Phase 6: Multi-Agent Analyst Team
**Rationale:** Only after the single-agent loop has run for several weeks on paper and then live with small size does it make sense to add coordination overhead. The trigger for this phase is observable in reasoning logs: single-agent decisions feel uninformed about specific signal types, or agent overconfidence is visible. Multi-agent adds genuine value only when you understand what the single agent is lacking.
**Delivers:** Analyst agent suite (fundamental, technical, sentiment, macro), Orchestrator (async fan-out via asyncio.gather, structured report collection), bull/bear debate protocol, human-in-the-loop approval gate (LangGraph-native checkpoint), inter-agent shared scratchpad (typed Pydantic state, not free-text), cross-agent consensus threshold
**Features addressed:** Multi-agent analyst team, bull/bear debate, human-in-the-loop gate, inter-agent shared scratchpad, cross-agent consensus threshold
**Pitfalls prevented:** Free-form string passing between agents (anti-pattern), shared mutable state without ownership (anti-pattern), prompt injection via upstream agent (P10)
**Stack:** LangGraph StateGraph (multi-agent), Redis (shared agent state + pub/sub), agent memory (episodic store)
**Research flag:** Needs research — LangGraph multi-agent coordination patterns (supervisor vs. peer-to-peer vs. hierarchical); LangGraph human-in-the-loop checkpoint configuration

### Phase Ordering Rationale

- **Infrastructure before agents:** The event bus, portfolio tracker, and risk engine skeleton must exist before any agent code is written. Establishing the risk boundary early prevents it from being bolted on later with leaky abstractions.
- **Data before agents:** Agents tested against wrong or stale data produce false confidence. The data freshness validation and timestamp discipline in Phase 2 are required for safe agent operation.
- **Backtest before live:** The entire pipeline must be validated on historical data before real money is connected. The unified clock makes this a broker swap, not a code rewrite.
- **Single-agent before multi-agent:** Multi-agent coordination is overhead that only pays off when the single-agent bottleneck is identified. Run the single-agent loop for weeks before adding analysts.
- **Paper trading throughout:** Every new agent behavior is validated on paper before live capital is risked. Position size limits start small and scale up only after observed behavior matches expected behavior.

### Research Flags

**Phases needing deeper research during planning:**
- **Phase 2:** Data normalization across ccxt and alpaca-py (bar/tick format differences); survivorship-bias-free data source options and pricing for equities historical data
- **Phase 4:** Point-in-time data source selection for equities; crypto universe construction methodology
- **Phase 5:** Alpaca paper vs. live API behavioral differences; Binance rate limit token-bucket behavior under parallel fan-out load
- **Phase 6:** LangGraph multi-agent coordination pattern selection (supervisor vs. peer-to-peer); human-in-the-loop checkpoint configuration specifics

**Phases with standard patterns (skip additional research):**
- **Phase 1:** Event bus and portfolio tracker patterns are well-documented in NautilusTrader and general event-driven trading literature
- **Phase 3:** Single-agent LangGraph loop is extensively documented; Pydantic structured outputs from LLMs are a solved pattern

---

## Confidence Assessment

| Area | Confidence | Notes |
|------|------------|-------|
| Stack | HIGH | All versions verified against PyPI; choices corroborated by TradingAgents reference implementation and production framework benchmarks |
| Features | HIGH | Cross-referenced against 3 academic papers (TradingAgents, FinCon, FinMem), open-source frameworks, and industry sources; feature dependencies explicitly mapped |
| Architecture | HIGH | Corroborated across NautilusTrader docs, TradingAgents paper, QuantFlow, and multiple production harness references; patterns are stable and well-understood |
| Pitfalls | HIGH | Backed by published post-mortems (Knight Capital), academic security research (TradeTrap), OWASP guidance, and community consensus from multiple independent sources |

**Overall confidence:** HIGH

### Gaps to Address

- **Equities data provider selection**: The research recommends polygon-io or Tiingo for survivorship-bias-free historical data, but specific plan pricing/coverage tiers were not benchmarked. Validate the specific plan needed for the target universe before data pipeline design.
- **Crypto historical universe construction**: Exchange listing/delisting history for survivorship-bias-free crypto backtesting is non-trivial. For v1, this gap is acceptable (use live-forward data only); it must be addressed before any historical backtest claims are taken seriously.
- **LLM cost at operating cadence**: The cost of running a multi-analyst fan-out at 5-minute decision cadence across N symbols was not calculated. Langfuse token tracking will surface this in Phase 3, but a rough estimate should inform whether GPT-4o-mini is acceptable for all analyst agents or only some.
- **Broker paper-to-live behavioral differences**: Alpaca paper fills immediately at any price with no spread; live has spread, partial fills, and REG T rules. The slippage model in the PaperBroker must explicitly close this gap — otherwise paper performance will systematically overstate live performance.
- **Position reconciliation policy**: The specific reconciliation frequency and conflict resolution policy (internal state disagrees with exchange state) need to be defined during Phase 5 planning.

---

## Sources

### Primary (HIGH confidence)
- [TradingAgents paper arXiv 2412.20138](https://arxiv.org/abs/2412.20138) — multi-agent role structure, LangGraph orchestration, risk layer positioning
- [TradingAgents GitHub](https://github.com/TauricResearch/TradingAgents) — reference implementation confirming stack choices
- [NautilusTrader Architecture Docs](https://nautilustrader.io/docs/latest/concepts/architecture/) — ports and adapters pattern, FSM lifecycle, message bus design, backtest/live parity
- [FinCon paper arXiv 2407.06567](https://arxiv.org/html/2407.06567v3) — manager-analyst hierarchy, risk control component (NeurIPS 2024)
- [FinMem paper arXiv 2311.13743](https://arxiv.org/abs/2311.13743) — layered agent memory with reflection loop
- [TradeTrap paper arXiv 2512.02261](https://arxiv.org/html/2512.02261v1) — adversarial vulnerabilities, state injection attacks on LLM trading agents
- PyPI verified: langgraph 1.1.10, langchain 1.2.17, pydantic 2.13.3, ccxt 4.5.51, alpaca-py 0.43.4, anthropic 0.97.0, openai 2.33.0, langfuse 4.5.1
- [OWASP LLM01:2025 Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) — prompt injection security guidance

### Secondary (MEDIUM confidence)
- [QuantStart Backtesting Guide](https://www.quantstart.com/articles/Successful-Backtesting-of-Algorithmic-Trading-Strategies-Part-I/) — look-ahead bias, survivorship bias patterns
- [QuestDB benchmarks](https://questdb.com/blog/timescaledb-vs-questdb-comparison/) — OHLCV ingestion performance comparison
- [DataCamp: CrewAI vs LangGraph vs AutoGen](https://www.datacamp.com/tutorial/crewai-vs-langgraph-vs-autogen) — framework comparison rationale
- [Langfuse MIT expansion confirmed June 2025](https://www.getmaxim.ai/articles/top-5-leading-agent-observability-tools-in-2025/)
- [Henricodolfing Knight Capital case study](https://www.henricodolfing.ch/en/case-study-4-the-440-million-software-error-at-knight-capital/) — kill switch rationale

### Tertiary (informational)
- [LLM trading survey arXiv 2408.06361](https://arxiv.org/html/2408.06361v2) — broad LLM trading agent landscape
- [Lookahead bias in LLM backtesting arXiv 2512.23847](https://arxiv.org/html/2512.23847v1) — structural lookahead bias mechanism
- Community sources: Coin Bureau, Bitunix, Alpaca docs, 3commas — practical implementation guidance

---
*Research completed: 2026-05-02*
*Ready for roadmap: yes*

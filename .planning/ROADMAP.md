# Roadmap: Trading Agent Harness

## Overview

Build a Python harness for LLM-powered trading agents from the ground up, in strict dependency order. The sequence is non-negotiable: establish the safety and infrastructure foundation first so risk controls are never bolted on later; build a trustworthy data pipeline before any agent sees market data; deliver a complete single-agent loop running on paper with full risk enforcement; make every agent decision observable and auditable before any real capital moves; connect live brokers only after the pipeline is validated end-to-end; add multi-agent coordination last, once single-agent behavior is understood.

## Phases

**Phase Numbering:**
- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [ ] **Phase 1: Core Infrastructure & Safety** - Event bus, clock abstraction, kill switch, secrets management — the foundation everything else depends on
- [x] **Phase 2: Data Pipeline** - OHLCV + news ingestion, technical indicators, data quality validation — agents cannot reason without trustworthy data
- [x] **Phase 3: Single-Agent Loop & Paper Trading** - LLM provider abstraction, agent decision loop, risk engine, paper broker — the core v1 deliverable
- [x] **Phase 4: Observability** - Reasoning trace store, decision replay, LLM cost tracking — required before live capital is risked (completed 2026-05-04)
- [ ] **Phase 5: Live Broker Adapters** - Connect Alpaca and ccxt to real markets, order idempotency, position reconciliation
- [ ] **Phase 6: Multi-Agent Coordination** - Concurrent agents, inter-agent signal sharing via event bus

## Phase Details

### Phase 1: Core Infrastructure & Safety
**Goal**: The harness has a typed event bus, unified clock abstraction, kill switch with circuit breakers, and secure secrets management — every downstream component can be built on these primitives.
**Depends on**: Nothing (first phase)
**Requirements**: INFRA-01, INFRA-02, INFRA-03, INFRA-04
**Success Criteria** (what must be TRUE):
  1. A typed event can be published to the bus and a subscriber receives it — market data, signal, order, and system event types all work without type errors
  2. The clock abstraction returns consistent time in both real-time and simulated modes — the same consumer code runs in both without modification
  3. Triggering the kill switch (manual, max drawdown threshold, or daily loss limit) halts the harness before any order is submitted — confirmed in a test run
  4. API keys are loaded through the secrets manager and are absent from source code, git history, and plain environment variables — confirmed by grepping the repo
**Plans**: 5 plans
Plans:
- [x] 01-01-PLAN.md — Project scaffold: pyproject.toml, src/ layout, .gitignore, .env.example, conftest
- [x] 01-02-PLAN.md — Event types + EventBus: events.py, bus.py, full test coverage (INFRA-01)
- [x] 01-03-PLAN.md — Clock abstraction: Clock ABC, LiveClock, SimulatedClock, test coverage (INFRA-02)
- [x] 01-04-PLAN.md — Kill switch + circuit breakers: RiskState, KillSwitch, CircuitBreakerMiddleware (INFRA-03)
- [x] 01-05-PLAN.md — Settings + secrets: BaseSettings, load_settings(), .env, test coverage (INFRA-04)
**UI hint**: no

### Phase 2: Data Pipeline
**Goal**: The harness ingests OHLCV bar data and news/sentiment feeds from both a crypto exchange and an equities feed, computes technical indicators on live bars, and validates data quality before delivering anything to agents.
**Depends on**: Phase 1
**Requirements**: DATA-01, DATA-02, DATA-03, DATA-04
**Success Criteria** (what must be TRUE):
  1. OHLCV bars from Binance (crypto) and Alpaca (equities) appear on the event bus with a consistent schema — user can observe bars being emitted in a test run
  2. News items are ingested with validated timestamps and a synthetic future-dated item is rejected — confirmed in logs
  3. Technical indicators (moving average, RSI, volume metric) are computed on bar data and are present as agent-input payloads in a test run
  4. A deliberately stale feed or a gap in bar data triggers a data quality alert and halts agent data delivery — verified by simulating a dropped feed
**Plans**: 6 plans
Plans:
- [x] 02-01-PLAN.md — Events + Settings extension: BarEvent fields, IndicatorEvent, NewsEvent, DATA_QUALITY_VIOLATION, IndicatorSettings, install ccxt/alpaca-py/talipp (DATA-01..04 schema)
- [x] 02-02-PLAN.md — BinanceAdapter: ccxt.pro WebSocket OHLCV streaming with closed-bar dedup (DATA-01)
- [x] 02-03-PLAN.md — AlpacaAdapter + StubNewsAdapter: equity bars + news with future-date gating; synthetic crypto news (DATA-01, DATA-02)
- [x] 02-04-PLAN.md — IndicatorEngine: talipp SMA/RSI/VWAP with warmup suppression and UTC daily VWAP reset (DATA-03)
- [x] 02-05-PLAN.md — DataQualityMonitor: anomalous tick / bar gap / stale feed checks with per-symbol halt (DATA-04)
- [x] 02-06-PLAN.md — DataPipeline composition + integration tests + REQUIREMENTS.md traceability (DATA-01..04)
**UI hint**: no

### Phase 3: Single-Agent Loop & Paper Trading
**Goal**: A single LLM agent receives market data and indicators, produces a structured trade signal, passes it through the risk engine, and executes against a paper broker with slippage simulation — the complete pipeline runs end-to-end.
**Depends on**: Phase 2
**Requirements**: AGENT-01, AGENT-02, AGENT-04, RISK-01, RISK-02
**Success Criteria** (what must be TRUE):
  1. Swapping the agent's LLM provider (e.g. Claude to GPT-4o) requires only a config value change — no code changes, verified by switching and running a full decision cycle
  2. The agent produces a structured trade signal (symbol, direction, size, rationale) for a given market context — output is a valid Pydantic model, not free text
  3. An order that violates a position limit, per-trade size cap, or daily loss limit is rejected by the risk engine before reaching the broker — confirmed by a test run with a rule-violating signal
  4. The paper broker executes an approved order with configurable slippage and the resulting position is tracked — fill confirmation and updated position are visible in logs
  5. Every agent decision cycle produces a structured JSON log entry with inputs, reasoning steps, signal emitted, and timestamp — entries are present and well-formed after a run
**Plans**: 6 plans
Plans:
- [x] 03-01-PLAN.md — Events + Settings + deps: TradeSignal, FillEvent, RISK_VIOLATION, AgentSettings, RiskSettings extensions, LangGraph/LangChain install, Wave 0 stubs
- [x] 03-02-PLAN.md — LLMProvider: init_chat_model + with_structured_output(TradeSignal) abstraction (AGENT-01)
- [x] 03-03-PLAN.md — RiskEngine + PaperBroker: hard-rule enforcement + simulated fills with 5 bps slippage (RISK-01, RISK-02)
- [x] 03-04-PLAN.md — DecisionLogger: async SQLite writer, one row per decision cycle (AGENT-04)
- [x] 03-05-PLAN.md — AgentLoop + LangGraph: 4-node graph + EventBus subscriber wiring all components (AGENT-02)
- [x] 03-06-PLAN.md — TradingPipeline composition + end-to-end integration tests + REQUIREMENTS.md traceability
**UI hint**: no

### Phase 4: Observability
**Goal**: Every agent decision is persistently stored and reviewable — the user can browse reasoning traces, step back through any historical decision cycle, and query total LLM token cost across runs.
**Depends on**: Phase 3
**Requirements**: OBS-01, OBS-02, OBS-03
**Success Criteria** (what must be TRUE):
  1. After a multi-cycle run, the user can query the reasoning store by agent and time range and retrieve every decision record — inputs, reasoning, decision, and outcome are all present
  2. The user can select any past decision cycle and replay it — seeing the exact market data snapshot, indicator values, and reasoning that produced the decision at that point in time
  3. The user can query total token usage and estimated LLM cost per agent and in aggregate across all decision cycles — the number is correct and updates after each run
**Plans**: 3 plans
Plans:
- [x] 04-01-PLAN.md — Wave 0: install langfuse==4.5.1 and rich>=13.0.0, document Langfuse env vars in .env.example, scaffold tests/observability/ and tests/cli/ failing stubs (OBS-01..03 prerequisite)
- [x] 04-02-PLAN.md — Wave 1: ObservabilitySettings + Langfuse CallbackHandler injection in AgentLoop, get_client().shutdown() on stop (OBS-01, OBS-03)
- [x] 04-03-PLAN.md — Wave 1: QueryEngine + python -m trading_harness.cli decisions list/show with rich rendering, 7 D-09 panels (OBS-01, OBS-02)
**UI hint**: no

### Phase 5: Live Broker Adapters
**Goal**: The harness connects to Alpaca (equities) and a ccxt-compatible exchange (crypto) for real-money execution, with order idempotency, position reconciliation on startup, and the kill switch wired to an external trigger.
**Depends on**: Phase 4
**Requirements**: RISK-03
**Success Criteria** (what must be TRUE):
  1. Switching from paper to live mode requires only a config change — the agent and risk engine code are identical, verified by comparing the two execution paths
  2. A retry of a previously submitted order checks exchange status by order ID before re-submitting — duplicate orders do not reach the exchange, confirmed by a test with a simulated timeout
  3. On startup, the harness reconciles its internal position state against the exchange's current holdings and logs any discrepancy before trading begins
  4. The kill switch can be triggered from a non-SSH interface (HTTP endpoint or Telegram command) within 30 seconds — confirmed by a live test
**Plans**: 5 plans
Plans:
**Wave 1**
- [x] 05-01-PLAN.md — Wave 0 foundation: events.POSITION_RECONCILIATION, LiveBrokerSettings + EXECUTION_MODE, BrokerABC, PaperBroker retrofit, OrdersTable, aiohttp dep, RED test scaffolding (RISK-03)
- [x] 05-02-PLAN.md — Wave 1: AlpacaLiveBroker via alpaca-py with asyncio.to_thread, idempotency, reconciliation (RISK-03)
- [x] 05-03-PLAN.md — Wave 1: BinanceLiveBroker via ccxt.async_support with OrderNotFound idempotency, balance reconciliation (RISK-03)
- [x] 05-04-PLAN.md — Wave 1: KillServer (aiohttp, hmac.compare_digest) + Reconciler timeout wrapper (RISK-03)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 05-05-PLAN.md — Wave 2: TradingPipeline mode-aware integration + live-mode integration tests (RISK-03)
**UI hint**: no

### Phase 6: Multi-Agent Coordination
**Goal**: Multiple agents run concurrently in a single harness session, share signals and reasoning with each other via the event bus, and each agent's decisions are logged and queryable independently.
**Depends on**: Phase 5
**Requirements**: AGENT-03
**Success Criteria** (what must be TRUE):
  1. Two or more agents run concurrently — each produces independent decision cycles without blocking the other, confirmed by observing parallel log entries
  2. An agent publishes a signal or reasoning excerpt to the event bus and another agent receives it as a typed input in the same cycle — confirmed in a test run
  3. Each agent's reasoning trace is stored and queryable by agent ID — the user can retrieve only one agent's decision history without seeing another's
**Plans**: 3 plans
Plans:
- [x] 06-01-PLAN.md — Wave 1: PeerSignalEvent + EventType.PEER_SIGNAL + AGENTS_CONFIG_PATH setting + DecisionLogger agent_id index + RED test scaffolds (AGENT-03 prerequisite)
- [x] 06-02-PLAN.md — Wave 2: AgentLoop extension — symbol filter + peer subscribe/self-exclude + peer publish + per-agent system_prompt + graph.py AgentState extensions (AGENT-03)
- [x] 06-03-PLAN.md — Wave 3: TradingPipeline._load_agent_loops + agents.toml example + end-to-end multi-agent integration tests + REQUIREMENTS.md update (AGENT-03)
**UI hint**: no

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Core Infrastructure & Safety | 5/5 | Complete | 2026-05-02 |
| 2. Data Pipeline | 6/6 | Complete | 2026-05-02 |
| 3. Single-Agent Loop & Paper Trading | 6/6 | Complete | 2026-05-03 |
| 4. Observability | 3/3 | Complete    | 2026-05-04 |
| 5. Live Broker Adapters | 0/5 | Planned | - |
| 6. Multi-Agent Coordination | 0/TBD | Not started | - |

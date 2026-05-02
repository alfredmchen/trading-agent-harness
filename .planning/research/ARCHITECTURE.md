# Architecture Research

**Domain:** LLM-powered multi-agent trading harness (crypto + equities)
**Researched:** 2026-05-02
**Confidence:** HIGH (corroborated across NautilusTrader docs, TradingAgents paper, production harness guides)

---

## Standard Architecture

### System Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                        DATA INGESTION LAYER                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐               │
│  │  MarketFeed  │  │  NewsFeed    │  │HistoricalDB  │               │
│  │(Binance/     │  │(RSS/Alpha    │  │(OHLCV cache/ │               │
│  │ Alpaca WS)   │  │ Vantage/etc) │  │ SQLite/Parq) │               │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘               │
│         └─────────────────┴─────────────────┘                       │
│                           ↓                                          │
│                    DataEngine (normalizes,                           │
│                    routes, emits events)                             │
├─────────────────────────────────────────────────────────────────────┤
│                     SIGNAL / CONTEXT LAYER                           │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐               │
│  │ TechIndicator│  │SentimentProc │  │ ContextBuilder│              │
│  │ (RSI/MACD/BB)│  │(news scoring)│  │(prompt packer)│              │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘               │
│         └─────────────────┴─────────────────┘                       │
├─────────────────────────────────────────────────────────────────────┤
│                       AGENT REASONING LAYER                          │
│  ┌────────────┐  ┌───────────┐  ┌──────────┐  ┌──────────────┐     │
│  │FundamentalA│  │TechnicalA │  │SentimentA│  │ MacroA       │     │
│  └─────┬──────┘  └─────┬─────┘  └────┬─────┘  └──────┬───────┘     │
│        └───────────────┴─────────────┴───────────────┘             │
│                           ↓  (structured reports → shared state)    │
│               ┌──────────────────────┐                              │
│               │   Orchestrator /     │                              │
│               │   Trader Agent       │                              │
│               └──────────┬───────────┘                              │
├──────────────────────────┼──────────────────────────────────────────┤
│                     RISK LAYER                                       │
│  ┌───────────────────────────────────────────────────────────────┐  │
│  │  RiskEngine (hard-coded Python — not prompts)                  │  │
│  │  • Position limits  • Max drawdown  • Daily loss cap           │  │
│  │  • Buying power floor  • Volatility gates  • Kill switch       │  │
│  └───────────────────────────┬───────────────────────────────────┘  │
├──────────────────────────────┼──────────────────────────────────────┤
│                   EXECUTION LAYER                                    │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  ExecutionEngine                                              │   │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────────┐   │   │
│  │  │ BrokerAdapter│  │PaperBroker   │  │ BacktestBroker   │   │   │
│  │  │(Binance /    │  │(simulated    │  │(historical fills)│   │   │
│  │  │ Alpaca live) │  │ fills)       │  │                  │   │   │
│  │  └──────────────┘  └──────────────┘  └──────────────────┘   │   │
│  └──────────────────────────────────────────────────────────────┘   │
├─────────────────────────────────────────────────────────────────────┤
│                     PERSISTENCE LAYER                                │
│  ┌───────────────┐  ┌──────────────┐  ┌──────────────────────┐     │
│  │  Trade Log    │  │ Agent Memory │  │  Portfolio State     │     │
│  │  (SQLite/CSV) │  │ (key-value / │  │  (positions, P&L,    │     │
│  │               │  │  vector DB)  │  │  equity curve)       │     │
│  └───────────────┘  └──────────────┘  └──────────────────────┘     │
└─────────────────────────────────────────────────────────────────────┘
```

### Component Responsibilities

| Component | Responsibility | Typical Implementation |
|-----------|----------------|------------------------|
| DataEngine | Normalizes raw feeds, aggregates ticks into bars, emits typed events | asyncio WebSocket consumers + bar aggregator |
| ContextBuilder | Packs OHLCV + indicators + news into a prompt-ready structure | Jinja2 templates or dataclass serializers |
| Analyst Agents | Each agent calls the LLM with specialized prompts; returns structured report | LangChain / direct API call, pydantic output schema |
| Orchestrator | Fans out to analyst agents, collects reports, synthesizes into trader decision | LangGraph StateGraph or custom asyncio orchestrator |
| RiskEngine | Pure Python guards that run after LLM decision, before any order touches broker | Hard-coded if/else — never LLM-gated |
| ExecutionEngine | Routes approved orders to the correct broker adapter; tracks fills | Adapter pattern with a common `BrokerInterface` ABC |
| BrokerAdapter | Wraps exchange/broker API (Binance, Coinbase, Alpaca) behind unified interface | Thin REST/WS wrapper implementing `BrokerInterface` |
| PaperBroker | Simulates fills using live market data; same interface as live broker | In-memory order book, realistic slippage model |
| BacktestBroker | Replays historical data through the same pipeline; simulates fills from OHLCV | Clock-controlled event replay, vectorized or tick-by-tick |
| PortfolioTracker | Maintains current positions, cash, equity curve, unrealized P&L | In-memory state with periodic flush to SQLite |
| AgentMemory | Stores per-agent episodic memory (past decisions, outcomes) for context injection | Simple key-value store; optionally vector DB for semantic recall |

---

## Recommended Project Structure

```
trading-agent-harness/
├── harness/
│   ├── __init__.py
│   ├── core/
│   │   ├── events.py           # Event type definitions (MarketBar, Signal, Order, Fill, RiskBreach)
│   │   ├── message_bus.py      # Lightweight pub/sub event bus
│   │   ├── clock.py            # Unified clock abstraction (live wall-clock vs backtest clock)
│   │   └── portfolio.py        # Portfolio state, position tracking, equity curve
│   ├── data/
│   │   ├── feeds/
│   │   │   ├── base.py         # DataFeed ABC
│   │   │   ├── binance.py      # Binance WebSocket feed
│   │   │   ├── alpaca.py       # Alpaca market data feed
│   │   │   └── historical.py   # Parquet/CSV replay feed
│   │   ├── aggregator.py       # Tick → OHLCV bar aggregation
│   │   ├── indicators.py       # RSI, MACD, Bollinger Bands, etc.
│   │   └── news.py             # News/sentiment ingestion + scoring
│   ├── agents/
│   │   ├── base.py             # BaseAgent ABC: run(), pause(), stop(), state machine
│   │   ├── context.py          # ContextBuilder: assembles prompt input from market state
│   │   ├── analysts/
│   │   │   ├── fundamental.py
│   │   │   ├── technical.py
│   │   │   ├── sentiment.py
│   │   │   └── macro.py
│   │   ├── trader.py           # Trader agent: synthesizes analyst reports → decision
│   │   ├── orchestrator.py     # Fans out to analysts, runs debate/synthesis, calls trader
│   │   └── memory.py           # Per-agent episodic memory store
│   ├── risk/
│   │   ├── engine.py           # RiskEngine: validates orders, enforces all hard limits
│   │   ├── rules.py            # Individual rule classes (PositionLimit, DrawdownGuard, etc.)
│   │   └── models.py           # RiskConfig dataclass, RiskViolation types
│   ├── execution/
│   │   ├── engine.py           # ExecutionEngine: routes approved orders to broker adapters
│   │   ├── broker/
│   │   │   ├── base.py         # BrokerInterface ABC
│   │   │   ├── binance.py      # Live Binance adapter
│   │   │   ├── alpaca.py       # Live Alpaca adapter
│   │   │   ├── paper.py        # PaperBroker (simulated fills, live prices)
│   │   │   └── backtest.py     # BacktestBroker (historical fill simulation)
│   │   └── order.py            # Order/Fill domain models
│   ├── backtest/
│   │   ├── engine.py           # Backtest runner: drives clock, replays events
│   │   └── metrics.py          # Sharpe, max drawdown, win rate, etc.
│   └── config/
│       ├── settings.py         # Environment-based config (Pydantic BaseSettings)
│       └── schemas.py          # Shared pydantic models
├── agents/                     # User-defined agent configurations (YAML or Python)
├── scripts/
│   ├── run_live.py
│   ├── run_paper.py
│   └── run_backtest.py
├── tests/
│   ├── unit/
│   └── integration/
├── notebooks/                  # Research, signal analysis, backtest result review
├── data/
│   ├── historical/             # Cached OHLCV parquet files
│   └── logs/                   # Trade logs, agent decision logs
└── config.yaml                 # Default runtime configuration
```

### Structure Rationale

- **harness/core/**: The event bus, clock, and portfolio tracker are the shared kernel — everything else depends on these. Isolating them makes the kernel testable in isolation.
- **harness/data/**: Separated from agents because data ingestion runs independently; agents are consumers, not data owners.
- **harness/agents/**: The context builder lives here, not in data, because "what to tell the LLM" is an agent concern, not a data concern.
- **harness/risk/**: Entirely standalone — the risk engine must have zero imports from agent code. This enforces that risk cannot be bypassed by agent-layer changes.
- **harness/execution/broker/**: The adapter pattern here is the critical seam. `paper.py` and `backtest.py` implement the same interface as `binance.py` — the rest of the system never knows the difference.
- **harness/backtest/**: Backtest runner is separate from live runner but calls the same pipeline components; only the clock and broker adapter differ.

---

## Architectural Patterns

### Pattern 1: Ports and Adapters (Hexagonal Architecture) for Broker Abstraction

**What:** Define a `BrokerInterface` abstract base class with methods: `submit_order()`, `cancel_order()`, `get_positions()`, `get_account()`. Every broker (Binance live, Alpaca live, paper, backtest) implements this interface. The rest of the system only talks to `BrokerInterface` — never to a specific broker directly.

**When to use:** Always. This is the single most load-bearing architectural decision. It makes paper-to-live switching a one-line config change, and makes backtesting possible without any code change to the agent or risk layers.

**Trade-offs:** Requires discipline to keep the interface minimal enough that all adapters can implement it cleanly. Broker-specific features (e.g., futures margining) need careful abstraction.

**Example:**
```python
from abc import ABC, abstractmethod
from harness.execution.order import Order, Fill

class BrokerInterface(ABC):
    @abstractmethod
    async def submit_order(self, order: Order) -> Fill: ...

    @abstractmethod
    async def cancel_order(self, order_id: str) -> bool: ...

    @abstractmethod
    def get_positions(self) -> dict[str, float]: ...

# PaperBroker, BacktestBroker, BinanceBroker, AlpacaBroker all implement this.
# ExecutionEngine only imports BrokerInterface.
```

### Pattern 2: Event Bus with Explicit Typed Events

**What:** A central synchronous pub/sub bus where every component publishes and subscribes to typed events (dataclasses or pydantic models). No direct inter-component method calls except through the bus. Event types: `MarketBar`, `NewsEvent`, `Signal`, `Order`, `Fill`, `RiskBreach`, `AgentDecision`.

**When to use:** This is the canonical pattern for trading systems. NautilusTrader, QSTrader, and QuantFlow all converge on it. The key reason: it decouples components so the backtest engine can inject events at exactly the same points as live data, making backtest-to-live parity automatic.

**Trade-offs:** Harder to debug than direct calls (need event tracing). Synchronous bus is simpler and sufficient for a single-process Python harness; async bus adds complexity without benefit unless you need true parallelism.

**Example:**
```python
from dataclasses import dataclass
from enum import auto, Enum

class EventType(Enum):
    BAR = auto()
    SIGNAL = auto()
    ORDER_SUBMITTED = auto()
    ORDER_FILLED = auto()
    RISK_BREACH = auto()

@dataclass
class MarketBar:
    type: EventType = EventType.BAR
    symbol: str = ""
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0
    volume: float = 0.0
    timestamp: int = 0

class MessageBus:
    def __init__(self):
        self._subscribers: dict[EventType, list] = {}

    def subscribe(self, event_type: EventType, handler):
        self._subscribers.setdefault(event_type, []).append(handler)

    def publish(self, event):
        for handler in self._subscribers.get(event.type, []):
            try:
                handler(event)
            except Exception as e:
                # log but don't let one handler crash the bus
                ...
```

### Pattern 3: Risk Engine as an Uncrossable Boundary

**What:** The risk engine is a pure-Python gatekeeping layer with zero LLM involvement. Every order from every agent passes through it. Risk rules are Python `if` statements — not prompts, not LLM calls, not configurable at runtime without a code deploy. The risk engine can veto, resize, or convert any order.

**When to use:** Always, without exception. This pattern comes from the realization (backed by the TradeTrap paper and real incidents) that LLMs hallucinate, misread state, and can be adversarially manipulated. The risk layer is the last line of defense before real money moves.

**Trade-offs:** Risk rules must be explicitly coded for every scenario. There is no emergent risk reasoning — that is the point. Flexibility is sacrificed intentionally for determinism.

**Example:**
```python
class RiskEngine:
    def __init__(self, config: RiskConfig, portfolio: Portfolio):
        self._config = config
        self._portfolio = portfolio

    def validate(self, order: Order) -> tuple[bool, str]:
        """Returns (approved, reason). Hard rules, no exceptions."""
        if order.quantity * order.price > self._config.max_order_size_usd:
            return False, f"Order size exceeds max ${self._config.max_order_size_usd}"
        if self._portfolio.drawdown_pct > self._config.max_drawdown_pct:
            return False, f"Portfolio drawdown {self._portfolio.drawdown_pct:.1%} exceeds limit"
        if self._portfolio.daily_loss_usd > self._config.daily_loss_cap_usd:
            return False, "Daily loss cap reached"
        return True, "approved"
```

### Pattern 4: Agent Lifecycle as a Finite State Machine

**What:** Each agent has explicit states: `UNINITIALIZED → READY → RUNNING → PAUSED → STOPPED → FAULTED`. State transitions are triggered by the orchestrator, not self-reported by the agent. The orchestrator is the single source of truth for agent state. This mirrors the NautilusTrader component model.

**When to use:** Critical for a harness running real money. You need deterministic pause/resume (e.g., during news blackout windows, weekend market close) and clean shutdown with state persistence.

**Trade-offs:** More boilerplate than a simple async loop. Worth it: LLM agents fail non-deterministically and you need to handle `FAULTED` state cleanly without losing position data.

**Example:**
```python
from enum import Enum, auto

class AgentState(Enum):
    UNINITIALIZED = auto()
    READY = auto()
    RUNNING = auto()
    PAUSED = auto()
    STOPPED = auto()
    FAULTED = auto()

class BaseAgent:
    def __init__(self):
        self.state = AgentState.UNINITIALIZED

    def initialize(self): ...
    def start(self): ...
    def pause(self): ...
    def resume(self): ...
    def stop(self): ...   # graceful: flush state, cancel open orders
    def fault(self, reason: str): ...  # emergency: log, alert, do not place new orders
```

### Pattern 5: Unified Clock for Backtest/Live Parity

**What:** All time-dependent code queries a `Clock` abstraction rather than `datetime.now()`. In live mode, `LiveClock` returns wall-clock time. In backtest mode, `BacktestClock` advances on each event replay step. Every component — including agents, risk engine, and execution engine — references only the clock.

**When to use:** Any time you want backtesting to work with the same code as live trading. Without this, datetime.now() calls in agents produce wall-clock time during backtests, corrupting results.

**Trade-offs:** Requires enforcing that no component calls `datetime.now()` directly. Linting rule or code review enforcement needed.

---

## Data Flow

### Live Trading Flow

```
WebSocket tick (Binance/Alpaca)
    ↓
DataEngine.on_tick()
    → BarAggregator (accumulates ticks into OHLCV bar)
        → MessageBus.publish(MarketBar)
            ↓
ContextBuilder.on_bar()
    → TechIndicators.update(bar)
    → NewsBuffer.latest_entries()
    → Assemble PromptContext
        ↓
Orchestrator.on_context(ctx)
    → [async fan-out] FundamentalAgent, TechnicalAgent, SentimentAgent, MacroAgent
        → each returns AnalystReport (structured pydantic model)
    → TraderAgent(reports) → TradingDecision (action, symbol, quantity, reasoning)
        ↓
RiskEngine.validate(order)
    → APPROVED: MessageBus.publish(Order)
    → REJECTED: MessageBus.publish(RiskBreach) → log, alert
        ↓
ExecutionEngine.on_order(order)
    → BrokerAdapter.submit_order(order)
        → Exchange API → Fill
    → PortfolioTracker.on_fill(fill)
    → MessageBus.publish(Fill)
        ↓
AgentMemory.record(decision, fill)   # stores outcome for future context
```

### Backtest Flow

```
BacktestBroker loads OHLCV from parquet/SQLite
    ↓
BacktestClock.advance() → emit MarketBar events in chronological order
    ↓
[Same pipeline as live from ContextBuilder onward]
    ↓
BacktestBroker.simulate_fill(order, next_bar)
    → Apply slippage model, commission schedule
    → Return simulated Fill
        ↓
PortfolioTracker accumulates equity curve
    ↓
BacktestMetrics.compute() → Sharpe, max drawdown, CAGR, win rate
```

### Agent Communication (Multi-Agent Shared State)

```
Orchestrator maintains AgentState (LangGraph StateGraph or plain dict)
    ↓ (write)
Each Analyst writes AnalystReport to shared state
    ↓ (read)
TraderAgent reads all reports from shared state
    → Produces TradingDecision
        ↓ (write)
TradingDecision written to shared state
    ↓ (read)
RiskEngine reads TradingDecision + PortfolioState
    → Produces RiskAssessment
        ↓ (read)
ExecutionEngine reads approved order
```

Key insight from TradingAgents paper: agents should communicate via **structured documents** (pydantic models / typed dicts), not free-form natural language strings passed between calls. This prevents the "telephone effect" where context degrades as it passes through multiple LLM hops.

---

## Build Order (Component Dependencies)

This is the critical sequence — each phase can only work if what it depends on exists.

```
Phase 1: Core Infrastructure
├── events.py          (no deps)
├── message_bus.py     (depends on events)
├── clock.py           (no deps)
└── portfolio.py       (depends on events, clock)

Phase 2: Data Layer
├── broker/base.py     (depends on order.py)
├── order.py           (depends on events)
├── data/feeds/base.py (depends on events, clock)
├── data/aggregator.py (depends on feeds/base, events)
└── data/indicators.py (depends on aggregator output types)

Phase 3: Backtest Infrastructure
├── broker/backtest.py (depends on broker/base, clock)
├── backtest/engine.py (depends on clock, feeds, broker/backtest)
└── backtest/metrics.py(depends on portfolio)

Phase 4: Risk + Execution
├── risk/models.py     (no deps on agents)
├── risk/rules.py      (depends on models, portfolio)
├── risk/engine.py     (depends on rules, portfolio)
└── execution/engine.py(depends on risk/engine, broker/base, message_bus)

Phase 5: Agent Layer
├── agents/base.py     (depends on message_bus, events)
├── agents/context.py  (depends on data/indicators, data/aggregator)
├── agents/analysts/*  (depends on context, base)
├── agents/trader.py   (depends on analysts, context)
└── agents/orchestrator.py (depends on all agents, message_bus)

Phase 6: Live Broker Adapters
├── broker/paper.py    (depends on broker/base)
├── broker/alpaca.py   (depends on broker/base)
└── broker/binance.py  (depends on broker/base)

Phase 7: Multi-Agent + Memory
├── agents/memory.py   (depends on agents/base)
└── agents/debate.py   (optional: bull/bear researcher pattern)
```

**Rationale:** Build the event bus and broker interface first. You cannot test any other component without them. Backtest infrastructure comes before live adapters so you can validate the pipeline on historical data before risking real capital.

---

## Scaling Considerations

| Scale | Architecture Adjustments |
|-------|--------------------------|
| 1 market, 1 agent | Single process, synchronous event bus, SQLite for state. This is Phase 1 target. |
| 5-10 markets, 4-8 agents | asyncio concurrency for analyst fan-out, still single process. LLM calls are the bottleneck, not the bus. |
| 10+ markets, many agents | Consider multiple processes with Redis pub/sub as the message bus. LLM calls may need a queue with rate limiting. |
| Production (real money, many strategies) | NautilusTrader or similar production engine becomes worth adopting. The custom harness feeds research; production runs on battle-tested infrastructure. |

### Scaling Priorities

1. **First bottleneck:** LLM API latency. Analyst agents make multiple API calls per bar. Mitigation: async fan-out (parallel analyst calls), model selection (use fast models like gpt-4o-mini for data retrieval, reserve deep models for synthesis), prompt caching.
2. **Second bottleneck:** Historical data I/O during backtesting. Mitigation: Parquet columnar format, pre-computed indicators cached to disk, only load the window each agent needs.

---

## Anti-Patterns

### Anti-Pattern 1: LLM-Gated Risk Rules

**What people do:** Ask the LLM to enforce risk: "Don't trade if drawdown exceeds 5%." Put risk logic in system prompts or agent instructions.

**Why it's wrong:** LLMs hallucinate, misread state, and can be adversarially manipulated (via market data or news content). The TradeTrap paper (2024) demonstrated that state injection attacks can cause agents to continuously accumulate positions past intended limits. Prompt-based risk rules have no enforcement guarantee.

**Do this instead:** All risk rules are Python `if` statements in `RiskEngine`. They execute after the LLM decision, before any order reaches the broker. The LLM cannot override them.

### Anti-Pattern 2: Agents Calling Broker APIs Directly

**What people do:** Give agents a tool that calls the broker API directly (e.g., a LangChain tool wrapping `alpaca.submit_order()`).

**Why it's wrong:** Bypasses the risk layer entirely. If the agent has a hallucination episode it can submit unlimited orders. No audit trail through the execution engine. No position tracking.

**Do this instead:** Agents produce structured `TradingDecision` outputs. The orchestrator passes these to `RiskEngine.validate()`, then to `ExecutionEngine.on_order()`. The broker API is never reachable from agent code.

### Anti-Pattern 3: Different Code Paths for Backtest and Live

**What people do:** Write backtest logic separately from live logic. "I'll clean it up later."

**Why it's wrong:** You never actually clean it up. When the backtest shows a bug, you don't know if the live system has the same bug. Performance differences become impossible to diagnose.

**Do this instead:** The only difference between backtest and live is which `BrokerInterface` implementation is injected and whether the clock is a `LiveClock` or `BacktestClock`. All pipeline code is shared.

### Anti-Pattern 4: Free-Form String Passing Between Agents

**What people do:** Each analyst returns a long natural language summary string; the trader agent reads all summaries concatenated in a prompt.

**Why it's wrong:** Context degrades across hops ("telephone effect"). Structured data is lost. Hard to test. Hard to log and audit.

**Do this instead:** Analysts return typed pydantic models (`TechnicalAnalystReport(signal="BUY", confidence=0.72, indicators={...})`). The context builder serializes these into the trader prompt in a controlled, auditable format.

### Anti-Pattern 5: Shared Mutable State Without Ownership

**What people do:** Multiple agents read and write to a shared dict or database table concurrently without clear ownership.

**Why it's wrong:** Race conditions in async code. Agents overwrite each other's state. Portfolio state becomes inconsistent.

**Do this instead:** The message bus and a single `PortfolioTracker` own all mutable state. Agents are stateless per-invocation; they read from context passed to them and write structured outputs that the orchestrator handles.

---

## Integration Points

### External Services

| Service | Integration Pattern | Notes |
|---------|---------------------|-------|
| Binance WebSocket | asyncio WebSocket client, reconnect-on-drop logic | Rate limits on REST; WS for real-time ticks. Use ccxt for REST ops. |
| Alpaca WebSocket | alpaca-py SDK, streaming market data + trading | Separate paper/live endpoints; same SDK interface |
| LLM API (OpenAI/Anthropic) | Direct HTTP via SDK, async with semaphore for rate limiting | Analyst agents should share a rate limiter to avoid 429s during fan-out |
| News APIs (Alpha Vantage, NewsAPI) | Polling REST with cache-aside (SQLite or Redis) | Don't poll more than once per bar interval; cache aggressively |
| SQLite / Parquet | Direct file I/O for historical data, trade logs, portfolio state | Parquet for OHLCV (columnar, fast for time-range queries); SQLite for structured trade log |

### Internal Boundaries

| Boundary | Communication | Notes |
|----------|---------------|-------|
| DataEngine → Agents | MessageBus `MarketBar` events | Agents never pull from DataEngine directly |
| Agents → RiskEngine | Direct method call: `RiskEngine.validate(order)` | Not event-driven; synchronous gate before execution |
| RiskEngine → ExecutionEngine | Direct call: `ExecutionEngine.route(order)` after validation | RiskEngine and ExecutionEngine are tightly coupled by design |
| ExecutionEngine → Broker | BrokerInterface method call | The only place broker code is called |
| Any component → PortfolioTracker | MessageBus `Fill` event subscription | Portfolio never receives orders directly; only confirmed fills |
| Orchestrator → Analyst agents | Async fan-out, awaits all before proceeding | Use `asyncio.gather()` for parallel analyst invocations |

---

## Sources

- [NautilusTrader Architecture Docs](https://nautilustrader.io/docs/latest/concepts/architecture/) — ports and adapters pattern, component lifecycle FSM, message bus design, backtest/live parity via shared kernel (HIGH confidence)
- [TradingAgents paper (arXiv 2412.20138)](https://arxiv.org/abs/2412.20138) — multi-agent role structure, structured document communication, risk layer positioning (HIGH confidence)
- [TradingAgents GitHub](https://github.com/TauricResearch/TradingAgents) — LangGraph-based orchestration, analyst/trader/risk team separation (HIGH confidence)
- [QuantFlow event-driven framework](https://dev.to/iwtxokhtd83/building-quantflow-an-event-driven-quantitative-trading-framework-in-python-3cg7) — typed event enum, pub/sub bus, risk-before-strategy execution ordering (HIGH confidence)
- [Databento: Same code for backtest and live trading](https://databento.com/blog/backtesting-market-replay) — unified data format, market replay architecture (HIGH confidence)
- [Harness Engineering: Claude trading bot architecture](https://harnessengineering.academy/blog/deploying-your-own-ai-agent-trading-bot-with-claude-a-step-by-step-guide/) — harness validator layer, Python-not-prompts risk enforcement (MEDIUM confidence)
- [Multi-Agent AI Trading: Technical Deep Dive](https://medium.com/@ishveen/building-a-multi-agent-ai-trading-system-technical-deep-dive-into-architecture-b5ba216e70f3) — LangGraph state, tool wrapping, human-in-the-loop middleware (MEDIUM confidence)
- [TradeTrap paper (arXiv 2512.02261)](https://arxiv.org/html/2512.02261v1) — adversarial vulnerabilities of LLM trading agents, state injection attacks (HIGH confidence for anti-patterns)
- [PyQuant News: Event-driven architecture in Python for trading](https://www.pyquantnews.com/free-python-resources/event-driven-architecture-in-python-for-trading) — Kafka/async event bus patterns (MEDIUM confidence)

---
*Architecture research for: LLM multi-agent trading harness (Python, crypto + equities)*
*Researched: 2026-05-02*

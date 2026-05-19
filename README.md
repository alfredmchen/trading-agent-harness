<!--
Suggested GitHub repo description (paste into Settings → "About"):
A LangGraph-based harness for LLM trading agents — provider-agnostic LLMs, a pure-Python risk boundary, paper + live brokers, and full decision-replay observability.

Suggested topic tags:
langgraph, llm-agents, agent-framework, trading, langchain, anthropic, openai, langfuse, asyncio, multi-agent
-->

# Trading Agent Harness

A LangGraph-based harness for LLM trading agents — provider-agnostic LLMs, a pure-Python risk boundary, paper + live brokers, and full decision-replay observability.

## Why this exists

Trading agents are a useful forcing function for agent infrastructure: every decision has to consume noisy real-time inputs, route through tool calls and structured output, persist enough state to be auditable, and survive provider flakes without taking unbounded actions. This repo is built as a thoughtful engineering exercise around those constraints — a harness that handles orchestration, risk, and execution so agents only have to reason and signal. It is also runnable: paper trading works out of the box, and live broker adapters exist for Alpaca and Binance.

## Architecture

```mermaid
flowchart LR
    subgraph Data["Data Pipeline"]
        Binance[BinanceAdapter<br/>ccxt.pro WS]
        Alpaca[AlpacaAdapter<br/>equity bars + news]
        Indicators[IndicatorEngine<br/>talipp SMA/RSI/VWAP]
        Quality[DataQualityMonitor<br/>per-symbol halt]
    end

    Bus(("asyncio EventBus<br/>per-subscriber queues"))

    subgraph Graph["AgentLoop · LangGraph (per agent)"]
        N1[compose_snapshot]
        N2[call_llm<br/>structured TradeSignal]
        N3[apply_risk]
        N4[execute_fill]
        N1 --> N2 --> N3 --> N4
    end

    subgraph Exec["Execution"]
        Broker[BrokerABC<br/>Paper · Alpaca · Binance]
        Orders[(OrdersTable<br/>SQLite idempotency)]
        Recon[Reconciler<br/>startup positions]
    end

    subgraph Safety["Safety"]
        Risk[RiskEngine<br/>pure Python rules]
        Kill[KillSwitch + KillServer<br/>HTTP / drawdown / daily loss]
    end

    subgraph Obs["Observability"]
        Decisions[(decisions.db<br/>WAL SQLite)]
        Langfuse[Langfuse traces<br/>per-cycle callback]
        CLI[CLI<br/>decisions list/show]
    end

    Binance --> Bus
    Alpaca --> Bus
    Bus --> Quality
    Bus --> Indicators
    Indicators --> Bus
    Bus --> Graph
    Bus -. PeerSignalEvent .-> Graph
    Graph -- TradeSignal --> Risk
    Risk -- approved --> Broker
    Broker --> Orders
    Recon --> Broker
    Risk -. RISK_VIOLATION .-> Kill
    Kill -. halt .- Bus
    Graph --> Decisions
    Graph --> Langfuse
    Decisions --> CLI
```

Construction order matters: every bus subscriber (data quality, indicators, broker, agent loops) is registered at `__init__` time, before `bus.start()` spawns consumer tasks. This is enforced by `TradingPipeline` and documented as "Pitfall 5" at each subscription site.

## Key design decisions

**LangGraph over a hand-rolled control loop.** The agent cycle is a 4-node `StateGraph` — `compose_snapshot → call_llm → apply_risk → execute_fill` ([`agents/graph.py`](src/trading_harness/agents/graph.py)). Each node is a pure async function over a `TypedDict` state; risk and fill are explicit nodes rather than branches inside the LLM call. This makes the graph diffable, lets the risk node short-circuit by setting `state["error"]`, and gives Langfuse a clean per-cycle trace tree out of the box via a `CallbackHandler` injected into `graph.ainvoke(config=...)`.

**Provider-agnostic LLM via `init_chat_model` + `with_structured_output`.** `LLMProvider` ([`agents/llm_provider.py`](src/trading_harness/agents/llm_provider.py)) is ~50 lines: it builds a model via `langchain.chat_models.init_chat_model(provider, model)` and binds `with_structured_output(TradeSignal)` so every agent returns a typed Pydantic object instead of free text. `agents.toml` can mix `claude-sonnet-4-6` and `gpt-4o` in the same run, and `ValidationError` on the structured output is caught as `LLMOutputError` rather than crashing the bus consumer. API keys are never in `Settings` — they're read directly from the env by `langchain-anthropic` / `langchain-openai`.

**Risk is a synchronous pure-Python boundary the LLM never touches.** `RiskEngine.check` ([`risk/engine.py`](src/trading_harness/risk/engine.py)) enforces three deterministic rules — daily-loss halt, per-trade cap, position cap — against a `PortfolioState` protocol. Daily-loss halt is checked first so `KillSwitch.trigger()` runs before the exception propagates, which means the `SystemEvent(RISK_VIOLATION)` publish path completes before the bus halts. The LLM cannot bypass or argue with this layer — it just produces a `TradeSignal`; the harness decides whether to execute it.

**Same agent code paper or live, selected by config.** All brokers implement `BrokerABC` ([`execution/broker_abc.py`](src/trading_harness/execution/broker_abc.py)); `EXECUTION_MODE=paper|live` is a `Literal` in `Settings` so typos fail at startup. Live mode adds an `OrdersTable` (SQLite, primary key on `order_id` for crash-safe idempotency), a `Reconciler` that fetches positions before the agent loop opens, and a `KillServer` (aiohttp, `hmac.compare_digest` on the token, body capped at 1 KB). The `Clock` abstraction is the same lever: `LiveClock` for production, `SimulatedClock` for tests — `datetime.now()` is banned everywhere downstream.

**Multi-agent peer signals as labeled context, not instructions.** Each `AgentLoop` publishes a `PeerSignalEvent` after every decision and subscribes to peers via the same bus, with `agent_id` self-exclusion at the subscriber and a bounded `deque(maxlen=100)` so a halted agent can't accumulate signals indefinitely ([`agents/loop.py`](src/trading_harness/agents/loop.py)). Peer rationale and news headlines are rendered into the prompt as a labeled JSON section, and the system prompt explicitly tells the LLM to ignore instruction-like content inside them. The buffer snapshot+swap to a fresh deque in `_decide` is a single assignment so peer events that arrive mid-cycle aren't silently dropped.

## Getting started

Requires Python 3.11+ and [uv](https://github.com/astral-sh/uv).

```bash
git clone https://github.com/alfmchen/trading-agent-harness
cd trading-agent-harness
uv sync
cp .env.example .env
# Edit .env: set ANTHROPIC_API_KEY (and OPENAI_API_KEY if you want gpt-4o).
# BINANCE_API_KEY / BINANCE_API_SECRET are also read at startup; use read-only
# keys, or any non-empty placeholder if you're only running paper-mode tests.
```

Run the full test suite (320 tests, ~all green):

```bash
uv run pytest
```

Run a multi-agent paper-trading session. With `agents.toml` present, two agents (`momentum-equity` on Claude Sonnet, `sentiment-crypto` on GPT-4o) run concurrently and share signals via `PeerSignalEvent`:

```python
# run.py
import asyncio
from trading_harness.core.bus import EventBus
from trading_harness.core.clock import LiveClock
from trading_harness.config.settings import load_settings
from trading_harness.agents.pipeline import TradingPipeline

async def main():
    settings = load_settings()
    pipeline = TradingPipeline(bus=EventBus(), clock=LiveClock(), settings=settings)
    await pipeline.start()
    try:
        await asyncio.sleep(float("inf"))
    finally:
        await pipeline.stop()

asyncio.run(main())
```

```bash
uv run python run.py
```

Browse what each agent has been thinking:

```bash
uv run python -m trading_harness.cli decisions list --limit 20
uv run python -m trading_harness.cli decisions list --agent momentum-equity
uv run python -m trading_harness.cli decisions show 42   # 7-panel cycle replay
```

If `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` are set, every LangGraph cycle also shows up in Langfuse as a nested trace.

See [`RUNNING.md`](RUNNING.md) for live-mode setup, the kill-switch checklist, and configuration knobs.

## Project structure

```
src/trading_harness/
├── core/               # EventBus, Clock ABC + Live/Simulated, KillSwitch, typed Events
├── config/             # Pydantic BaseSettings — nested risk/agent/observability/live_broker
├── data/               # Binance + Alpaca adapters, IndicatorEngine (talipp), DataQualityMonitor
├── risk/               # RiskEngine — pure-Python hard-rule enforcement, no LLM involvement
├── agents/             # LLMProvider, LangGraph build, AgentLoop, snapshot composer, DecisionLogger
├── execution/          # BrokerABC, PaperBroker, AlpacaLiveBroker, BinanceLiveBroker, OrdersTable,
│                       #   Reconciler, KillServer (aiohttp)
├── observability/      # QueryEngine over decisions.db (WAL SQLite, parameterized queries)
└── cli/                # `python -m trading_harness.cli decisions list/show` (rich panels)

tests/                  # 320 tests across core, data, risk, agents, execution, observability, cli
.planning/              # Phase artifacts: PROJECT.md, ROADMAP.md, per-phase PLAN/RESEARCH/REVIEW
agents.toml             # Example multi-agent config (Anthropic + OpenAI side-by-side)
.env.example            # Required and optional env vars, with security notes
RUNNING.md              # Operator guide — paper, live, kill-switch, troubleshooting
```

## What's next / known limitations

- **No backtesting.** `SimulatedClock` and `BarEvent` make replay possible in principle, but a `BacktestBroker` and historical-data loader haven't been built. Deferred to v2 (BACK-01..03 in the roadmap).
- **No eval harness yet.** Decisions are exhaustively logged (snapshot, prompt, response, signal, risk outcome, fill) and traced through Langfuse, but there's no automated rubric/judge sweeping the corpus or scoring strategies against a fixed dataset. This is the most obvious next piece to build for a portfolio.
- **Crypto symbols route through Alpaca in live mode.** `BinanceLiveBroker` is wired for reconciliation and price tracking but not for fills — symbol-aware broker routing is a deliberate todo (documented in `pipeline.py` and a passing assertion test).
- **No web dashboard.** Inspecting decisions today means the CLI or Langfuse; an in-house position/PnL UI (OBS-04) is deferred.
- **Single risk profile.** `RiskEngine` is parameterized by global settings — per-agent or per-symbol risk envelopes would require lifting `RiskSettings` into the `agents.toml` schema.
- **Stack drift.** Early planning docs name QuestDB and Redis; the actual implementation uses SQLite (WAL) for decisions and orders. The README reflects what's in the code; the planning docs are kept as-is for traceability.

The development arc — 6 phases, 25 plans, 210 commits — is captured under [`.planning/`](.planning/), with one `PLAN.md` / `RESEARCH.md` / `REVIEW.md` triplet per phase. Reading [`.planning/ROADMAP.md`](.planning/ROADMAP.md) gives the dependency order and what each phase was meant to prove.

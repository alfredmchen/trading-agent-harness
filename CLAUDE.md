# Trading Agent Harness — Claude Instructions

<!-- GSD:project-start source:PROJECT.md -->
## Project

**Trading Agent Harness** — A Python-based harness for running LLM-powered trading agents across crypto and equities markets. Orchestrates multiple AI agents that reason over price/OHLCV data and news/sentiment signals, share reasoning with each other, and execute trades within a risk-controlled envelope.

**Core Value:** A flexible agent framework where LLM agents can be composed, evaluated, and deployed — with the harness handling all orchestration, risk, and execution concerns so agents only need to reason and signal.

**Key constraints:**
- Python only
- Risk engine must be pure Python — never LLM-gated
- LLM provider abstraction required — no vendor lock-in (Claude, GPT-4o, Gemini, OpenAI-compatible)
- Kill switch and circuit breakers are prerequisites for any live trading
- API keys never in source code or plain env vars

See `.planning/PROJECT.md` for full context, requirements, and key decisions.
<!-- GSD:project-end -->

<!-- GSD:stack-start source:STACK.md -->
## Technology Stack

See `.planning/research/STACK.md` for full details. Key choices:

| Layer | Technology |
|-------|-----------|
| Agent orchestration | LangGraph 1.1.10 |
| LLM providers | anthropic 0.97.0, openai 2.33.0 (provider-agnostic interface) |
| Crypto exchange | ccxt 4.5.51 |
| Equities broker | alpaca-py 0.43.4 (not alpaca-trade-api — deprecated) |
| Timeseries storage | QuestDB |
| Agent state / pub-sub | Redis |
| Observability / tracing | Langfuse 4.5.1 (self-hosted) |
| Data validation | Pydantic v2 |
| Package manager | uv |

**Do not use:** backtrader (unmaintained), alpaca-trade-api (deprecated), LangChain agents without LangGraph for orchestration.
<!-- GSD:stack-end -->

<!-- GSD:conventions-start source:CONVENTIONS.md -->
## Conventions

Conventions not yet established. Will populate as patterns emerge during development.
<!-- GSD:conventions-end -->

<!-- GSD:architecture-start source:ARCHITECTURE.md -->
## Architecture

See `.planning/research/ARCHITECTURE.md` for full details.

**Core layers (build in this order):**
1. Event bus + typed events (all components communicate here)
2. Clock abstraction (real vs. simulated — same agent code for both)
3. Risk engine (pure Python hard limits — sits between agents and execution)
4. Broker interface ABC → PaperBroker / LiveBroker / BacktestBroker
5. Data engine → market adapters → bar aggregator → agent inputs
6. Agent layer → LLM provider abstraction → decision loop → signal events
7. Execution engine → order router → broker adapter

**Critical rule:** The risk engine is an uncrossable boundary. Agents produce signals. The risk engine approves or blocks them. The execution engine sends approved orders. These layers never bypass each other.
<!-- GSD:architecture-end -->

<!-- GSD:skills-start source:skills/ -->
## Project Skills

No project skills found yet.
<!-- GSD:skills-end -->

<!-- GSD:workflow-start source:GSD defaults -->
## GSD Workflow Enforcement

Before using Edit, Write, or other file-changing tools, start work through a GSD command so planning artifacts and execution context stay in sync.

Use these entry points:
- `/gsd-quick` for small fixes, doc updates, and ad-hoc tasks
- `/gsd-debug` for investigation and bug fixing
- `/gsd-discuss-phase N` → `/gsd-plan-phase N` → `/gsd-execute-phase N` for planned phase work

Current state: `.planning/STATE.md`
Roadmap: `.planning/ROADMAP.md`

Do not make direct repo edits outside a GSD workflow unless the user explicitly asks to bypass it.
<!-- GSD:workflow-end -->

<!-- GSD:profile-start -->
## Developer Profile

> Profile not yet configured. Run `/gsd-profile-user` to generate your developer profile.
> This section is managed by `generate-claude-profile` — do not edit manually.
<!-- GSD:profile-end -->

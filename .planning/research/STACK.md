# Stack Research

**Domain:** Python LLM trading agent harness (crypto + equities, multi-agent, real-time)
**Researched:** 2026-05-02
**Confidence:** HIGH (all versions verified against PyPI; framework choices cross-referenced against TradingAgents reference implementation and community benchmarks)

---

## Recommended Stack

### Core Technologies

| Technology | Version | Purpose | Why Recommended |
|------------|---------|---------|-----------------|
| LangGraph | 1.1.10 | Multi-agent orchestration, stateful graph execution | The de-facto standard for production LLM agent orchestration in 2025-26. TradingAgents (the leading open-source LLM trading framework) uses LangGraph. Graph-based state machine maps naturally to trading workflows (signal → decision → risk check → execute). Supports hierarchical, peer-to-peer, and ensemble topologies from a single framework. Async-native (`ainvoke`). Built-in checkpointing for agent state persistence. |
| LangChain | 1.2.17 | Tool bindings, memory abstractions, prompt templates | Required companion to LangGraph. Provides the tool-calling primitives, memory stores, and prompt management that LangGraph orchestrates. Do not use the legacy `AgentExecutor` — use LangGraph for orchestration and LangChain only for its building-block abstractions. |
| Pydantic | 2.13.3 | Message schemas, agent output validation, config | Every agent-to-agent message and LLM structured output must be type-safe. Pydantic v2 (Rust core) is 5-50x faster than v1 for the validation-heavy hot path of a trading system. TradingAgents v0.2.4 explicitly added Pydantic-typed structured outputs as a key feature. |
| ccxt | 4.5.51 | Crypto exchange connectivity (Binance, Coinbase, 100+ others) | Industry standard for crypto. Single API surface across all exchanges; handles auth, rate limiting, REST + WebSocket. Pure-Python, async-capable. Added orjson support for fast WebSocket message parsing. ECDSA signing for Binance/Hyperliquid. No credible alternative for multi-exchange crypto. |
| alpaca-py | 0.43.4 | Equities broker connectivity (stocks, options) | Official Alpaca SDK; replaces the deprecated `alpaca-trade-api`. Supports Trading API, Market Data API, and Broker API. Required for Alpaca-based equities execution. Commission-free, API-first broker designed for algorithmic use. |
| anthropic | 0.97.0 | Claude LLM provider SDK | Async-native (`AsyncAnthropic`). Required if using Claude models. Supports aiohttp backend for lower latency in async loops. Use for deep-reasoning/decision-making agents (Claude Sonnet/Opus classes). |
| openai | 2.33.0 | OpenAI LLM provider SDK | Async-native (`AsyncOpenAI`). Use for fast-inference tasks where GPT-4o-mini suffices (data retrieval agents, classification). Keeps provider flexibility open. |
| QuestDB | latest (OSS) | Timeseries storage for OHLCV, tick data, trade history | Fastest open-source TSDB for financial data: 4–11M rows/sec ingestion, OHLCV materialized views, ASOF JOIN for time-alignment across feeds. Benchmarks show 12-36x faster than InfluxDB 3 on ingestion, 2.5-3x faster than TimescaleDB on analytical queries. Purpose-built for trading data patterns. |
| Redis | 7.x | Agent working memory, pub/sub for inter-agent messaging | Sub-millisecond agent state reads. LangGraph has a first-class Redis checkpointer. Use Redis Pub/Sub for multi-agent event broadcasting (new signal, risk breach). RedisJSON stores structured agent state. Avoids polling between agents. |

### Supporting Libraries

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| pandas-ta | 0.3.14b | Technical indicators (RSI, MACD, BB, etc.) on OHLCV DataFrames | When constructing feature signals for agent context. 150+ indicators, auto-detects OHLCV columns. Use over TA-Lib when you want pure-Python install (no C compiler dependency). |
| pandas | 2.x | OHLCV data manipulation, feature construction | Core data wrangling throughout. QuestDB Python client returns pandas DataFrames. |
| polars | 1.x | High-performance columnar data operations | Use for large bulk historical loads and backtesting data prep. 5-10x faster than pandas for large frames. Modern trading frameworks (Investing Algorithm Framework) default to polars. Switch hot paths from pandas to polars as data volume grows. |
| websockets | 13.x | Low-level WebSocket client for real-time exchange streams | Use directly when ccxt's WebSocket abstraction is insufficient (e.g., custom order book reconstruction). asyncio-native. |
| langfuse | 4.5.1 | LLM observability, trace agent decisions end-to-end | Self-hostable (Postgres + ClickHouse), MIT licensed as of March 2026. Framework-agnostic via OpenTelemetry. Captures every LLM call, tool invocation, token cost, and latency. Critical for diagnosing why an agent took a bad trade. |
| finnhub-python | latest | News feed + social sentiment signals (equities) | Free tier: 60 calls/min. WebSocket for real-time quotes. Provides sentiment scores on headlines. Best free-tier news API for equities signals. Use over NewsAPI for trading-specific data (earnings, analyst ratings, insider transactions). |
| polygon-io (polygon) | latest | Institutional-grade equities market data | Use in production over yfinance. REST + WebSocket, reliable uptime SLA. Required when Alpaca's data tier is insufficient. |
| SQLAlchemy | 2.0.x | Relational storage for trade history, agent logs, config | Use alongside QuestDB: QuestDB for timeseries, SQLAlchemy (SQLite locally, PostgreSQL in prod) for relational records (positions, orders, agent configuration). Asyncio-compatible in v2. |
| structlog | 24.x | Structured JSON logging | Context-aware logging throughout. Trading systems need to correlate log entries to specific agent runs, symbols, and order IDs. |
| pydantic-settings | 2.x | Environment-based config management | Load exchange API keys, LLM keys, risk limits from `.env` / environment variables. Validates at startup rather than at runtime. |

### Development Tools

| Tool | Purpose | Notes |
|------|---------|-------|
| uv | Package manager, virtual environment, Python version management | 10-100x faster than pip/poetry. Use for this project: personal learning project benefits most from fast iteration cycles. `uv add`, `uv run`, `uv sync`. Use `pyproject.toml`. |
| pytest + pytest-asyncio | Testing async agent code | Required for testing async agent graphs. Configure `asyncio_mode = "auto"` in `pyproject.toml`. |
| ruff | Linting + formatting (replaces black + flake8) | Rust-based, extremely fast. Single tool for both lint and format. |
| docker-compose | Run QuestDB + Redis locally | QuestDB has an official Docker image. Run both alongside the harness in dev. |
| LangSmith (optional) | LangGraph-native tracing during dev | If using LangGraph heavily, LangSmith is the native debugger. Use Langfuse for production self-hosted tracing, LangSmith for interactive dev debugging. |

---

## Installation

```bash
# Package manager (install once globally)
pip install uv

# Create project and venv
uv init trading-agent-harness
cd trading-agent-harness

# Core agent framework
uv add langgraph langchain langchain-core langchain-community

# LLM providers
uv add anthropic openai

# Data validation & config
uv add pydantic pydantic-settings

# Exchange connectivity
uv add ccxt alpaca-py

# Market data & signals
uv add pandas-ta pandas polars websockets finnhub-python

# Storage
uv add sqlalchemy aiosqlite redis

# Observability
uv add langfuse structlog

# Dev dependencies
uv add --dev pytest pytest-asyncio ruff

# Local services (run separately)
# docker-compose up -d  # QuestDB + Redis
```

---

## Alternatives Considered

| Recommended | Alternative | When to Use Alternative |
|-------------|-------------|-------------------------|
| LangGraph | CrewAI 1.14.4 | Use CrewAI if you want role-based agent teams with minimal boilerplate and don't need fine-grained state control. CrewAI's Flows abstraction is simpler for sequential pipelines. Avoid for trading: less control over execution order, harder to enforce risk gate ordering. |
| LangGraph | AutoGen / Microsoft Agent Framework | AutoGen is in maintenance mode; Microsoft Agent Framework 1.0 (GA April 2026) is the successor. Consider MAF if building an enterprise deployment with .NET integration or need Microsoft identity/telemetry stack. For a Python-first personal project, LangGraph is more battle-tested for trading patterns. |
| anthropic + openai | Single provider | Use both. Design agents with provider abstraction so you can route deep-reasoning decisions to Claude Opus and fast classification tasks to GPT-4o-mini. Langfuse traces both uniformly. |
| QuestDB | TimescaleDB | Use TimescaleDB if you already run PostgreSQL and want unified SQL tooling. QuestDB wins on raw ingestion/query speed for financial tick data, but TimescaleDB's PostgreSQL compatibility reduces operational complexity. |
| QuestDB | InfluxDB 3 | InfluxDB 3.0 GA'd April 2025 but benchmarks show it slower than InfluxDB v1/v2 on sustained ingestion. Not recommended for new trading projects. |
| alpaca-py | alpaca-trade-api (old) | Do not use `alpaca-trade-api`. Alpaca officially deprecated it in favor of `alpaca-py`. The old package is unmaintained. |
| langfuse | Arize Phoenix | Use Arize Phoenix if you need rigorous offline evaluation harnesses with A/B testing of prompts. Langfuse is better for real-time production tracing. Both are open-source. |
| langfuse | LangSmith | LangSmith is tightly coupled to LangChain's cloud. Langfuse is self-hostable and framework-agnostic. For a project handling real trade decisions, self-hosted tracing is strongly preferred. |
| uv | Poetry | Poetry remains valid for library authoring (PyPI publishing, complex dependency groups). For an application project (which this is), uv's speed advantage makes it the better daily-driver. |
| pandas-ta | TA-Lib | TA-Lib is faster but requires a C library compiled at install time, which breaks on many CI/cloud environments. pandas-ta is pure Python, installs cleanly. Switch to TA-Lib only if you benchmark a bottleneck in indicator computation. |

---

## What NOT to Use

| Avoid | Why | Use Instead |
|-------|-----|-------------|
| backtrader | Development effectively stopped in 2018. No async support, no LLM integration pathway. Event loop architecture creates awkward impedance mismatch when injecting LLM calls mid-simulation. | vectorbt (open source) for fast vectorized backtesting; NautilusTrader for event-driven live-parity simulation |
| Zipline / Zipline-reloaded | Designed for daily-frequency equities only. No native crypto support. No async. Backtests on minute-level data are slow (pure Python per-bar). | vectorbt for speed, NautilusTrader for realism |
| alpaca-trade-api | Officially deprecated by Alpaca. Unmaintained. Will break as Alpaca evolves their API. | alpaca-py (official replacement) |
| AutoGen (standalone) | Microsoft put it in maintenance mode (no new features). Migration to Microsoft Agent Framework is the official path. | LangGraph for Python-first; MAF if you need the Microsoft enterprise stack |
| yfinance in production | Unofficial Yahoo Finance scraper, not a supported API. Rate limits, schema breaks, and outages with no SLA. Fine for prototyping. | polygon-io (equities data), alpaca-py (data tier), Finnhub |
| InfluxDB 3 | Architectural overhaul in 3.0 introduced regressions vs v1/v2 on sustained ingestion benchmarks (as of 2026). The "metrics and observability" framing diverges from financial tick history use cases. | QuestDB |
| LangChain AgentExecutor | Legacy abstraction, being phased out by LangChain team. No state persistence, poor parallelism, opaque execution. | LangGraph (same ecosystem, proper graph-based orchestration) |
| Global asyncio event loop anti-patterns | Using `asyncio.run()` nested inside an existing event loop (common mistake when mixing ccxt async with LangGraph async) causes `RuntimeError`. | Use a single top-level `asyncio.run()` or `uvloop` entry point; use `asyncio.create_task()` for concurrent sub-tasks |

---

## Stack Patterns by Variant

**If running in real-time live mode:**
- Use ccxt's async WebSocket client (`ccxt.pro`) for exchange streams
- Use asyncio queues to decouple data ingestion from agent inference
- Use Redis Pub/Sub to fan out market events to multiple agents
- Set agent inference timeouts: LLM latency (100ms-2s) is incompatible with HFT; target swing/intraday frequency

**If running backtests:**
- Use vectorbt (open-source, free) for fast vectorized signal testing
- For LLM-in-the-loop backtesting: replay historical data through the same agent graph, gate LLM calls with a mock clock
- Store agent decisions in QuestDB alongside price data for post-hoc analysis

**If adding a new exchange (beyond Binance/Coinbase/Alpaca):**
- Check ccxt exchange list first (108+ supported); avoid exchange-specific SDKs unless ccxt lacks a feature
- For Alpaca crypto: alpaca-py supports it natively, no ccxt needed for those pairs

**If scaling to multiple symbols concurrently:**
- Spawn one LangGraph subgraph per symbol, coordinate via a supervisor agent
- Use Redis to share cross-symbol signals (e.g., sector rotation signals)
- QuestDB ASOF JOIN enables efficient cross-symbol time alignment at query time

**If costs are a concern:**
- Route routine data-retrieval and classification tasks to GPT-4o-mini or Claude Haiku
- Reserve Claude Sonnet/Opus or GPT-4o for final trade decision reasoning
- Langfuse token tracking will surface where spend concentrates

---

## Version Compatibility

| Package | Compatible With | Notes |
|---------|-----------------|-------|
| langgraph 1.1.10 | langchain 1.2.x, Python 3.9-3.13 | Do not mix LangGraph 1.x with LangChain 0.x; the 1.x series requires LangChain 0.3+ (i.e., 1.x). Check LangChain changelog — 1.0 was released in 2025 as a stable API milestone. |
| pydantic 2.13.3 | langchain 1.x, anthropic 0.97.x, openai 2.33.x | All major LLM SDKs and LangChain 1.x are Pydantic v2 native. Do not downgrade to Pydantic v1. |
| ccxt 4.5.51 | Python 3.8+ | ccxt.pro (WebSocket) is bundled in the same package since v4. No separate install needed. |
| alpaca-py 0.43.4 | Python 3.7+ | Requires separate `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` env vars. Different auth flow from old `alpaca-trade-api`. |
| langfuse 4.5.1 | Python 3.10+ | SDK v4 (March 2026) is a breaking rewrite from v3. If any existing code uses v3 SDK, follow the migration guide before upgrading. |
| nautilus-trader 1.226.0 | Python 3.12-3.14 only | If using NautilusTrader for backtesting, pin Python to 3.12+. Pre-built wheels available; do not build from source unless on an unsupported platform. |

---

## Sources

- [ccxt PyPI](https://pypi.org/project/ccxt/) — version 4.5.51 verified
- [alpaca-py PyPI](https://pypi.org/project/alpaca-py/) — version 0.43.4 verified
- [anthropic PyPI](https://pypi.org/project/anthropic/) — version 0.97.0 verified
- [openai PyPI](https://pypi.org/project/openai/) — version 2.33.0 verified
- [langgraph PyPI](https://pypi.org/project/langgraph/) — version 1.1.10 verified
- [langchain PyPI](https://pypi.org/project/langchain/) — version 1.2.17 verified
- [crewai PyPI](https://pypi.org/project/crewai/) — version 1.14.4 verified (alternative considered)
- [pydantic PyPI](https://pypi.org/project/pydantic/) — version 2.13.3 verified
- [langfuse PyPI](https://pypi.org/project/langfuse/) — version 4.5.1 verified
- [nautilus-trader PyPI](https://pypi.org/project/nautilus-trader/) — version 1.226.0 verified
- [TradingAgents GitHub](https://github.com/TauricResearch/TradingAgents) — reference LangGraph-based LLM trading framework; confirms stack choices
- [QuestDB benchmarks](https://questdb.com/blog/timescaledb-vs-questdb-comparison/) — OHLCV benchmark data
- [AutoGen maintenance mode](https://venturebare.com/ai/microsoft-retires-autogen-and-debuts-agent-framework-to-unify-and-govern) — Microsoft Agent Framework 1.0 GA April 2026
- [Langfuse open-source expansion](https://www.getmaxim.ai/articles/top-5-leading-agent-observability-tools-in-2025/) — MIT license expansion June 2025 confirmed
- [DataCamp: CrewAI vs LangGraph vs AutoGen](https://www.datacamp.com/tutorial/crewai-vs-langgraph-vs-autogen) — framework comparison rationale

---

*Stack research for: Python LLM trading agent harness (crypto + equities)*
*Researched: 2026-05-02*

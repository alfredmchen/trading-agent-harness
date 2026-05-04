# Phase 3: Single-Agent Loop & Paper Trading - Context

**Gathered:** 2026-05-03
**Status:** Ready for planning

<domain>
## Phase Boundary

Wire a single LLM agent into the Phase 2 data pipeline. The agent receives a composed market snapshot (recent indicator history + news headlines), calls an LLM provider, produces a structured trade signal, passes it through a hard-rule risk engine, and executes against a paper broker with simulated fills. Every decision cycle is logged to SQLite. Phase 3 ends at the paper broker boundary — no live exchange connections. This phase delivers the complete v1 loop running end-to-end on paper.

</domain>

<decisions>
## Implementation Decisions

### Agent Context Window
- **D-01:** The LLM receives a **medium context snapshot**: the last N bars of indicator values (SMA, RSI, VWAP) plus the most recent news headlines for the symbol. N defaults to 3 and is configurable via `AGENT__CONTEXT_BARS` in Settings.
- **D-02:** No raw OHLCV history in the prompt — only computed indicator values. Keeps token cost predictable.
- **D-03:** News headlines are included as a list of strings (headline + published_at). No pre-computed sentiment — the LLM reads the raw headline text.

### Trade Signal Schema
- **D-04:** `TradeSignal` is a frozen Pydantic model with these fields:
  - `symbol: str` — e.g. `"BTC/USDT"`, `"AAPL"`
  - `direction: Literal["BUY", "SELL", "HOLD"]`
  - `size: float` — fraction of available capital, range 0.0–1.0 (e.g. `0.1` = 10%)
  - `rationale: str` — free-text LLM reasoning
  - `confidence: float` — 0.0–1.0, optional signal weight for downstream use
  - `timestamp: datetime` — UTC-aware, set by harness (not agent)
- **D-05:** `HOLD` signals are valid and pass through the risk engine unchanged (no fill, no position change).

### LLM Provider Abstraction
- **D-06:** Provider is selected by `AGENT__LLM_PROVIDER` env var (`"anthropic"` or `"openai"`). Swapping providers requires only a config change — no code changes.
- **D-07:** Model is set by `AGENT__LLM_MODEL` env var (e.g. `"claude-sonnet-4-6"`, `"gpt-4o"`). Defaults to a sensible Claude model.
- **D-08:** LLM output is parsed into `TradeSignal` via structured output / function calling where supported. Falls back to JSON parsing of LLM text response.

### Risk Engine Rules
- **D-09:** Three hard limits enforced in deterministic Python before any fill reaches the paper broker:
  - **Position cap**: no single symbol position > 20% of portfolio value (`RISK__MAX_POSITION_PCT`, default 0.20)
  - **Per-trade cap**: signal `size` capped at 0.25 (25%) per trade (`RISK__MAX_TRADE_SIZE`, default 0.25)
  - **Daily loss halt**: if paper P&L drops ≥ 10% in a calendar day, kill switch triggers (`RISK__DAILY_LOSS_PCT`, default 0.10 — user-specified)
- **D-10:** Rejection means: `RiskEngine.check(signal)` raises `RiskViolationError` with a descriptive message. The harness catches this, logs it as a `SystemEvent(kind=RISK_VIOLATION)`, and does not forward the signal to the broker. The kill switch (Phase 1) is only triggered by the daily loss halt — not by individual rejections.
- **D-11:** Risk engine is pure Python — no LLM involvement in any risk decision. Hard rule from PROJECT.md.

### Paper Broker
- **D-12:** Fill model: **fixed 5 bps slippage** — fill price = mid-price × (1 + 0.0005) for BUY, mid-price × (1 - 0.0005) for SELL. Simple and predictable for paper trading.
- **D-13:** Position tracking: paper broker maintains `_positions: dict[str, Position]` where `Position` holds quantity, average entry price, and unrealized P&L marked to latest bar close.
- **D-14:** Paper broker publishes a `FillEvent` to the bus after each simulated fill (symbol, direction, quantity, fill_price, timestamp).

### Decision Logging (AGENT-04)
- **D-15:** Agent decisions are persisted to **SQLite** (`data/reasoning.db`, path configurable via `AGENT__REASONING_DB`). One row per decision cycle: inputs snapshot, LLM prompt, LLM response, parsed signal, risk outcome, fill outcome, timestamp.
- **D-16:** SQLite is Phase 3's persistence layer only. Phase 4 (Observability) builds the query interface on top of this store — Phase 3 just writes rows.

### Claude's Discretion
- LangGraph node/graph structure (single linear graph: receive → reason → signal → risk → broker is sufficient)
- How the market snapshot is serialized into the LLM prompt (JSON block vs natural language description)
- SQLite schema details (column names, indexes)
- How partial warmup is handled (agent receives fewer than N bars on startup)

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Phase 1 Foundations (required)
- `src/trading_harness/core/events.py` — existing event types; Phase 3 adds `TradeSignal`, `FillEvent`, `SystemEventKind.RISK_VIOLATION`
- `src/trading_harness/core/bus.py` — EventBus publish/subscribe API; agent subscribes to `IndicatorEvent` and `NewsEvent`
- `src/trading_harness/core/clock.py` — Clock ABC; inject into agent and paper broker for UTC timestamps
- `src/trading_harness/core/kill_switch.py` — KillSwitch; daily loss halt triggers this
- `src/trading_harness/config/settings.py` — Settings/BaseSettings pattern; new `AgentSettings` and updated `RiskSettings` env vars go here

### Phase 2 Foundations (required)
- `.planning/phases/02-data-pipeline/02-06-SUMMARY.md` — DataPipeline API: how to wire components, subscribe-before-start rule
- `.planning/phases/02-data-pipeline/02-04-SUMMARY.md` — IndicatorEngine: what IndicatorEvent carries (symbol, interval, values dict)
- `.planning/phases/02-data-pipeline/02-03-SUMMARY.md` — AlpacaAdapter/StubNewsAdapter: what NewsEvent carries

### Project Context
- `.planning/PROJECT.md` — core value, risk guardrails are non-negotiable, Python constraint
- `.planning/REQUIREMENTS.md` — AGENT-01, AGENT-02, AGENT-04, RISK-01, RISK-02
- `.planning/ROADMAP.md` §Phase 3 — success criteria (provider swap, structured signal, risk rejection, paper fill, decision log)
- `.planning/research/STACK.md` — LangGraph 1.1.10, anthropic 0.97.0, openai 2.33.0 — confirmed versions

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `EventBus` (`src/trading_harness/core/bus.py`): agent subscribes to `IndicatorEvent` and `NewsEvent`; publishes `TradeSignal` events
- `Clock` ABC (`src/trading_harness/core/clock.py`): inject into agent for UTC timestamps; `SimulatedClock` drives deterministic tests
- `KillSwitch` (`src/trading_harness/core/kill_switch.py`): daily loss halt calls `kill_switch.trigger()`
- `Settings` / `load_settings()` (`src/trading_harness/config/settings.py`): add `AgentSettings` nested model (`AGENT__*` env vars) and extend `RiskSettings` with `daily_loss_pct`
- `DataPipeline` (`src/trading_harness/data/pipeline.py`): Phase 3's `TradingPipeline` or agent harness composes on top of this

### Established Patterns
- **Frozen Pydantic BaseModel for events** — `TradeSignal` and `FillEvent` follow the same pattern as `BarEvent`
- **UTC-aware datetimes everywhere** — all timestamps use `tzinfo=timezone.utc`
- **`@bus.subscribe(EventType)` decorator** — agent registers before `bus.start()`
- **No bare `datetime.now()` calls** — all time via injected `Clock`
- **structlog exclusively** — never `logging.getLogger`
- **`uv add` for dependencies** — all installs via uv

### Integration Points
- Agent subscribes to `IndicatorEvent` and `NewsEvent`, accumulates context window
- Agent publishes `TradeSignal` event to bus after LLM call
- `RiskEngine` subscribes to (or is called inline with) `TradeSignal`
- `PaperBroker` receives approved signals, publishes `FillEvent`
- SQLite logger subscribes to decision events

</code_context>

<specifics>
## Specific Ideas

- `AGENT__CONTEXT_BARS=3` as the default and the naming convention for the env var
- `RISK__DAILY_LOSS_PCT=0.10` (10%) — user-specified value
- Fixed 5 bps slippage constant: `SLIPPAGE_BPS = 5` (not configurable for now, keep it simple)
- SQLite db path: `data/reasoning.db` with `AGENT__REASONING_DB` env override

</specifics>

<deferred>
## Deferred Ideas

- Per-agent model selection (different agents use different LLMs) — Phase 6 multi-agent concern
- Realistic slippage model (market impact, volume-weighted) — can revisit in Phase 5 when live brokers connect
- Position-level stop-loss orders — agent can reason about exits; harness doesn't enforce them until Phase 5
- Backtesting mode (replay historical data through the agent loop) — v2 requirement, deferred
- Redis for agent state — in STACK.md but not needed until Phase 6 multi-agent coordination

</deferred>

---

*Phase: 3-single-agent-loop-paper-trading*
*Context gathered: 2026-05-03*

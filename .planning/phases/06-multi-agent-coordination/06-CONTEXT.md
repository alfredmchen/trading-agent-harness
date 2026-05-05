# Phase 6: Multi-Agent Coordination - Context

**Gathered:** 2026-05-04
**Status:** Ready for planning

<domain>
## Phase Boundary

Multiple `AgentLoop` instances run concurrently in a single harness session. Each agent has its own identity, symbol filter, system prompt, LLM model, and timeframe. Agents share signals and reasoning with each other via a new `PeerSignalEvent` on the existing `EventBus` — every agent broadcasts its decision after each cycle; every other agent injects received peer signals as context into its next LLM prompt. All agents share a single broker and a single `RiskEngine`. Agent configurations are loaded from `agents.toml`; if the file is absent, the harness falls back to single-agent mode from existing Settings. Each agent's decision log is stored and queryable independently by `agent_id` (DecisionLogger already supports this).

</domain>

<decisions>
## Implementation Decisions

### D-01: Inter-Agent Signal Sharing
- **D-01:** Each agent publishes a `PeerSignalEvent` after every decision cycle. `PeerSignalEvent` contains: `agent_id`, `symbol`, `direction`, `confidence`, and the full `rationale` text.
- **D-02:** All other agents subscribe to `PeerSignalEvent` via the existing `EventBus` fan-out. Received peer signals are injected into the LLM prompt as peer context ("Agent X signaled BUY AAPL: [rationale]").
- **D-03:** Agent B uses peer signals as **context only** — it still runs its own full decision cycle. Peer signals never trigger auto-execution. Each agent remains independently decisive.
- **D-04:** Signal sharing is **one-way broadcast** — every agent publishes to the bus; every other agent subscribes. No directed routing, no configurable peer lists in Phase 6.

### D-05: Agent Specialization
Agents are differentiated along four independent axes — all four are config-driven:
- **System prompt / strategy** — e.g., "You are a momentum trader" vs. "You are a sentiment analyst"
- **Symbol filter** — each agent watches a specific set of symbols (e.g., `["AAPL", "TSLA"]` vs. `["BTC/USDT", "ETH/USDT"]`)
- **LLM model** — each agent can use a different model (Claude Opus, GPT-4o, Haiku, etc.) via the existing `LLMProvider` abstraction
- **Timeframe** — each agent can operate on a different bar aggregation window (e.g., `"1m"` vs. `"15m"`)

### D-06: Execution Model
- **D-06:** All agents are independent executors — each submits `TradeSignal` events independently. The existing `RiskEngine` enforces portfolio-level position limits on the shared broker, blocking any signal that would breach limits regardless of which agent generated it.
- **D-07:** All agents share **one broker instance** (paper or live). Portfolio state — cash balance and positions map — is unified. The risk engine sees the combined portfolio across all agents.
- **D-08:** No quorum, no coordinator, no first-signal-wins logic in Phase 6. The shared `RiskEngine` is the sole arbiter of execution.

### D-09: Agent Configuration
- **D-09:** Agents are defined in `agents.toml` at the project root. Format: TOML with `[[agents]]` array entries. Each entry has: `id`, `model`, `symbols`, `system_prompt`, `timeframe`.
- **D-10:** The path to `agents.toml` is configurable via `AGENTS_CONFIG_PATH` in Settings (default: `"agents.toml"`). `TradingPipeline` loads it at startup using `tomllib`.
- **D-11:** **Backward compatibility** — if `agents.toml` does not exist, `TradingPipeline` falls back to constructing a single `AgentLoop` from the existing `AgentSettings` in Settings. All Phase 3/5 behavior is preserved with no breaking changes.

### Claude's Discretion
- Exact `PeerSignalEvent` field names and Pydantic model structure
- How peer signals are formatted in the LLM prompt (the exact prompt injection template)
- How `TradingPipeline` manages the list of `AgentLoop` instances internally (e.g., `self._agent_loops: list[AgentLoop]`)
- TOML schema validation approach (whether to use Pydantic or tomllib native parsing)

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Core Architecture
- `src/trading_harness/core/bus.py` — EventBus implementation; fan-out model, subscribe decorator, publish semantics. New `PeerSignalEvent` must follow the same subscription pattern.
- `src/trading_harness/core/events.py` — All existing event types. Add `PeerSignalEvent` here following the same Pydantic model pattern.
- `src/trading_harness/agents/loop.py` — Current `AgentLoop` implementation with `agent_id` support. Phase 6 extends this to publish `PeerSignalEvent` and consume peer signals from other agents.
- `src/trading_harness/agents/pipeline.py` — `TradingPipeline` — the entry point to extend for multi-agent. Currently holds `self.agent_loop: AgentLoop`; must become `self._agent_loops: list[AgentLoop]`.

### Configuration Pattern
- `src/trading_harness/config/settings.py` — Existing `Settings` / `AgentSettings` pattern using Pydantic BaseSettings. `AGENTS_CONFIG_PATH` field goes here.
- `.env.example` — Update with `AGENTS_CONFIG_PATH=agents.toml` example.

### Decision Logging (already per-agent)
- `src/trading_harness/agents/logger.py` — `DecisionLogger` already stores and queries by `agent_id`. Phase 6 must ensure each `AgentLoop` is constructed with its own unique `agent_id`.

### Requirements
- `.planning/REQUIREMENTS.md` — AGENT-03 is the primary requirement: "Harness supports multi-agent coordination: multiple agents can run concurrently, share signals, and pass reasoning to each other via the event bus."

### Phase 6 Success Criteria (from ROADMAP.md)
1. Two or more agents run concurrently without blocking each other
2. An agent publishes a signal/reasoning to the event bus and another receives it as a typed input
3. Each agent's reasoning trace is queryable by agent ID independently

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `EventBus` (`core/bus.py`) — Already supports N subscribers on any event type via per-subscriber queues. `PeerSignalEvent` just needs to be registered like any other event type. No changes needed to `EventBus` itself.
- `AgentLoop.agent_id` (`agents/loop.py:76`) — `agent_id` parameter already exists and is passed to `DecisionLogger`. Multiple instances with different IDs will automatically produce separate decision log entries.
- `LLMProvider` (`agents/llm_provider.py`) — Already accepts a model name string. Passing a different model per `AgentLoop` instance works without changes.
- `DecisionLogger` (`agents/logger.py`) — Already queries by `agent_id` (Phase 4). Phase 6 gets per-agent queryability for free.

### Established Patterns
- Pydantic `BaseModel` for all event types (`core/events.py`) — `PeerSignalEvent` follows the same pattern.
- `@bus.subscribe(EventType)` at `AgentLoop.__init__` (not at `start()`) — Pitfall 5 from Phase 5 applies here too. `PeerSignalEvent` subscriptions must be registered at construction time.
- `tomllib` is stdlib in Python 3.11+ — already the project's Python version. No new dependency needed for TOML parsing.

### Integration Points
- `TradingPipeline.__init__` — Where `AgentLoop` instances are constructed from config. This is the primary change point.
- `AgentLoop._decide()` — Where peer signal context gets injected into the LLM prompt. This is the second primary change point.
- `AgentLoop` post-decision step — Where `PeerSignalEvent` is published after every `_decide()` completes.

</code_context>

<specifics>
## Specific Ideas

- `agents.toml` format uses TOML `[[agents]]` array (user confirmed the preview with this exact format).
- Example agents: a momentum trader on equities (AAPL/TSLA, 1m bars, Claude Sonnet) and a sentiment analyst on crypto (BTC/USDT, 15m bars, GPT-4o).
- The peer context injection in the LLM prompt should show peer agent ID, their signal direction, and their rationale — enough for the receiving agent to reason about agreement or disagreement.

</specifics>

<deferred>
## Deferred Ideas

None — discussion stayed within phase scope.

</deferred>

---

*Phase: 6-Multi-Agent Coordination*
*Context gathered: 2026-05-04*

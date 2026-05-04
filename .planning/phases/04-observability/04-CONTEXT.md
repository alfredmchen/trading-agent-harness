# Phase 4: Observability - Context

**Gathered:** 2026-05-03
**Status:** Ready for planning

<domain>
## Phase Boundary

Phase 4 makes every agent decision queryable, replayable, and cost-trackable. The Phase 3 `DecisionLogger` already writes to SQLite — Phase 4 adds Langfuse integration for rich tracing/cost, a CLI for local querying, and a replay command that reconstructs any historical decision cycle from stored data.

Delivers: Langfuse wiring, CLI query tool, replay command.
Does NOT deliver: new agent capabilities, schema changes to `DecisionRow`, UI dashboard, self-hosted Langfuse infrastructure.

</domain>

<decisions>
## Implementation Decisions

### Langfuse Integration
- **D-01:** Langfuse is the **primary** observability store. SQLite `DecisionLogger` is retained for offline/structured queries but Langfuse is the canonical source for traces, cost, and latency.
- **D-02:** Use **Langfuse Cloud free tier** (cloud.langfuse.com). `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` added to `.env` and `.env.example`. Self-hosting is a future concern — same SDK, just different env vars.
- **D-03:** Wire LangGraph into Langfuse via **LangChain callbacks** — inject `CallbackHandler` into `graph.ainvoke()`. No changes to `graph.py` logic; handler injected at runtime by `AgentLoop`. Auto-captures every node, LLM call, token count, and latency.

### Token Cost Tracking
- **D-04:** Token usage and cost live **in Langfuse only**. No changes to `DecisionRow` schema or the `decisions` SQLite table. OBS-03 is satisfied by querying Langfuse (SDK or web UI).

### Query Interface
- **D-05:** Implement a **CLI script**: `python -m trading_harness.cli decisions <subcommand>`. Entry points: `list` (filtered table of decisions) and `show <id>` (replay a single cycle).
- **D-06:** CLI list output is a **rich-formatted table** (columns: ts, symbol, agent_id, direction, risk_outcome). Uses the `rich` library.
- **D-07:** CLI filters for `list`: `--agent`, `--symbol`, `--from` (ISO datetime), `--to`, `--limit` (default 20).

### Replay Semantics
- **D-08:** Replay is **passive display only** — reconstruct and show the stored data, no LLM re-invocation. Uses data already in the `decisions` table.
- **D-09:** `show <id>` prints labeled sections in order: **Market Snapshot → Indicators → Prompt sent to LLM → LLM response → Signal → Risk outcome → Fill**. Formatted with `rich` for readability in terminal.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Existing Phase 3 implementation
- `src/trading_harness/agents/logger.py` — `DecisionLogger`, `DecisionRow`, SQLite schema (`decisions` table), WAL mode, path validation. Phase 4 reads from this store; must not break the writer.
- `src/trading_harness/agents/loop.py` — `AgentLoop._run_decision_cycle()` — this is where the Langfuse `CallbackHandler` must be injected into `graph.ainvoke()`.
- `src/trading_harness/agents/graph.py` — `build_agent_graph()` — 4-node StateGraph. Callbacks are passed via `RunnableConfig`, not by modifying this file.

### Requirements
- `.planning/REQUIREMENTS.md` §OBS-01, OBS-02, OBS-03 — the three observability requirements this phase satisfies.

### Tech stack decisions
- `.planning/research/STACK.md` §Observability — Langfuse 4.5.1 rationale (vs LangSmith, Arize Phoenix), self-hosted preference documented. Cloud free tier approved for Phase 4.

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `DecisionLogger` / `decisions` table: already has `ts` index and `symbol` index — queries by agent+time range are fast without additional migration.
- `structlog` is already the project logger — use it for CLI command logging too.
- `aiosqlite` is already installed — async reads for the query layer.

### Established Patterns
- **Lifecycle pattern (start/stop):** All Phase 3 components use `async start()` / `async stop()`. Any new `QueryEngine` class should follow the same pattern.
- **Settings via BaseSettings:** New Langfuse config (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`) should be added as an `ObservabilitySettings(BaseSettings)` sub-model in `settings.py`, consistent with `AgentSettings`, `RiskSettings`, `IndicatorSettings`.
- **INFRA-04 compliance:** API keys env-only, never in source code.

### Integration Points
- `AgentLoop._run_decision_cycle()` — inject Langfuse `CallbackHandler` here before `graph.ainvoke()`.
- `settings.py` — add `ObservabilitySettings` sub-model.
- New module: `src/trading_harness/observability/` — CLI entry point + query layer.

</code_context>

<specifics>
## Specific Ideas

- CLI invocation pattern: `python -m trading_harness.cli decisions list --agent agent-001 --symbol AAPL --limit 10`
- Replay output is terminal-readable structured sections (no browser required for basic use). Langfuse web UI is the "rich" experience.

</specifics>

<deferred>
## Deferred Ideas

- **Self-hosted Langfuse (Docker Compose):** Docker Compose self-hosting is the long-term goal per STACK.md. Deferred — same SDK, swap env vars when ready.
- **Active replay (LLM re-invocation):** Re-running the LLM with stored inputs for comparison. Out of scope for Phase 4 — passive display covers OBS-02. Could be a v2 feature.
- **OBS-04 P&L dashboard:** Position and P&L dashboard is a v2 requirement. Not in Phase 4.

</deferred>

---

*Phase: 4-Observability*
*Context gathered: 2026-05-03*

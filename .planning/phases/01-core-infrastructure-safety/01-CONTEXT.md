# Phase 1: Core Infrastructure & Safety - Context

**Gathered:** 2026-05-02
**Status:** Ready for planning

<domain>
## Phase Boundary

Build the harness skeleton: a typed in-process asyncio event bus, a unified clock abstraction (real and simulated), a kill switch with circuit breakers (manual, max drawdown, daily loss), and secure secrets management via Pydantic BaseSettings + .env. This phase produces zero trading logic — it is the foundation every downstream phase plugs into.

</domain>

<decisions>
## Implementation Decisions

### Project Skeleton
- **D-01:** `src/` layout — package lives at `src/trading_harness/`
- **D-02:** Top-level module name: `trading_harness`
- **D-03:** Internal modules organized by architectural layer: `core/`, `data/`, `agents/`, `risk/`, `execution/`, `observability/`
- **D-04:** Tests at `tests/` root, mirroring `src/` structure (standard pytest layout)

### Event Bus
- **D-05:** In-process asyncio — `asyncio.Queue` per subscriber, no external dependencies (Redis deferred to Phase 6 when multi-agent needs it)
- **D-06:** Subscriber registration via decorator pattern: `@bus.subscribe(BarEvent)` above handler functions
- **D-07:** Subscriber exceptions are logged with full traceback; bus continues delivering events to other subscribers — one bad handler does not halt the harness

### Config & Secrets
- **D-08:** Settings via Pydantic `BaseSettings` — reads from `.env` file and environment variables, validates types at startup
- **D-09:** API keys stored in `.env` at project root, added to `.gitignore` on project creation — never committed
- **D-10:** Fail-fast validation at startup: if required secrets are missing, raise a clear error listing exactly which keys are absent before any component initializes

### Kill Switch & Circuit Breakers
- **D-11:** Kill switch halts by stopping the event bus from delivering new events — components that depend on events naturally stop; clean integration point for all future phases
- **D-12:** Circuit breaker state (current drawdown %, today's realized loss $) tracked in-memory in a `RiskState` object — resets on process restart (persistence deferred; no real trades in Phase 1)
- **D-13:** Circuit breaker thresholds (`MAX_DRAWDOWN_PCT`, `DAILY_LOSS_LIMIT`) configured via `.env` / Pydantic settings, consistent with D-08/D-09

### Claude's Discretion
- Event type hierarchy design (base `Event` class, typed subclasses) — planner picks idiomatic Python approach using `pydantic.BaseModel` or `dataclasses`
- Clock abstraction API surface — planner decides whether `now()`, `sleep()`, and tick callbacks are on a single `Clock` interface

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Project Context
- `.planning/PROJECT.md` — Project goals, core value, key decisions (risk engine must be pure Python, LLM provider abstraction required)
- `.planning/REQUIREMENTS.md` — INFRA-01 through INFRA-04 (the 4 requirements this phase covers)
- `.planning/ROADMAP.md` §Phase 1 — Success criteria for this phase (typed event verification, clock parity, kill switch test, secrets grep-clean)

### Research Findings
- `.planning/research/STACK.md` — LangGraph 1.1.10, Pydantic v2, uv package manager, QuestDB/Redis for later phases
- `.planning/research/ARCHITECTURE.md` — Event-driven architecture pattern, component responsibility table, recommended folder structure, build order rationale
- `.planning/research/PITFALLS.md` — Kill switch as prerequisite (Knight Capital incident), secrets management failures, async pitfalls in Python trading systems

### No external ADRs or specs yet — this is a greenfield project.

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- None yet — greenfield project, no existing code.

### Established Patterns
- None yet — patterns will emerge from Phase 1 and be captured in CLAUDE.md for downstream phases.

### Integration Points
- Phase 1 exports: `EventBus`, `Clock`, `KillSwitch`, `Settings` — every subsequent phase imports from `trading_harness.core`

</code_context>

<specifics>
## Specific Ideas

- Kill switch should be demonstrably testable in Phase 1 even without a broker — the success criteria explicitly require triggering it in a test run
- `.env.example` file should be created alongside `.env` (committed) showing which keys are needed without real values — prevents "what do I need to configure?" confusion

</specifics>

<deferred>
## Deferred Ideas

- Redis pub/sub transport for event bus — deferred to Phase 6 when multi-agent coordination requires cross-process messaging
- Persisted circuit breaker state (survive restarts) — deferred until real trades exist and restart resilience matters
- External kill switch trigger (HTTP/Telegram) — scoped to Phase 5 per the roadmap

None — discussion stayed within phase scope.

</deferred>

---

*Phase: 1-Core Infrastructure & Safety*
*Context gathered: 2026-05-02*

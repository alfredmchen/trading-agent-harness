---
phase: 06
slug: multi-agent-coordination
status: draft
nyquist_compliant: false
wave_0_complete: false
created: 2026-05-05
---

# Phase 06 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest |
| **Config file** | pyproject.toml |
| **Quick run command** | `uv run pytest tests/agents/ tests/core/ -q --tb=short` |
| **Full suite command** | `uv run pytest tests/ -q --tb=short` |
| **Estimated runtime** | ~10 seconds |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest tests/agents/ tests/core/ -q --tb=short`
- **After each plan completes:** Run full suite `uv run pytest tests/ -q --tb=short`
- **Target:** 0 failures at every checkpoint

---

## Wave Checkpoints

### Wave 1 (Foundation)
- [ ] `PeerSignalEvent` importable from `core/events.py`
- [ ] `AgentLoop` publishes `PeerSignalEvent` after `_decide()`
- [ ] `AgentLoop` subscribes to `PeerSignalEvent` and buffers received signals
- [ ] `AGENTS_CONFIG_PATH` field present in Settings
- [ ] `agents.toml` loads correctly via `tomllib`
- [ ] Fallback to single-agent mode when `agents.toml` absent

### Wave 2 (Integration)
- [ ] Two `AgentLoop` instances run concurrently in `TradingPipeline` without blocking
- [ ] Each agent's peer buffer populated with signals from the other agent
- [ ] Peer context injected into LLM prompt via `AgentState`
- [ ] Each agent's decisions queryable by `agent_id` independently
- [ ] `DecisionLogger` has `agent_id` index for query performance
- [ ] Full test suite passes (no regressions)

---

## Anti-Patterns to Prevent

- Do NOT mutate the module-level `SYSTEM_PROMPT` constant in `snapshot.py` — pass per-agent system prompt through `initial_state` → `AgentState`
- Do NOT call `bus.start()` before all `AgentLoop` instances are constructed (Pitfall 5)
- Do NOT use `asyncio.run()` inside an existing event loop — use `asyncio.create_task()`
- Do NOT share mutable state between concurrent `_decide()` calls without asyncio safety analysis


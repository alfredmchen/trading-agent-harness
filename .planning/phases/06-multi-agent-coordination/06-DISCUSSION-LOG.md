# Phase 6: Multi-Agent Coordination - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-05-04
**Phase:** 6-multi-agent-coordination
**Areas discussed:** What agents share, Agent specialization, Execution model, Agent configuration

---

## What Agents Share

| Option | Description | Selected |
|--------|-------------|----------|
| Full signal + rationale | PeerSignalEvent with symbol, direction, confidence, and full reasoning text | ✓ |
| Reasoning text only | Peer review model — Agent B sees thinking but not conclusion | |
| Signal direction only | BUY/SELL/HOLD verdict without reasoning | |

**User's choice:** Full signal + rationale

| Option | Description | Selected |
|--------|-------------|----------|
| Context only — Agent B decides independently | Peer signal injected as LLM context; Agent B still runs its own full cycle | ✓ |
| Auto-execute if agents agree | Ensemble gate — order submitted only when multiple agents signal same direction | |

**User's choice:** Context only — no auto-execution from peer signals

| Option | Description | Selected |
|--------|-------------|----------|
| One-way broadcast | Every agent publishes; every agent subscribes to all peers. Simple fan-out. | ✓ |
| Configurable per agent | Each agent specifies which peers it listens to (directed graph) | |
| You decide | Claude picks simplest approach | |

**User's choice:** One-way broadcast

---

## Agent Specialization

**User's choice:** All four axes selected — agents differ by:
- System prompt / strategy
- Symbol filter
- LLM model
- Timeframe / bar aggregation

---

## Execution Model

| Option | Description | Selected |
|--------|-------------|----------|
| Independent execution, shared risk engine | All agents submit independently; RiskEngine enforces portfolio-level limits | ✓ |
| First signal wins, rest ignored | Only first same-symbol signal per cycle is submitted | |
| Quorum required | Order submitted only if N-of-M agents agree | |

**User's choice:** Independent execution, shared risk engine

| Option | Description | Selected |
|--------|-------------|----------|
| Shared broker | All agents share one broker instance; unified portfolio state | ✓ |
| Per-agent broker | Each agent has its own capital allocation and isolated positions | |

**User's choice:** Shared broker

---

## Agent Configuration

| Option | Description | Selected |
|--------|-------------|----------|
| TOML/YAML agents config file | agents.toml with [[agents]] array; each agent is a named section | ✓ |
| Extend existing .env / Settings | AGENTS JSON list inside Pydantic Settings | |
| Programmatic only | Users construct AgentLoop instances in code | |

**User's choice:** TOML config file (agents.toml)

| Option | Description | Selected |
|--------|-------------|----------|
| Path in Settings | AGENTS_CONFIG_PATH field in Settings, defaults to "agents.toml" | ✓ |
| Fixed path | Always looks for agents.toml in working directory | |
| CLI flag | Path passed as --agents flag at startup | |

**User's choice:** Path in Settings

| Option | Description | Selected |
|--------|-------------|----------|
| Fall back to single-agent from Settings | If agents.toml missing, behave like Phase 3/5 single-agent mode | ✓ |
| Error if missing | agents.toml required; startup fails without it | |

**User's choice:** Backward-compatible fallback to single-agent mode

---

## Claude's Discretion

- Exact `PeerSignalEvent` Pydantic model field names
- Prompt injection template for peer context in the LLM call
- Internal data structure for managing multiple `AgentLoop` instances in `TradingPipeline`
- TOML schema validation approach

## Deferred Ideas

None — discussion stayed within phase scope.

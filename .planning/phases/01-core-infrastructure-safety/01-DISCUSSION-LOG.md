# Phase 1: Core Infrastructure & Safety - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-05-02
**Phase:** 1-Core Infrastructure & Safety
**Areas discussed:** Project Skeleton, Event Bus Design, Config & Secrets Pattern, Kill Switch Wiring

---

## Project Skeleton

| Option | Description | Selected |
|--------|-------------|----------|
| src/ layout | src/trading_harness/ — standard modern Python packaging, avoids import confusion | ✓ |
| Flat layout | trading_harness/ at root — simpler but import edginess when running tests | |
| Monorepo (services) | packages/harness/, packages/agents/ — only if publishing as separate PyPI packages | |

**User's choice:** src/ layout
**Notes:** No hesitation — picked recommended option.

---

| Option | Description | Selected |
|--------|-------------|----------|
| trading_harness | Matches the project name exactly | ✓ |
| harness | Shorter, but generic | |
| tah | Project code abbreviation | |

**User's choice:** trading_harness

---

| Option | Description | Selected |
|--------|-------------|----------|
| By layer | core/, data/, agents/, risk/, execution/, observability/ | ✓ |
| By feature | event_bus/, clock/, kill_switch/, secrets/ | |
| Flat with prefixes | event_bus.py, clock.py at root | |

**User's choice:** By layer (mirrors architectural layers)

---

| Option | Description | Selected |
|--------|-------------|----------|
| tests/ at root | Standard pytest layout, mirrors src/ | ✓ |
| Co-located | test_*.py next to each module inside src/ | |
| No tests in Phase 1 | Skip until later | |

**User's choice:** tests/ at root

---

## Event Bus Design

| Option | Description | Selected |
|--------|-------------|----------|
| In-process asyncio | asyncio.Queue per subscriber, no external deps | ✓ |
| Redis pub/sub from day 1 | Requires Redis running, adds infra complexity | |
| LangGraph state as the bus | Tightly couples infra to orchestration framework from Phase 1 | |

**User's choice:** In-process asyncio
**Notes:** User asked what the event bus does — explained it as the "nervous system" of the harness (decoupled pub/sub between data pipeline, agents, risk, and execution). After explanation user said "makes sense lets go with In-process asyncio."

---

| Option | Description | Selected |
|--------|-------------|----------|
| Decorator pattern | @bus.subscribe(BarEvent) above handler | ✓ |
| Explicit register call | bus.subscribe(BarEvent, handler) during setup | |
| You decide | Let planner pick | |

**User's choice:** Decorator pattern

---

| Option | Description | Selected |
|--------|-------------|----------|
| Log and continue | Failed subscriber logged, bus keeps running | ✓ |
| Halt the harness | Any subscriber exception triggers kill switch | |
| You decide | | |

**User's choice:** Log and continue

---

## Config & Secrets Pattern

| Option | Description | Selected |
|--------|-------------|----------|
| Pydantic BaseSettings + .env | Reads from .env, validates types automatically | ✓ |
| YAML config file | Human-readable but no type validation | |
| You decide | | |

**User's choice:** Pydantic BaseSettings + .env

---

| Option | Description | Selected |
|--------|-------------|----------|
| .env file, git-ignored | Simple, standard, never committed | ✓ |
| OS keyring | More secure but extra setup | |
| 1Password / external secrets manager | Most secure, significant overhead | |

**User's choice:** .env file, git-ignored

---

| Option | Description | Selected |
|--------|-------------|----------|
| Fail fast | Startup raises error listing missing keys | ✓ |
| Warn but continue | Log warning, fail when key is actually used | |
| You decide | | |

**User's choice:** Fail fast at startup

---

## Kill Switch Wiring

| Option | Description | Selected |
|--------|-------------|----------|
| Halts the event bus | Kill switch stops bus from delivering new events | ✓ |
| Raises system-wide exception | KillSwitchTriggered propagates through asyncio loop | |
| Sets a global flag | is_halted flag each component checks | |

**User's choice:** Halts the event bus

---

| Option | Description | Selected |
|--------|-------------|----------|
| In-memory counters | RiskState object tracks drawdown % and daily loss $ | ✓ |
| Persisted to disk | State survives restarts | |
| You decide | | |

**User's choice:** In-memory counters (resets on restart, no real trades in Phase 1)

---

| Option | Description | Selected |
|--------|-------------|----------|
| Via .env / Pydantic settings | MAX_DRAWDOWN_PCT and DAILY_LOSS_LIMIT in .env | ✓ |
| Hardcoded defaults with override | Defaults in code, overridable at runtime | |
| You decide | | |

**User's choice:** Via .env / Pydantic settings

---

## Claude's Discretion

- Event type hierarchy (base Event class, typed subclasses) — planner picks idiomatic approach
- Clock abstraction API surface — planner decides interface

## Deferred Ideas

- Redis pub/sub for event bus — Phase 6 (multi-agent coordination)
- Persisted circuit breaker state — after real trades exist
- External kill switch trigger (HTTP/Telegram) — Phase 5

# Phase 4: Observability - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-05-03
**Phase:** 4-Observability
**Areas discussed:** Langfuse vs SQLite, Token cost tracking, Query interface, Replay semantics

---

## Langfuse vs SQLite

| Option | Description | Selected |
|--------|-------------|----------|
| Langfuse primary | Langfuse owns traces/cost/replay. SQLite kept for offline use. | ✓ |
| SQLite only | Skip Langfuse, extend DecisionLogger schema, add custom query layer. | |
| Both — dual write | Write to both; serve different purposes (SQL vs visual trace browser). | |

**Cloud vs self-hosted:**

| Option | Description | Selected |
|--------|-------------|----------|
| Cloud free tier | Sign up, get API keys, add to .env. Zero infrastructure. | ✓ |
| Docker Compose locally | Self-hosted from day one. ~5 min setup, data stays local. | |

*User asked which was easier — clarified Cloud is significantly simpler (2-minute signup vs full Postgres+ClickHouse stack). User chose Cloud with intent to self-host later.*

**Wiring approach:**

| Option | Description | Selected |
|--------|-------------|----------|
| LangChain callbacks | Inject CallbackHandler into graph.ainvoke(). No graph.py changes. | ✓ |
| @observe decorator | Wrap functions explicitly. More control, more code changes. | |

**Notes:** Langfuse was explicitly chosen in STACK.md for self-hosted LLM observability. Phase 4 activates it. Cloud free tier (50k observations/month) is sufficient for paper trading dev.

---

## Token Cost Tracking

| Option | Description | Selected |
|--------|-------------|----------|
| Langfuse only | Cost lives in Langfuse. No DecisionRow schema changes. | ✓ |
| Both — add to SQLite too | Add input_tokens, output_tokens, cost_usd columns. Offline queries. Requires migration. | |

**Notes:** Since Langfuse auto-captures token usage via callbacks, adding it to SQLite would be redundant for most use cases. Schema kept clean.

---

## Query Interface

| Option | Description | Selected |
|--------|-------------|----------|
| CLI script | `python -m trading_harness.cli decisions list ...` | ✓ |
| Python query API | ReasoningStore class with .query() methods. | |
| Both | CLI wraps Python API. More code. | |

**Output format:**

| Option | Description | Selected |
|--------|-------------|----------|
| Rich table | Formatted table (ts, symbol, agent_id, direction, risk_outcome). | ✓ |
| JSON | Raw JSON, pipeable. | |
| You decide | Claude picks simplest. | |

**Notes:** CLI pairs with Langfuse web UI — CLI for quick terminal inspection, Langfuse for deep trace browsing.

---

## Replay Semantics

| Option | Description | Selected |
|--------|-------------|----------|
| Passive display | Show stored snapshot/prompt/response. No LLM call. | ✓ |
| Active re-invocation | Re-run LLM with stored inputs. Compare old vs new response. | |

**Display format:**

| Option | Description | Selected |
|--------|-------------|----------|
| Structured sections | Market Snapshot → Indicators → Prompt → LLM response → Signal → Risk → Fill. | ✓ |
| Langfuse trace link | Print trace URL, open in browser. Requires trace_id in SQLite. | |

**Notes:** All data needed for passive replay is already in the decisions table (snapshot, prompt, llm_response, signal, risk_outcome, fill_outcome). No new storage required.

---

## Claude's Discretion

None — all major decisions made by user.

## Deferred Ideas

- **Self-hosted Langfuse:** Docker Compose self-hosting deferred. Same SDK, swap env vars when ready.
- **Active replay:** Re-invoking LLM for comparison deferred to v2.
- **OBS-04 P&L dashboard:** v2 requirement, not Phase 4.

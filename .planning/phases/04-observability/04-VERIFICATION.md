---
phase: 04-observability
verified: 2026-05-03T00:00:00Z
status: human_needed
score: 7/8 must-haves verified
overrides_applied: 0
human_verification:
  - test: "Configure Langfuse Cloud credentials (LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY), run a multi-cycle agent loop, then open the Langfuse Cloud dashboard and confirm (a) traces with all 4 LangGraph nodes appear, (b) token usage per cycle is recorded, and (c) aggregate cost per agent is correct and non-zero."
    expected: "Langfuse Cloud shows traces with per-cycle token counts and estimated USD cost queryable per agent and in aggregate. Each trace contains all 4 LangGraph node spans."
    why_human: "OBS-03 cost tracking lives entirely in Langfuse Cloud (D-04 design decision). No local CLI or SQLite column exists for cost/token data. The code wires the CallbackHandler correctly, but whether token usage actually appears in Langfuse and maps to cost requires a live run with real Langfuse credentials — cannot be verified without network calls or external service access."
---

# Phase 4: Observability Verification Report

**Phase Goal:** Every agent decision is persistently stored and reviewable — the user can browse reasoning traces, step back through any historical decision cycle, and query total LLM token cost across runs.
**Verified:** 2026-05-03
**Status:** human_needed
**Re-verification:** No — initial verification

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | `langfuse==4.5.1` and `rich>=13.0.0` are declared in pyproject.toml dependencies | VERIFIED | `grep "langfuse==4.5.1" pyproject.toml` returns 1; `grep "rich>=13.0.0"` returns 1 |
| 2 | `.env.example` documents LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, and LANGFUSE_HOST | VERIFIED | Phase 4 section present with placeholder values; `grep -c LANGFUSE_PUBLIC_KEY .env.example` = 1 |
| 3 | `tests/conftest.py` mock_env fixture sets `LANGFUSE_TRACING_ENABLED=false` so SDK is a no-op in tests | VERIFIED | Line 57: `monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")` present exactly once |
| 4 | `ObservabilitySettings` sub-model with 4 fields is in settings.py; `Settings.observability` is wired with default_factory | VERIFIED | `class ObservabilitySettings(BaseSettings)` at line 121; `observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)` at line 202 |
| 5 | AgentLoop injects a fresh CallbackHandler per cycle and shuts down on stop() | VERIFIED | `from langfuse.langchain import CallbackHandler` at line 37; `config=invoke_config` at line 163; `get_client().shutdown()` at line 133; v2 import absent |
| 6 | User can `python -m trading_harness.cli decisions list` to browse recent decisions filtered by --agent/--symbol/--from/--to/--limit | VERIFIED | `build_parser()`, `cmd_list()`, and all 5 filter args confirmed in `__main__.py`; `--from not-a-date` exits 2 with argparse error (security T-4-02); CLI help shows all args |
| 7 | User can `python -m trading_harness.cli decisions show <id>` and sees seven labeled rich panels | VERIFIED | All 7 D-09 panel titles present as literals in `__main__.py` (Market Snapshot, Indicators, Prompt sent to LLM, LLM Response, Signal, Risk Outcome, Fill); `test_show_renders_all_seven_panels` passes |
| 8 | User can query total LLM token cost per agent and in aggregate across runs | UNCERTAIN | Token/cost data flows to Langfuse Cloud via CallbackHandler (D-04 design decision). The code wiring is correct but "queryable in aggregate" requires Langfuse Cloud UI or API access with live credentials. No local CLI command or SQLite column exists for cost. Requires human verification with real Langfuse setup. |

**Score:** 7/8 truths verified (1 UNCERTAIN — requires human)

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `pyproject.toml` | langfuse==4.5.1 and rich>=13.0.0 pinned | VERIFIED | Both entries present and uncommented |
| `.env.example` | Phase 4 Langfuse env var documentation | VERIFIED | Full Phase 4 block with LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST |
| `tests/conftest.py` | mock_env fixture extended with LANGFUSE_TRACING_ENABLED=false | VERIFIED | Line 57 confirmed |
| `tests/observability/__init__.py` | Test package marker | VERIFIED | File exists |
| `tests/observability/test_query_engine.py` | 8 GREEN tests for QueryEngine | VERIFIED | 8 tests, all pass (0.15s); `QueryEngine` imported from real module |
| `tests/cli/__init__.py` | Test package marker | VERIFIED | File exists |
| `tests/cli/test_cli_decisions.py` | 8 GREEN tests for CLI subcommands | VERIFIED | 8 tests, all pass; all 7 D-09 panel titles asserted |
| `src/trading_harness/config/settings.py` | ObservabilitySettings sub-model + Settings.observability nested field | VERIFIED | 4 fields (langfuse_public_key, langfuse_secret_key, langfuse_host, enabled); Optional[str] defaults for keys; default_factory wired |
| `src/trading_harness/agents/loop.py` | CallbackHandler injection + shutdown in stop() | VERIFIED | v3 import path (langfuse.langchain); _langfuse_active flag (4 occurrences); config=invoke_config; get_client().shutdown(); T-03-18 preserved |
| `tests/config/test_observability_settings.py` | 5 tests for ObservabilitySettings env override | VERIFIED | 5 tests pass |
| `src/trading_harness/observability/query.py` | QueryEngine with start/stop/list_decisions/get_decision (min 60 lines) | VERIFIED | 94 lines; all 4 methods present; parameterized SQL |
| `src/trading_harness/cli/__init__.py` | CLI package marker | VERIFIED | File exists with docstring |
| `src/trading_harness/cli/__main__.py` | build_parser, cmd_list, cmd_show, main (min 80 lines) | VERIFIED | 240 lines; all 4 functions present; datetime.fromisoformat validation; argparse.ArgumentTypeError; fill_str NULL guard |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| `tests/conftest.py` | Langfuse SDK | LANGFUSE_TRACING_ENABLED=false env var | VERIFIED | Line 57 confirmed; SDK is no-op in all tests |
| `src/trading_harness/agents/loop.py` | `langfuse.langchain.CallbackHandler` | `graph.ainvoke(initial_state, config=invoke_config)` | VERIFIED | `config=invoke_config` at line 163; invoke_config built with `{"callbacks": [CallbackHandler()]}` when _langfuse_active |
| `src/trading_harness/agents/loop.py` | `langfuse.get_client().shutdown()` | `AgentLoop.stop()` lifecycle hook | VERIFIED | `get_client().shutdown()` at line 133; gated on `_langfuse_active` |
| `src/trading_harness/config/settings.py` | `Settings.observability` nested field | `Field(default_factory=ObservabilitySettings)` | VERIFIED | Line 202 confirmed |
| `src/trading_harness/cli/__main__.py` | `src/trading_harness/observability/query.py` | `QueryEngine(` instantiated in cmd_list and cmd_show | VERIFIED | 2 occurrences of `QueryEngine(` in __main__.py; list_decisions and get_decision called |
| `src/trading_harness/observability/query.py` | decisions table (SQLite) | parameterized SELECT with WHERE clauses | VERIFIED | `SELECT * FROM decisions` with `?` placeholders; `WHERE id = ?`; `params.append(limit)` |
| `src/trading_harness/cli/__main__.py` | `rich.table.Table` / `rich.panel.Panel` | render functions in cmd_list (Table) and cmd_show (Panel x7) | VERIFIED | `from rich.console import Console`, `from rich.table import Table`, `from rich.panel import Panel` all present |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
|----------|---------------|--------|--------------------|--------|
| `cmd_list` in `__main__.py` | `rows` (from QueryEngine.list_decisions) | aiosqlite SELECT from decisions SQLite table | Yes — parameterized query against actual DB file | FLOWING |
| `cmd_show` in `__main__.py` | `row` (from QueryEngine.get_decision) | aiosqlite SELECT WHERE id=? from decisions table | Yes — single-row fetch; None guard for missing id | FLOWING |
| `AgentLoop._decide()` | `invoke_config` (CallbackHandler) | `_langfuse_active` flag from `__init__` Langfuse singleton init | Yes — gate checks enabled + both keys present | FLOWING (conditional on Langfuse credentials) |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| CLI rejects invalid ISO datetime before SQL | `python -m trading_harness.cli decisions list --from not-a-date` | Exit 2, argparse error printed | PASS |
| CLI `decisions list` help shows all 5 filter args | `python -m trading_harness.cli decisions list --help` | Shows --agent, --symbol, --from, --to, --limit, --db | PASS |
| CLI `decisions show` help shows positional `id` arg | `python -m trading_harness.cli decisions show --help` | Shows positional `id` argument | PASS |
| All observability+CLI tests pass | `uv run pytest tests/observability/ tests/cli/ -x -q` | 16 passed in 0.15s | PASS |
| Full test suite passes (no regressions) | `uv run pytest tests/ -x -q` | 238 passed, 1 warning in 7.45s | PASS |
| Token/cost queryable via Langfuse Cloud | Requires live Langfuse credentials and real run | Cannot test without external service | SKIP (human needed) |

### Requirements Coverage

| Requirement | Source Plan(s) | Description | Status | Evidence |
|-------------|---------------|-------------|--------|----------|
| OBS-01 | 04-01, 04-02, 04-03 | Reasoning traces stored persistently and reviewable: per-agent logs of inputs, reasoning, decisions, and outcomes with timestamps | SATISFIED | CallbackHandler injects into graph.ainvoke per cycle (loop.py:161); DecisionLogger SQLite write (Phase 3 foundation); CLI `decisions list` with --agent/--symbol/--from/--to filters; all tests GREEN |
| OBS-02 | 04-01, 04-03 | Decision replay: user can step back through any historical agent decision cycle and review the exact data and reasoning at that point in time | SATISFIED | `decisions show <id>` renders 7 labeled rich Panels (Market Snapshot, Indicators, Prompt sent to LLM, LLM Response, Signal, Risk Outcome, Fill); get_decision() fetches by id; not-found path prints friendly message |
| OBS-03 | 04-01, 04-02 | LLM cost tracking: token usage and estimated cost is recorded per agent per decision cycle and queryable in aggregate | NEEDS HUMAN | Code wiring is correct: CallbackHandler auto-captures token counts; D-04 design decision confines cost to Langfuse Cloud (not local SQLite). "Queryable in aggregate" requires Langfuse Cloud UI/API with live credentials. No local CLI cost query exists. |

**Orphaned requirements:** None. All three OBS requirements (OBS-01, OBS-02, OBS-03) are claimed by plans in this phase.

**REQUIREMENTS.md status note:** All three OBS requirements are still marked `- [ ]` (Pending) in REQUIREMENTS.md — they should be updated to `- [x]` (Implemented) after this phase is accepted.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| `src/trading_harness/observability/query.py` | 6, 58 | "Security" comments containing word "NEVER" — these are documentation comments, not code stubs | Info | Intentional; these are security invariant documentation strings, not placeholders |

No blocking anti-patterns found. No TODO/FIXME/PLACEHOLDER comments. No empty return stubs. No hardcoded empty data flowing to rendering. All implementations are substantive.

### Human Verification Required

#### 1. OBS-03: Token Cost Queryable in Langfuse Cloud

**Test:** Configure `.env` with real Langfuse Cloud credentials (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`). Run the agent loop for multiple cycles against a configured LLM provider. Then open the Langfuse Cloud dashboard at https://cloud.langfuse.com and navigate to the project.

**Expected:**
- Traces appear with all 4 LangGraph node spans visible (call_llm, risk_gate, execute_trade, log_decision or similar)
- Each trace shows token usage (input tokens, output tokens) per LLM call
- The "Cost" column shows a non-zero USD estimate per trace
- Filtering by agent_id in Langfuse shows per-agent cost aggregation
- Total cost across all runs is visible in aggregate view

**Why human:** OBS-03 is implemented via Langfuse Cloud (D-04 design decision — "Token usage and cost live in Langfuse only"). The code correctly injects `CallbackHandler` into `graph.ainvoke()` which should auto-capture token counts. But verification requires: (a) live Langfuse credentials, (b) an actual LLM API call that returns token counts, and (c) Langfuse Cloud having the model (e.g., `claude-sonnet-4-6`) in its pricing table. Cannot verify programmatically without network access to external services.

**Alternative acceptance:** If Langfuse Cloud does not have the model in its pricing table (cost shows $0), token counts must still be visible per trace. Cost can be configured manually via Langfuse model definitions UI.

### Gaps Summary

No FAILED truths or BLOCKER anti-patterns found. The one UNCERTAIN item (OBS-03 cost queryability) is the only gap, and it is correctly classified as human verification needed because:

1. The code wiring is complete and correct — `CallbackHandler` is injected into every `graph.ainvoke()` call when Langfuse is active
2. The design decision (D-04) explicitly delegates cost tracking to Langfuse Cloud
3. Verification requires real Langfuse credentials, a live LLM call, and Langfuse Cloud UI inspection — none of which are programmatically verifiable in this environment

All other phase deliverables are fully implemented and tested: 238 tests pass, all 7 D-09 panels render, parameterized SQL is confirmed, security validations (T-4-02, T-4-09) are verified, and no regressions were introduced to Phase 1-3 test suites.

---

_Verified: 2026-05-03_
_Verifier: Claude (gsd-verifier)_

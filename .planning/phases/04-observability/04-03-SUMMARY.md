---
phase: 04-observability
plan: 03
subsystem: observability
tags: [aiosqlite, rich, argparse, cli, query-engine, sqlite, parameterized-sql]

dependency_graph:
  requires:
    - phase: 04-01
      provides: "langfuse + rich installed; Wave 0 RED test stubs in tests/observability/ and tests/cli/"
    - phase: 03
      provides: "decisions SQLite table schema (DecisionLogger), CREATE_TABLE_SQL, aiosqlite pattern"
  provides:
    - "QueryEngine class in src/trading_harness/observability/query.py (start/stop/list_decisions/get_decision)"
    - "CLI package src/trading_harness/cli/ with decisions list and decisions show <id> subcommands"
    - "rich Table output for decisions list (D-06, D-07)"
    - "7 rich Panel output for decisions show (D-08, D-09)"
    - "ISO datetime validation before SQL (T-4-02 security)"
    - "16 GREEN tests in tests/observability/ and tests/cli/"
  affects:
    - "04-02 (Langfuse integration) — shares observability package"
    - "Phase 05+ — CLI is the user-facing query tool for historical decisions"

tech-stack:
  added: []
  patterns:
    - "QueryEngine lifecycle: start()/stop() mirrors DecisionLogger — persistent aiosqlite connection"
    - "Parameterized WHERE clause: build clause list + params list, f-string only assembles fixed column-name fragments (T-4-09)"
    - "argparse type= validator: _validate_iso() raises ArgumentTypeError (SystemExit) before SQL is reached (T-4-02)"
    - "CLI cmd_* coroutines called directly in tests — never asyncio.run inside pytest-asyncio loop (Pitfall 6)"
    - "fill_outcome NULL guard: if fill_str: before json.loads (Pitfall 5)"

key-files:
  created:
    - src/trading_harness/observability/query.py
    - src/trading_harness/cli/__init__.py
    - src/trading_harness/cli/__main__.py
  modified:
    - tests/observability/test_query_engine.py
    - tests/cli/test_cli_decisions.py

key-decisions:
  - "All filter values in list_decisions() pass via aiosqlite ? placeholders; only the WHERE skeleton uses f-string (T-4-09)"
  - "_validate_iso() uses datetime.fromisoformat() as argparse type= — invalid input is SystemExit before any SQL (T-4-02)"
  - "fill_outcome NULL guard: if fill_str: before json.loads — prevents crash on HOLD/rejected rows (Pitfall 5)"
  - "market_snapshot_blob uses snapshot['indicators'] and snapshot['news'] — no 'bars' key (verified from snapshot.py)"
  - "cmd_* are async coroutines; main() uses asyncio.run(); tests call coroutines directly (no asyncio.run in pytest)"

patterns-established:
  - "QueryEngine lifecycle pattern: mirrors DecisionLogger (start/stop with persistent connection)"
  - "Parameterized SQL filter pattern: clause list + params list, append limit as last param"
  - "CLI argparse type= validation: raise ArgumentTypeError for security-critical inputs"

requirements-completed: [OBS-01, OBS-02]

duration: 8min
completed: "2026-05-04"
---

# Phase 4 Plan 03: Query Engine and CLI Decisions Subcommands Summary

**QueryEngine with parameterized aiosqlite queries over decisions SQLite table, plus `python -m trading_harness.cli decisions list/show` CLI with rich Table + 7 rich Panels turning 12 Wave 0 RED stubs GREEN.**

## Performance

- **Duration:** 8 min
- **Started:** 2026-05-04T03:10:00Z
- **Completed:** 2026-05-04T03:18:00Z
- **Tasks:** 2
- **Files modified:** 5 (2 created implementation + 1 package marker + 2 replaced test stubs)

## Accomplishments

- QueryEngine implements `list_decisions()` with 4 optional filters (agent_id, symbol, from_dt, to_dt) and `get_decision()` by id — all using aiosqlite `?` parameterized placeholders (T-4-09)
- CLI exposes `decisions list` (rich Table with 6 columns) and `decisions show <id>` (7 labeled rich Panels per D-09: Market Snapshot → Indicators → Prompt sent to LLM → LLM Response → Signal → Risk Outcome → Fill)
- Security: ISO datetime validation via `datetime.fromisoformat()` in argparse `type=` causes SystemExit before any SQL on invalid input (T-4-02); NULL fill_outcome renders "None (HOLD or rejected)" without crash (Pitfall 5)
- All 12 Wave 0 RED stubs now GREEN; full test suite 228 passed, 0 failures

## Task Commits

Each task was committed atomically:

1. **Task 1: Implement QueryEngine with parameterized SQL queries** - `a7e76f6` (feat)
2. **Task 2: Implement CLI argparse entry point with cmd_list and cmd_show** - `260c145` (feat)

## Files Created/Modified

- `src/trading_harness/observability/query.py` — QueryEngine class with start/stop/list_decisions/get_decision
- `src/trading_harness/cli/__init__.py` — CLI package marker
- `src/trading_harness/cli/__main__.py` — build_parser, cmd_list (rich Table), cmd_show (7 rich Panels), main()
- `tests/observability/test_query_engine.py` — 8 GREEN tests (replaced Wave 0 RED stubs)
- `tests/cli/test_cli_decisions.py` — 8 GREEN tests (replaced Wave 0 RED stubs)

## Decisions Made

- Parameterized WHERE clause: clauses and params built as separate lists; f-string only assembles fixed `agent_id = ?` / `symbol = ?` / `ts >= ?` / `ts <= ?` fragments; user values never interpolated (T-4-09 compliance)
- `_validate_iso()` is the argparse `type=` function — raises `ArgumentTypeError` which argparse converts to SystemExit(2) before any downstream code runs (T-4-02 security)
- Snapshot key map from `snapshot.py` confirmed: `indicators` and `news` keys only, no `bars` key — market_snapshot_blob uses correct keys
- `if fill_str:` guards all `json.loads(fill_str)` calls — NULL fill_outcome (HOLD or rejected) renders safe placeholder

## Deviations from Plan

None - plan executed exactly as written. The `market_snapshot_blob` no-op ternary noted in the plan action was cleaned up as instructed (used clean dict construction).

## Issues Encountered

None. All tests passed on first run.

## Threat Surface Scan

No new network endpoints or auth paths. CLI is a local read-only tool. The two primary threat mitigations are implemented:

| Mitigation | Location | Verification |
|------------|----------|-------------|
| T-4-09: parameterized WHERE | QueryEngine.list_decisions | `grep "WHERE id = ?"` returns 1; `params.append(limit)` present |
| T-4-02: ISO datetime validation | `_validate_iso()` in __main__.py | `python -m trading_harness.cli decisions list --from not-a-date` exits 2 with argparse error |
| T-4-11: JSON parse guards | cmd_list and cmd_show | `try/except (json.JSONDecodeError, TypeError)` on every json.loads |

## User Setup Required

None - no external service configuration required. CLI reads from the existing `data/reasoning.db` path (configurable via `--db` or `AGENT__REASONING_DB`).

## Next Phase Readiness

- OBS-01 (queryable per-agent + time range) and OBS-02 (passive decision replay) fully satisfied
- CLI is immediately usable: `python -m trading_harness.cli decisions list --agent agent-001 --symbol BTC/USDT --limit 10`
- Phase 04-02 (Langfuse integration) can proceed independently — shares the observability package directory

## Self-Check: PASSED

Files exist:
- `src/trading_harness/observability/query.py` — FOUND
- `src/trading_harness/cli/__init__.py` — FOUND
- `src/trading_harness/cli/__main__.py` — FOUND
- `tests/observability/test_query_engine.py` — FOUND (8 tests GREEN)
- `tests/cli/test_cli_decisions.py` — FOUND (8 tests GREEN)

Commits:
- `a7e76f6` — FOUND (feat(04-03): implement QueryEngine with parameterized SQL queries)
- `260c145` — FOUND (feat(04-03): implement CLI decisions list/show subcommands with rich rendering)

Full test suite: 228 passed, 0 failures, 1 warning (unrelated websockets deprecation)

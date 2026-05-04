---
phase: 03-single-agent-loop-paper-trading
plan: "04"
subsystem: decision-logging
tags: [persistence, sqlite, aiosqlite, decision_log, tdd, wave2]
dependency_graph:
  requires:
    - "TradeSignal, FillEvent from trading_harness.core.events (03-01)"
    - "AgentSettings.reasoning_db from trading_harness.config.settings (03-01)"
    - "aiosqlite==0.22.1 installed in 03-01"
  provides:
    - "DecisionLogger from trading_harness.agents.logger"
    - "DecisionRow dataclass from trading_harness.agents.logger"
    - "_validate_db_path from trading_harness.agents.logger"
    - "decisions SQLite table schema with ts, symbol, agent_id, snapshot, prompt, llm_response, signal, risk_outcome, fill_outcome"
  affects:
    - "03-05 (AgentLoop): calls DecisionLogger.write(row) at end of each LangGraph cycle"
    - "Phase 4 Observability: queries decisions table built here"
tech_stack:
  added: []
  patterns:
    - "Persistent aiosqlite connection pattern (Pattern 6): open in start(), close in stop() — NOT per-row"
    - "PRAGMA journal_mode=WAL on connect (Pitfall 6) for concurrent read access in Phase 4"
    - "_validate_db_path() path traversal mitigation (T-03-12): rejects paths outside Path.cwd()"
    - "DecisionRow dataclass for typed row construction; JSON serialization via json.dumps + model_dump_json"
key_files:
  created:
    - "src/trading_harness/agents/logger.py"
  modified:
    - "tests/agents/test_decision_logger.py"
decisions:
  - "WAL mode enabled at connect — required for Phase 4 concurrent read access (Pitfall 6)"
  - "Persistent connection pattern: one connection per harness lifetime, not per-row (Pattern 6)"
  - "_validate_db_path uses Path.cwd() as project root sentinel — tests use monkeypatch.chdir(tmp_path) to exercise filesystem path tests"
  - "DecisionLogger is NOT a bus subscriber — called inline by AgentLoop (03-05 responsibility)"
  - ":memory: sentinel bypasses path validation for fast in-process unit tests"
metrics:
  duration: "~8 minutes"
  completed: "2026-05-03"
  tasks_completed: 1
  files_modified: 1
  files_created: 1
---

# Phase 03 Plan 04: DecisionLogger — Async SQLite Writer Summary

**One-liner:** Async SQLite writer with persistent aiosqlite connection, WAL mode, DecisionRow dataclass, and T-03-12 path traversal mitigation satisfying AGENT-04.

## Tasks Completed

| Task | Name | Commit | Result |
|------|------|--------|--------|
| 1 (RED) | Test: AGENT-04 failing tests for DecisionLogger | 35e9e65 | 9 tests, all FAIL — ImportError as expected |
| 1 (GREEN) | Implement: DecisionLogger + DecisionRow + path validation | b30fa88 | 9 tests green, 156 total passing |

## DecisionLogger API

```python
from trading_harness.agents.logger import DecisionLogger, DecisionRow

logger = DecisionLogger(db_path="data/reasoning.db")
await logger.start()   # opens connection, creates table, enables WAL

row = DecisionRow(
    ts=clock.now(),
    symbol="BTC/USDT",
    agent_id="agent-01",
    snapshot={"bars": [...], "news": [...]},
    prompt="...",
    llm_response="...",
    signal=trade_signal,
    risk_outcome="approved",   # or "rejected: per-trade cap"
    fill_outcome=fill_event,   # None for HOLD or rejected
)
await logger.write(row)
await logger.stop()    # idempotent
```

## decisions Table Schema

```sql
CREATE TABLE IF NOT EXISTS decisions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    agent_id     TEXT NOT NULL,
    snapshot     TEXT NOT NULL,
    prompt       TEXT NOT NULL,
    llm_response TEXT NOT NULL,
    signal       TEXT NOT NULL,
    risk_outcome TEXT NOT NULL,
    fill_outcome TEXT          -- NULL for HOLD or rejected
);
CREATE INDEX IF NOT EXISTS idx_decisions_ts ON decisions(ts);
CREATE INDEX IF NOT EXISTS idx_decisions_symbol ON decisions(symbol);
```

## Row Schema for 03-05 (AgentLoop)

Plan 03-05 constructs `DecisionRow` inline in the `execute_fill` graph node after getting the fill outcome. The full set of fields required:

| Field | Type | Source in AgentLoop |
|-------|------|---------------------|
| `ts` | `datetime` | `clock.now()` at cycle start |
| `symbol` | `str` | from `AgentState.symbol` |
| `agent_id` | `str` | from agent settings |
| `snapshot` | `dict` | `AgentState.snapshot_json` (deserialize JSON) |
| `prompt` | `str` | the rendered LLM prompt string |
| `llm_response` | `str` | raw LLM response JSON |
| `signal` | `TradeSignal` | from `AgentState.trade_signal` |
| `risk_outcome` | `str` | `"approved"` or `"rejected: <reason>"` |
| `fill_outcome` | `Optional[FillEvent]` | from `PaperBroker.fill()` or `None` |

## Security: Path Traversal Mitigation (T-03-12)

`_validate_db_path()` resolves the path and rejects anything outside `Path.cwd()`. This prevents `AGENT__REASONING_DB=/etc/passwd` from writing outside the project.

```python
from trading_harness.agents.logger import _validate_db_path
_validate_db_path("/etc/passwd")   # raises ValueError
_validate_db_path("data/reasoning.db")   # OK — relative, resolves inside project
```

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] test_start_creates_table_and_enables_wal used tmp_path outside project root**
- **Found during:** Task 1 GREEN phase
- **Issue:** pytest's `tmp_path` resolves to `/private/var/folders/...`, outside project root. `_validate_db_path` correctly rejected it, causing the test to fail with ValueError instead of testing WAL mode.
- **Fix:** Added `monkeypatch.chdir(tmp_path)` to the test so the db path is within the test's effective cwd. This preserves filesystem isolation while satisfying path validation.
- **Files modified:** `tests/agents/test_decision_logger.py`
- **Commit:** b30fa88

## Known Stubs

None — DecisionLogger is fully implemented. Plan 03-05 wires it into AgentLoop.

## Threat Surface Scan

No new network endpoints or auth paths introduced. The SQLite file at `data/reasoning.db` inherits filesystem permissions (T-03-13: accepted per threat register — local single-user process). WAL mode is the mitigation for T-03-14 contention.

Structlog logs only `db_path` string (T-03-15 compliance) — never row contents, signal data, or settings.

## Self-Check: PASSED

Files verified:
- `src/trading_harness/agents/logger.py` — contains DecisionLogger, DecisionRow, _validate_db_path, PRAGMA journal_mode=WAL
- `tests/agents/test_decision_logger.py` — 9 tests green

Commits verified:
- 35e9e65 (RED test), b30fa88 (GREEN implementation)
- Regression: 156 tests green (all non-Wave-0-stub tests)

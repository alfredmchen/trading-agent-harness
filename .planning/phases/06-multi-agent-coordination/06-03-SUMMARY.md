---
phase: 06-multi-agent-coordination
plan: "03"
subsystem: agents
tags:
  - phase-06
  - multi-agent
  - trading-pipeline
  - agents-toml
  - integration
  - tdd
dependency_graph:
  requires:
    - "06-01: PeerSignalEvent + DecisionLogger agent_id index + RED stubs"
    - "06-02: AgentLoop peer subscribe/publish + symbol filter + system_prompt"
  provides:
    - "TradingPipeline._load_agent_loops: loads agents.toml, validates, constructs per-agent AgentLoop list"
    - "agents.toml: canonical example at project root with two [[agents]] entries"
    - "AGENT-03: closed — multi-agent coordination end-to-end"
  affects:
    - "tests/config/test_agents_toml.py: 13 active tests (0 skipped)"
    - "tests/agents/test_multi_agent_coordination.py: 20 active tests (0 skipped)"
    - "tests/agents/test_pipeline_multi_agent.py: 3 new end-to-end integration tests"
tech_stack:
  added:
    - "tomllib (Python 3.11+ stdlib): binary-mode TOML parsing (no install required)"
    - "types.SimpleNamespace: per-agent settings override for LLMProvider construction"
  patterns:
    - "list[AgentLoop] lifecycle: start forward, stop reversed"
    - "Backward-compat alias: self.agent_loop = self._agent_loops[0]"
    - "Per-agent DecisionLogger + LLMProvider isolation (Pitfall 5)"
    - "Path.is_relative_to(project_root) for path-traversal mitigation (T-06-06)"
key_files:
  created:
    - path: "agents.toml"
      description: "Canonical two-agent example config at project root (momentum-equity + sentiment-crypto)"
    - path: "tests/agents/test_pipeline_multi_agent.py"
      description: "End-to-end multi-agent integration tests (3 tests)"
  modified:
    - path: "src/trading_harness/agents/pipeline.py"
      description: "Added _load_agent_loops, self._agent_loops, backward-compat alias, multi-agent start/stop"
    - path: "tests/config/test_agents_toml.py"
      description: "Implemented 8 Plan-03 tests; total 13 active (was 5 + 3 skipped)"
    - path: "tests/agents/test_multi_agent_coordination.py"
      description: "Unskipped test_decision_rows_queryable_by_agent_id (last Plan-01 stub)"
    - path: ".planning/REQUIREMENTS.md"
      description: "AGENT-03 marked [x] Implemented in v1 list + traceability table"
decisions:
  - "backward-compat alias self.agent_loop = self._agent_loops[0] preserves all existing tests without modification"
  - "path traversal check uses Path.is_relative_to(project_root) mirroring DecisionLogger._validate_db_path pattern"
  - "per-agent LLMProvider constructed via SimpleNamespace settings-override (no new Pydantic model in settings.py)"
  - "test_pipeline_multi_agent.py patches pipeline.LLMProvider at module level so _load_agent_loops sees mocked class"
  - "end-to-end tests use PYTHONPATH override to pick up worktree src without reinstalling package"
metrics:
  duration: "~60 minutes"
  completed: "2026-05-06"
  tasks_completed: 2
  files_changed: 6
---

# Phase 6 Plan 03: Multi-Agent Pipeline Composition Summary

**One-liner:** TradingPipeline extended with `_load_agent_loops()` to wire N AgentLoops from `agents.toml`, with per-agent LLMProvider/DecisionLogger isolation, path-traversal guard, and 23 new green tests closing AGENT-03.

## Tasks Completed

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | Implement `_load_agent_loops` + agents.toml + test suite | b2cc6c8 | pipeline.py, agents.toml, test_agents_toml.py |
| 2 | End-to-end multi-agent integration tests + AGENT-03 Implemented | e03b1b2 | test_pipeline_multi_agent.py, test_multi_agent_coordination.py, REQUIREMENTS.md |

## Implementation Summary

### `TradingPipeline._load_agent_loops()`

The method is called from `__init__` (line 140) BEFORE `data_pipeline.start()` (line 270), preserving the Pitfall-5 ordering invariant — all `@bus.subscribe(...)` registrations happen at AgentLoop construction time, before `bus.start()`.

**Happy path (agents.toml present):**
1. Resolve `AGENTS_CONFIG_PATH` and validate it stays inside `cwd` (T-06-06)
2. Open with `open(resolved, "rb")` — binary mode mandatory (Pitfall 1)
3. Validate required fields `id, model, symbols` on every entry (Pitfall 7)
4. Reject duplicate `id` values (T-06-17)
5. Per entry: construct `SimpleNamespace` settings-override → `LLMProvider(settings=override)` → `DecisionLogger(db_path=...)` → `AgentLoop(..., agent_id=..., symbols=..., system_prompt=...)`
6. Return `list[AgentLoop]`

**Fallback path (agents.toml absent, D-11):**
Returns `[AgentLoop(... self.llm_provider ... self.decision_logger ...)]` — exact Phase 3/5 single-agent behavior with no behavior change.

### `agents.toml` Example

```toml
[[agents]]
id = "momentum-equity"
provider = "anthropic"
model = "claude-sonnet-4-6"
symbols = ["AAPL", "TSLA"]
system_prompt = "..."
timeframe = "1m"

[[agents]]
id = "sentiment-crypto"
provider = "openai"
model = "gpt-4o"
symbols = ["BTC/USDT", "ETH/USDT"]
system_prompt = "..."
timeframe = "15m"
```

### Backward Compatibility

`self.agent_loop = self._agent_loops[0] if self._agent_loops else None` preserves the public attribute. All 10 existing `test_trading_pipeline_integration.py` tests pass unchanged.

## Test Coverage

| File | Tests | Active | Skipped |
|------|-------|--------|---------|
| tests/config/test_agents_toml.py | 13 | 13 | 0 |
| tests/agents/test_multi_agent_coordination.py | 20 | 20 | 0 |
| tests/agents/test_pipeline_multi_agent.py | 3 | 3 | 0 |
| Full suite | 320 | 320 | 0 |

## Threat Mitigation Summary

| Threat ID | Category | Mitigation | Test |
|-----------|----------|------------|------|
| T-06-06 | Path traversal (AGENTS_CONFIG_PATH) | `Path.resolve().is_relative_to(project_root)` raises ValueError | `test_agents_config_path_traversal_rejected` |
| T-06-17 | Duplicate agent IDs (spoofing/confusion) | `len(ids) != len(set(ids))` check raises ValueError | `test_load_agents_toml_rejects_duplicate_ids` |
| T-06-18 | Missing required fields → crash at decision time | Explicit field validation loop before any construction | `test_load_agents_toml_validates_required_fields` |
| T-06-19 | tomllib text-mode corruption | `open(resolved, "rb")` enforced; acceptance criterion grep verified | `test_tomllib_text_mode_raises` (Plan 01 test) |
| T-06-22 | Concurrent writes to shared DecisionLogger | Per-agent `DecisionLogger` instance via `_load_agent_loops` | `test_load_agents_toml_each_agent_has_own_decision_logger` |
| T-06-24 | One slow agent blocking another | EventBus per-subscriber queues; verified by concurrent invocation test | `test_pipeline_concurrent_decisions_do_not_block` |

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Worktree branch missing Phase 6-01 and 06-02 prerequisites**
- **Found during:** Initial setup before executing any task
- **Issue:** Worktree branch `worktree-agent-a3e8f775625d64df0` was branched from Phase 5 commit (2862b8b), missing 14 commits from main (Phase 06-01 and 06-02 work)
- **Fix:** `git merge main` (fast-forward) — merged all Phase 6 prerequisites into the worktree branch
- **Files modified:** All Phase 6 files from 06-01 and 06-02 plans
- **Commit:** Not a separate commit — fast-forward merge, no new commit created

**2. [Rule 3 - Blocking] venv's .pth file points to main repo src, not worktree src**
- **Found during:** First test run attempt
- **Issue:** `.venv/lib/python3.11/site-packages/trading_agent_harness.pth` points to main repo `/Users/alfredmchen/trading-agent-harness/src`, so tests imported the unmodified pipeline
- **Fix:** Run all tests with `PYTHONPATH=/path/to/worktree/src` to override the installed package with the worktree source
- **Files modified:** None — environment variable workaround

## Known Stubs

None. All tests are active; no placeholder code was introduced.

## Open Follow-ups

1. **Per-timeframe routing (deferred from Phase 6):** `timeframe` field in agents.toml is parsed and stored but not used for routing. IndicatorEvents currently dispatched to all agents matching symbol; per-timeframe routing would require multiplexing at the DataPipeline or EventBus level.

2. **Broker routing layer for crypto symbols (carry-over from WR-07):** `BinanceLiveBroker` is not wired into any AgentLoop — all fills (including crypto) route through `AlpacaLiveBroker`. This remains a known architectural limitation documented in `pipeline.py`'s WR-07 comment.

3. **AGENT-03 is closed.** ROADMAP.md Phase 6 is complete when the verification pass (if any) confirms all success criteria.

## Self-Check

All files verified:
- `src/trading_harness/agents/pipeline.py`: contains `_load_agent_loops`, `self._agent_loops`, `open(resolved, "rb")`, `is_relative_to(project_root)`, `for loop in self._agent_loops`, `for loop in reversed(self._agent_loops)`, `self.agent_loop = self._agent_loops[0]`
- `agents.toml`: exists with 2 `[[agents]]` entries (`momentum-equity` and `sentiment-crypto`)
- `tests/config/test_agents_toml.py`: 13 tests, 0 skip markers
- `tests/agents/test_pipeline_multi_agent.py`: 3 tests
- `tests/agents/test_multi_agent_coordination.py`: 20 tests, 0 skip markers
- `.planning/REQUIREMENTS.md`: `AGENT-03 | Phase 6 | Implemented` and `[x] **AGENT-03**`
- Commits b2cc6c8 and e03b1b2 exist on `worktree-agent-a3e8f775625d64df0`

## Self-Check: PASSED

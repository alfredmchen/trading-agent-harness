---
phase: 04-observability
plan: 02
subsystem: observability
tags: [langfuse, settings, agent-loop, tracing, tdd, wave-1]
dependency_graph:
  requires:
    - 04-01-PLAN.md (langfuse==4.5.1 installed, mock_env has LANGFUSE_TRACING_ENABLED=false)
  provides:
    - ObservabilitySettings sub-model in settings.py with 4 fields, env override via OBSERVABILITY__* vars
    - Settings.observability nested field wired via default_factory
    - AgentLoop._langfuse_active flag: initialized once in __init__, gated on enabled + both keys present
    - Langfuse CallbackHandler injected per cycle into graph.ainvoke via config=invoke_config
    - AgentLoop.stop() calls get_client().shutdown() to flush background queue
    - 5 new tests in tests/config/test_observability_settings.py
    - 5 new tests in tests/agents/test_agent_loop.py
  affects:
    - src/trading_harness/config/settings.py (ObservabilitySettings added)
    - src/trading_harness/agents/loop.py (Langfuse init, _decide injection, stop flush)
    - tests/agents/test_agent_loop.py (_make_settings extended, 5 tests added)
tech_stack:
  added: []
  patterns:
    - ObservabilitySettings(BaseSettings) sub-model following AgentSettings/RiskSettings pattern
    - Langfuse singleton init once in __init__ gated on enabled + both keys present
    - Fresh CallbackHandler() per cycle injected via config={"callbacks": [...]}
    - get_client().shutdown() in stop() for queue flush (Pitfall 2 mitigation)
    - _langfuse_active bool flag to branch between tracing and no-op code paths
key_files:
  created:
    - tests/config/test_observability_settings.py
  modified:
    - src/trading_harness/config/settings.py
    - src/trading_harness/agents/loop.py
    - tests/agents/test_agent_loop.py
decisions:
  - "Used module-level 'from langfuse import get_client' (not deferred inner import) to enable patch('trading_harness.agents.loop.get_client') in tests"
  - "_make_settings() extended with observability=SimpleNamespace(enabled=False, ...) so existing loop tests don't attempt Langfuse init"
  - "_langfuse_active flag gates all Langfuse code paths; set to False when disabled or keys absent — no SDK errors on missing credentials"
metrics:
  duration: 4 minutes
  completed: "2026-05-04T03:09:00Z"
  tasks_completed: 2
  tasks_total: 2
  files_created: 1
  files_modified: 3
---

# Phase 4 Plan 02: Langfuse Tracing Wiring — AgentLoop and Settings Summary

**One-liner:** JWT-style ObservabilitySettings sub-model with 4 env-override fields + Langfuse v3 CallbackHandler injected per cycle into graph.ainvoke via config=invoke_config, shutdown on stop, all gated by _langfuse_active flag; 10 new TDD tests pass.

## What Was Built

This plan wires Langfuse v3 tracing into the AgentLoop decision cycle with two changes:

**Task 1 — ObservabilitySettings:** A new `ObservabilitySettings(BaseSettings)` sub-model was added to `settings.py` with 4 fields (`langfuse_public_key`, `langfuse_secret_key`, `langfuse_host`, `enabled`). The `Settings` root class now has `observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)`, accepting env overrides via `OBSERVABILITY__*` using the existing `env_nested_delimiter="__"` pattern. Keys are `Optional[str]` with `default=None` per INFRA-04.

**Task 2 — AgentLoop Langfuse wiring:** Three additions to `loop.py`:
1. `__init__`: initializes Langfuse singleton once if `enabled=True` AND both keys are present; sets `self._langfuse_active` flag; logs only the host (T-4-04 compliant).
2. `_decide()`: creates `invoke_config = {"callbacks": [CallbackHandler()]}` when `_langfuse_active`; passes to `graph.ainvoke(initial_state, config=invoke_config)`. T-03-18 exception isolation block preserved verbatim.
3. `stop()`: calls `get_client().shutdown()` when `_langfuse_active` to flush the background queue before process exit (Pitfall 2 mitigation).

## Tasks Completed

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | Add ObservabilitySettings sub-model to settings.py | 0fd58bd | src/trading_harness/config/settings.py, tests/config/test_observability_settings.py |
| 2 | Wire Langfuse CallbackHandler injection into AgentLoop | f06ac96 | src/trading_harness/agents/loop.py, tests/agents/test_agent_loop.py |

## Verification Results

- `uv run pytest tests/config/test_observability_settings.py -x -q` — 5 tests pass
- `uv run pytest tests/config/ -x -q` — 22 tests pass (no regressions)
- `uv run pytest tests/agents/test_agent_loop.py -x -q` — 14 tests pass (9 existing + 5 new)
- `uv run pytest tests/ --ignore=tests/cli --ignore=tests/observability -x -q` — 222 tests pass (no regressions to Phase 1-3)
- `grep -c 'from langfuse.langchain import CallbackHandler' loop.py` returns 1
- `grep -c 'from langfuse.callback' loop.py` returns 0 (NEGATIVE assertion: v2 path absent)
- `grep -c 'config=invoke_config' loop.py` returns 1
- `grep -c 'get_client().shutdown()' loop.py` returns 1
- `grep -c '_langfuse_active' loop.py` returns 4
- `grep -c 'class ObservabilitySettings' settings.py` returns 1
- `grep -c 'observability: ObservabilitySettings' settings.py` returns 1
- T-4-04: `grep -E 'langfuse_(public_key|secret_key)' loop.py | grep -v 'Langfuse(' | grep -v 'settings\.'` returns empty — keys only appear in Langfuse() constructor, never in logger calls

## Deviations from Plan

### Auto-applied implementation adjustments (not deviations from intent)

**1. Module-level get_client import for test patchability**
- **Found during:** Task 2 test authoring
- **Issue:** Plan specified `from langfuse import get_client` inside `stop()` function body (deferred import). Patching at `trading_harness.agents.loop.get_client` requires the name to be bound in the module namespace.
- **Fix:** Moved `from langfuse import get_client` to module level, alongside `from langfuse.langchain import CallbackHandler`. Inner import in stop() removed. Functionally identical — no behavior change.
- **Files modified:** `src/trading_harness/agents/loop.py`

**2. _make_settings() extended with observability namespace**
- **Found during:** Task 2 implementation (Rule 1: existing tests would fail with AttributeError)
- **Issue:** All existing agent loop tests use `_make_settings()` which produces a SimpleNamespace without `observability` attribute. Adding `settings.observability.enabled` access in `AgentLoop.__init__` would crash all 9 existing tests.
- **Fix:** Extended `_make_settings()` to include `observability=SimpleNamespace(enabled=False, langfuse_public_key=None, langfuse_secret_key=None, langfuse_host="https://cloud.langfuse.com")`. `observability_enabled=False` default ensures existing tests don't attempt Langfuse SDK init.
- **Files modified:** `tests/agents/test_agent_loop.py`

## Known Stubs

None — all plan goals fully implemented. The pre-existing Wave 0 RED stubs in `tests/cli/` and `tests/observability/` (from Plan 01) remain failing as intended; they are not addressed by this plan.

## Threat Surface Scan

No new network endpoints or auth paths introduced beyond what the plan's threat model already covers.

T-4-04 (Information Disclosure): Verified — `logger.info("langfuse_initialized", host=...)` logs ONLY the host. Keys appear exclusively inside the `Langfuse(...)` constructor arguments. No new threat surface beyond documented threats.

T-4-06 (Spoofing / Tampering — v2 import path): Mitigated — `from langfuse.langchain import CallbackHandler` only. Negative assertion verified.

T-4-07 (Denial of Service — process exit drops traces): Mitigated — `get_client().shutdown()` in `stop()`. Test `test_stop_calls_langfuse_shutdown_when_enabled` verifies.

T-4-08 (Tampering — exception in graph.ainvoke): Mitigated — T-03-18 isolation block preserved verbatim.

## Self-Check: PASSED

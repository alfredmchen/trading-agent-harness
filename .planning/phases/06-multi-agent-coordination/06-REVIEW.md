---
phase: 06-multi-agent-coordination
reviewed: 2026-05-04T00:00:00Z
depth: standard
files_reviewed: 10
files_reviewed_list:
  - src/trading_harness/agents/graph.py
  - src/trading_harness/agents/loop.py
  - src/trading_harness/agents/pipeline.py
  - src/trading_harness/config/settings.py
  - src/trading_harness/core/events.py
  - src/trading_harness/agents/logger.py
  - agents.toml
  - tests/agents/test_multi_agent_coordination.py
  - tests/agents/test_pipeline_multi_agent.py
  - tests/config/test_agents_toml.py
findings:
  critical: 2
  warning: 4
  info: 3
  total: 9
status: issues_found
---

# Phase 06: Code Review Report

**Reviewed:** 2026-05-04T00:00:00Z
**Depth:** standard
**Files Reviewed:** 10
**Status:** issues_found

## Summary

Phase 6 implements multi-agent coordination: loading multiple `AgentLoop` instances from `agents.toml`, broadcasting `PeerSignalEvent` after each decision cycle, and injecting peer context into LLM prompts. The core architecture is sound. Several issues were found: two blockers (an unbounded peer signal buffer that has no capacity cap and a misleading env-var in tests that silently fails to disable observability), four warnings (the `llm_provider_override` parameter is ignored in the multi-agent path; `langfuse.langchain` is a top-level import that may fail at module load time; `_peer_signal_buffer` is a plain list with no thread/async-safety guard; and tests designated as "Plan 02 stubs to be skipped" are fully active without a `@pytest.mark.skip`), and three info items (dead variable in a test, magic `asyncio.sleep` timing in tests, and a misleading comment about `LANGFUSE_TRACING_ENABLED`).

---

## Critical Issues

### CR-01: `_peer_signal_buffer` is unbounded — no capacity cap

**File:** `src/trading_harness/agents/loop.py:84`

**Issue:** `_peer_signal_buffer` is a plain `list` with no maximum length. It grows without bound between `_decide()` calls. If an agent's symbol is halted (quality monitor) or if the agent processes a symbol much less frequently than peers broadcast signals, the buffer can grow indefinitely. The comment at line 169 claims "Pitfall 6 bounded buffer" but the implementation provides no bound — it only snapshots-and-clears at the start of each cycle. If a cycle is never triggered (no `IndicatorEvent` for this agent), the buffer accumulates all peer signals forever. In a two-agent setup with one halted agent, this is a memory leak.

**Fix:** Replace the plain list with a `deque(maxlen=N)` where N is a configurable limit (e.g., 100 or derived from `settings.agent.context_bars * number_of_peers`):

```python
# In __init__:
from collections import deque
PEER_BUFFER_MAX = 100  # or derive from settings

self._peer_signal_buffer: deque = deque(maxlen=PEER_BUFFER_MAX)
```

The `list(self._peer_signal_buffer)` snapshot in `_decide()` still works correctly with a `deque`. No other changes needed.

---

### CR-02: `LANGFUSE_TRACING_ENABLED` env var in conftest does not map to `Settings.observability.enabled`

**File:** `tests/conftest.py:57`

**Issue:** The comment at line 57 says "Disable Langfuse network calls in tests" and sets `LANGFUSE_TRACING_ENABLED=false`. However, `Settings.observability.enabled` is controlled by `OBSERVABILITY__ENABLED` (the `env_nested_delimiter="__"` convention in `settings.py:204`). The var `LANGFUSE_TRACING_ENABLED` is ignored by Pydantic-Settings entirely. The default for `observability.enabled` is `True` (`settings.py:148`).

In practice the integration tests in `test_pipeline_multi_agent.py` do not trigger Langfuse initialization because `langfuse_public_key` and `langfuse_secret_key` both default to `None`, and `loop.py:109` gates on all three conditions. However, the stated intent of the env var is wrong — if someone later adds Langfuse keys to `mock_env`, Langfuse initialization would fire unexpectedly in tests despite `LANGFUSE_TRACING_ENABLED=false` being set. The misleading var also means `settings.observability.enabled` is `True` in all integration tests, which is a correctness mismatch from documented intent.

**Fix:** Replace the non-functional env var with the correct one:

```python
# In tests/conftest.py, mock_env fixture:
monkeypatch.setenv("OBSERVABILITY__ENABLED", "false")  # was: LANGFUSE_TRACING_ENABLED
```

Also update or remove the comment in `settings.py:131` that documents the wrong env var.

---

## Warnings

### WR-01: `llm_provider_override` is silently ignored in the multi-agent path

**File:** `src/trading_harness/agents/pipeline.py:132,225`

**Issue:** `TradingPipeline.__init__` accepts `llm_provider_override` as a test-injection point (line 55). It is stored in `self.llm_provider` at line 132 and used in the single-agent fallback path (line 180). However, in the multi-agent path (`_load_agent_loops`, lines 214–242), each agent creates its own `LLMProvider(settings=agent_settings_override)` at line 225 — the `llm_provider_override` is never consulted. Any test that passes `llm_provider_override` expecting to intercept LLM calls in multi-agent mode will silently get real `LLMProvider` instances instead. This is a test-injection contract violation.

Tests in `test_agents_toml.py` (tests 6, 7, 8, 9, 10, 11, 12, 13) all pass `llm_provider_override=mock_llm` but use a `nonexistent_agents.toml` or exercise validation failures — none of them actually pass a valid toml and expect the override to be used. The `test_pipeline_multi_agent.py` correctly works around this by patching `trading_harness.agents.pipeline.LLMProvider` at the class level. But the mismatch means the parameter's contract is misleading for future callers.

**Fix:** Either propagate the override into `_load_agent_loops` or document clearly that the override only applies to single-agent fallback mode:

```python
def _load_agent_loops(self) -> list[AgentLoop]:
    ...
    # Multi-agent path
    for agent_cfg in agent_entries:
        # Respect llm_provider_override (test injection) if provided,
        # otherwise construct per-agent LLMProvider.
        if self._llm_provider_override is not None:
            per_agent_llm = self._llm_provider_override
        else:
            per_agent_llm = LLMProvider(settings=agent_settings_override)
```

---

### WR-02: Top-level `from langfuse.langchain import CallbackHandler` may fail at module load

**File:** `src/trading_harness/agents/loop.py:37`

**Issue:** `langfuse.langchain` is imported unconditionally at module-load time (line 37). In Langfuse 4.x, `langfuse.langchain` is a valid submodule, but if this import path changes across minor versions or is absent in a minimal install, `loop.py` fails to import entirely — breaking all agent functionality even for users who have `observability.enabled = False`. The `from langfuse import get_client` at line 36 has the same risk. The `from langfuse import Langfuse` at line 110 is correctly guarded by the observability condition and placed inside the `if` block — the top-level imports should follow the same pattern.

**Fix:** Lazy-import both `get_client` and `CallbackHandler` inside the blocks that use them:

```python
# In __init__, inside the `if settings.observability.enabled and ...` block:
from langfuse import Langfuse, get_client
from langfuse.langchain import CallbackHandler  # lazy — only needed when active

# In stop():
if self._langfuse_active:
    from langfuse import get_client
    get_client().shutdown()

# In _decide():
if self._langfuse_active:
    from langfuse.langchain import CallbackHandler
    invoke_config = {"callbacks": [CallbackHandler()]}
```

---

### WR-03: "Plan 02 stub" tests in `test_multi_agent_coordination.py` are not skipped

**File:** `tests/agents/test_multi_agent_coordination.py:246-259`

**Issue:** The docstring on lines 244-245 says "Plan 02 stubs (Tests 7-10) are skipped and will be unskipped in their respective plans." However, `test_peer_signal_received_by_other_agent_not_self` (line 246) and `test_two_agent_loops_run_independently` (line 263) have no `@pytest.mark.skip` decorator. With `asyncio_mode = "auto"` in pyproject.toml, these async tests will run. If `bus.start()` / proper teardown is not handled by the test, resource leaks or unexpected failures can occur. The comment also says "Tests 7-10" but the actual active tests in the file (tests 7+) are fully implemented with assertions — they are not stubs, they are complete. The mislabeling creates confusion about test status.

**Fix:** Either add `@pytest.mark.skip(reason="Plan 02 — activate in plan 02")` to the intended stub tests, or remove the misleading comment if the tests are intentionally active:

```python
@pytest.mark.skip(reason="Plan 02 stub — activate when unskipping")
async def test_peer_signal_received_by_other_agent_not_self(bus, sim_clock):
    ...
```

---

### WR-04: `_peer_signal_buffer` modified from within an async subscriber without coordination

**File:** `src/trading_harness/agents/loop.py:139,185-186`

**Issue:** `_peer_signal_buffer` is appended to at line 139 (inside the `@bus.subscribe(PeerSignalEvent)` async callback) and snapshotted+cleared at lines 185-186 (inside `_decide`, which is awaited from `_on_indicator`). Both paths execute in the same asyncio event loop, so there is no true data race. However, the pattern is fragile: if `_decide` is ever called directly (bypassing `_on_indicator`), or if the bus ever dispatches to multiple subscribers concurrently (e.g., via `asyncio.gather`), the list could be modified mid-iteration.

The clear at line 186 (`self._peer_signal_buffer.clear()`) after taking the snapshot is safe for a plain list in single-threaded asyncio. But if the bus implementation delivers events via `asyncio.gather` across all subscribers, a new `PeerSignalEvent` could be appended between the `list()` copy (line 185) and the `.clear()` (line 186), silently dropping that signal.

**Fix:** Use a thread-safe swap pattern:

```python
# Atomic swap instead of snapshot-then-clear:
peer_signals_snapshot, self._peer_signal_buffer = self._peer_signal_buffer, []
```

This replaces the two-step operation with a single assignment that cannot lose signals appended between the two steps.

---

## Info

### IN-01: Unused variable `model_b_invocations` in integration test

**File:** `tests/agents/test_pipeline_multi_agent.py:161`

**Issue:** `model_b_invocations = [msg for (model, msg) in invocations if model == "model-B"]` is assigned but never read. The subsequent assertions at lines 163-169 use `invocations` directly.

**Fix:** Remove the unused assignment:

```python
# Delete line 161:
# model_b_invocations = [msg for (model, msg) in invocations if model == "model-B"]
```

---

### IN-02: `asyncio.sleep`-based timing in integration tests is fragile

**File:** `tests/agents/test_pipeline_multi_agent.py:145,149,154,197,249`

**Issue:** Integration tests use `asyncio.sleep(0.3)`, `asyncio.sleep(0.4)`, and `asyncio.sleep(0.5)` to wait for agents to process events. These are wall-clock delays that can produce flaky results on slow CI machines or under load. The sleeps are particularly risky in `test_pipeline_two_agents_share_signals_end_to_end` where the test correctness depends on agent-equity processing its decision and broadcasting `PeerSignalEvent` before agent-crypto processes its indicator — a timing window enforced only by `sleep(0.3)` between the two `bus.publish` calls.

**Fix:** Replace timing-based synchronization with event-based coordination (e.g., poll `invocation_log` until expected count with a timeout, or use an `asyncio.Event` set after each LLM invoke):

```python
# Pattern: poll with timeout instead of fixed sleep
async def wait_for(condition, timeout=2.0, interval=0.05):
    deadline = asyncio.get_event_loop().time() + timeout
    while not condition():
        if asyncio.get_event_loop().time() > deadline:
            raise TimeoutError("Condition not met within timeout")
        await asyncio.sleep(interval)

await wait_for(lambda: len(invocations) >= 2)
```

---

### IN-03: `LANGFUSE_TRACING_ENABLED` comment in `ObservabilitySettings` documents the wrong env var

**File:** `src/trading_harness/config/settings.py:131`

**Issue:** The docstring comment says `Disable in tests via LANGFUSE_TRACING_ENABLED=false (set in tests/conftest.py mock_env)`. The correct env var is `OBSERVABILITY__ENABLED=false`. This is a documentation error that would lead a developer to set the wrong env var when writing new tests (as the conftest already does — see CR-02).

**Fix:** Update the docstring to use the correct env var:

```python
# Change line 131 from:
#   Disable in tests via LANGFUSE_TRACING_ENABLED=false (set in tests/conftest.py mock_env).
# To:
#   Disable in tests via OBSERVABILITY__ENABLED=false (set in tests/conftest.py mock_env).
```

---

_Reviewed: 2026-05-04T00:00:00Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_

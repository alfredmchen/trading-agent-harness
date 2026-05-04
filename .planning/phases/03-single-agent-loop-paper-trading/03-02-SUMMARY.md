---
phase: 03-single-agent-loop-paper-trading
plan: "02"
subsystem: llm-provider-abstraction
tags: [llm, provider, langchain, abstraction, tdd, agent, wave2]
dependency_graph:
  requires:
    - "TradeSignal from trading_harness.core.events (03-01)"
    - "AgentSettings from trading_harness.config.settings (03-01)"
    - "langchain, langchain-anthropic, langchain-openai (installed in 03-01)"
  provides:
    - "LLMProvider class — provider-agnostic LLM interface"
    - "LLMOutputError exception — wraps ValidationError from structured output"
    - "trading_harness.agents package re-exports LLMProvider, LLMOutputError"
  affects:
    - "03-05 (AgentLoop + LangGraph): injects LLMProvider as dependency"
    - "03-06 (integration test): uses LLMProvider with mocked init_chat_model"
tech_stack:
  added: []
  patterns:
    - "init_chat_model + with_structured_output(TradeSignal) for provider abstraction (D-06, D-07)"
    - "ValidationError caught at invoke() boundary and wrapped in LLMOutputError (D-08, Pitfall 2)"
    - "Defensive isinstance(result, TradeSignal) check after ainvoke()"
    - "INFRA-04: no api_key fields in LLMProvider or AgentSettings; keys loaded by provider plugins from env"
key_files:
  created:
    - "src/trading_harness/agents/llm_provider.py"
  modified:
    - "src/trading_harness/agents/__init__.py"
    - "tests/agents/test_provider_abstraction.py"
decisions:
  - "LLMProvider constructor calls init_chat_model + with_structured_output at construction time — not deferred to invoke(). Fail-fast on import errors (Pitfall 7 already mitigated by 03-01 installing both provider packages)"
  - "LLMOutputError raised for both ValidationError AND wrong return type — both are incorrect LLM behavior needing upper-layer handling"
  - "API key mention in docstring (ANTHROPIC_API_KEY / OPENAI_API_KEY) is correct documentation of INFRA-04 compliance — not a security issue"
metrics:
  duration: "~5 minutes"
  completed: "2026-05-04"
  tasks_completed: 1
  files_modified: 2
  files_created: 1
---

# Phase 03 Plan 02: LLMProvider — Provider Abstraction (AGENT-01) Summary

**One-liner:** LLMProvider wraps LangChain's `init_chat_model` + `with_structured_output(TradeSignal)` so that swapping Claude for GPT-4o requires only changing `AGENT__LLM_PROVIDER` + `AGENT__LLM_MODEL` env vars — zero code changes (D-06).

## Tasks Completed

| Task | Name | Commit | Result |
|------|------|--------|--------|
| 1 (RED) | Failing tests for LLMProvider AGENT-01 | 551cba1 | 8 tests, all FAIL as expected (ImportError) |
| 1 (GREEN) | Implement LLMProvider + update __init__.py | df36cde | 8 tests green |

## LLMProvider API

```python
from trading_harness.agents import LLMProvider, LLMOutputError

# Construct (no network call)
provider = LLMProvider(settings.agent)   # settings: AgentSettings

# Call
signal: TradeSignal = await provider.invoke([
    {"role": "system", "content": "..."},
    {"role": "user", "content": snapshot_json},
])
```

### Constructor behavior

- `init_chat_model(model=settings.llm_model, model_provider=settings.llm_provider, temperature=0)` is called immediately.
- `.with_structured_output(TradeSignal)` chains onto the returned model.
- No network calls are made at construction time.

### invoke() behavior

- Calls `await self._structured_llm.ainvoke(messages)`.
- Returns a `TradeSignal` Pydantic instance.
- Raises `LLMOutputError` if `ValidationError` is raised by structured output (D-08, Pitfall 2).
- Raises `LLMOutputError` if the return value is not a `TradeSignal` (defensive check).

## How Downstream Plans Should Inject LLMProvider

Plan 03-05 (AgentLoop + LangGraph) should receive `LLMProvider` as a constructor dependency:

```python
class AgentLoop:
    def __init__(self, ..., llm_provider: LLMProvider, ...):
        self._llm_provider = llm_provider
    
    async def _decide(self, symbol: str) -> None:
        messages = self._build_messages(symbol)
        try:
            signal = await self._llm_provider.invoke(messages)
        except LLMOutputError as exc:
            logger.warning("llm_output_error", symbol=symbol, error=str(exc))
            return  # skip this decision cycle
```

Never construct `LLMProvider` inside `AgentLoop` — construct it at startup and inject. This keeps `AgentLoop` testable without real LLM calls.

## Provider Swap (AGENT-01, D-06)

```bash
# Switch to OpenAI — no code changes needed
AGENT__LLM_PROVIDER=openai
AGENT__LLM_MODEL=gpt-4o
```

```bash
# Switch back to Anthropic
AGENT__LLM_PROVIDER=anthropic
AGENT__LLM_MODEL=claude-sonnet-4-6
```

Both providers use identical `LLMProvider` constructor and `invoke()` call sites. The test `test_swap_requires_no_code_change` verifies this property.

## Security Notes (T-03-04, T-03-05)

- **T-03-04 (Information Disclosure):** `_settings` is never logged. Structlog calls use keyword args only. `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` are never in source — they are loaded by provider plugins from env.
- **T-03-05 (Tampering):** `ValidationError` is caught and raised as `LLMOutputError`. `isinstance(result, TradeSignal)` defensive check added. Both paths raise `LLMOutputError` for caller handling.

## Deviations from Plan

### Minor: init_chat_model appears 3 times in source (not 2)

- **Found during:** Acceptance criteria check
- **Issue:** Plan acceptance criteria stated `grep -c 'init_chat_model' ... returns 2 (import + call)`. Actual count is 3 because the module docstring also mentions it.
- **Fix:** No fix needed — the docstring mention is correct documentation. The import and the function call are both present as required.
- **Impact:** Zero functional impact. The docstring is accurate and follows the project documentation standard.

## Known Stubs

None — this plan fully implements the `LLMProvider` class. No stubs remain.

## Threat Surface Scan

No new network endpoints or auth paths introduced. `LLMProvider` wraps an async LLM call but does not expose any new API surface. The `LLMOutputError` exception is raised within the harness boundary and does not reach external systems.

## Self-Check: PASSED

Files verified:
- `src/trading_harness/agents/llm_provider.py` — contains `LLMProvider`, `LLMOutputError`, `init_chat_model` import and call, `with_structured_output(TradeSignal)`, no `AgentExecutor`
- `src/trading_harness/agents/__init__.py` — re-exports `LLMProvider`, `LLMOutputError`
- `tests/agents/test_provider_abstraction.py` — 8 tests, all green

Commits verified:
- 551cba1 (RED phase — failing tests), df36cde (GREEN phase — implementation)
- Full regression suite: 155 tests green (excluding 4 Wave 0 stubs for 03-03 through 03-06)

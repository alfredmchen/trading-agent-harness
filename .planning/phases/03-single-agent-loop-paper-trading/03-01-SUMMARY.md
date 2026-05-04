---
phase: 03-single-agent-loop-paper-trading
plan: "01"
subsystem: core-events-settings-dependencies
tags: [events, settings, langgraph, langchain, wave0, tdd]
dependency_graph:
  requires: []
  provides:
    - "TradeSignal, FillEvent from trading_harness.core.events"
    - "SystemEventKind.RISK_VIOLATION from trading_harness.core.events"
    - "AgentSettings from trading_harness.config.settings"
    - "RiskSettings.max_position_pct, max_trade_size, daily_loss_pct"
    - "langgraph, langchain, langchain-anthropic, langchain-openai, anthropic, openai, aiosqlite"
    - "Wave 0 failing stubs for AGENT-01, AGENT-02, AGENT-04, RISK-01, RISK-02"
  affects:
    - "All Phase 3 plans (03-02 through 03-06) unblocked by canonical types + deps"
tech_stack:
  added:
    - "langgraph==1.1.10"
    - "langchain==1.2.17"
    - "langchain-anthropic==1.4.3"
    - "langchain-openai==1.2.1"
    - "anthropic==0.97.0"
    - "openai==2.33.0"
    - "aiosqlite==0.22.1"
  patterns:
    - "Frozen Pydantic Event model (TradeSignal, FillEvent extend Event base)"
    - "Literal type annotation for direction fields (BUY/SELL/HOLD)"
    - "BaseSettings nested sub-model (AgentSettings alongside RiskSettings, IndicatorSettings)"
    - "INFRA-04: API keys env-only, no api_key fields in AgentSettings"
key_files:
  created:
    - "tests/core/test_events_phase3.py"
    - "tests/config/test_agent_settings.py"
    - "tests/agents/__init__.py"
    - "tests/agents/test_provider_abstraction.py"
    - "tests/agents/test_agent_loop.py"
    - "tests/agents/test_decision_logger.py"
    - "tests/risk/__init__.py"
    - "tests/risk/test_engine.py"
    - "tests/execution/__init__.py"
    - "tests/execution/test_paper_broker.py"
  modified:
    - "src/trading_harness/core/events.py"
    - "src/trading_harness/config/settings.py"
    - ".env.example"
    - "pyproject.toml"
    - "uv.lock"
    - "tests/conftest.py"
decisions:
  - "TradeSignal coexists with SignalEvent — bus routes by Python type, no conflict (A3)"
  - "INFRA-04: AgentSettings has no api_key fields; ANTHROPIC_API_KEY/OPENAI_API_KEY loaded by provider plugins from env"
  - "Wave 0 stubs reference modules that don't exist yet — intentionally failing with ImportError"
metrics:
  duration: "~6 minutes"
  completed: "2026-05-04"
  tasks_completed: 3
  files_modified: 6
  files_created: 10
---

# Phase 03 Plan 01: Phase 3 Foundations (Events, Settings, Dependencies) Summary

**One-liner:** Extended events.py with frozen Pydantic TradeSignal/FillEvent/RISK_VIOLATION, extended settings.py with AgentSettings (INFRA-04 compliant) and new RiskSettings fields, installed 7 LangGraph/LangChain/aiosqlite deps, and created 5 Wave 0 failing stubs.

## Tasks Completed

| Task | Name | Commit | Result |
|------|------|--------|--------|
| 1 (RED) | Test: TradeSignal, FillEvent, RISK_VIOLATION | 24cdf0b | 1 test file, 20 tests, all FAIL as expected |
| 1 (GREEN) | Implement: extend events.py | 8744546 | 20 tests green |
| 2 (RED) | Test: AgentSettings + extended RiskSettings | 58a63ee | 1 test file, 17 tests, all FAIL as expected |
| 2 (GREEN) | Implement: extend settings.py + .env.example | b7797c7 | 17 tests green |
| 3 | Install deps + Wave 0 stubs + conftest extension | f1e25d6 | 7 deps installed, 5 stubs failing, conftest extended |

## Events Added (Task 1)

### TradeSignal

```python
class TradeSignal(Event):
    event_type: EventType = EventType.SIGNAL
    symbol: str = Field(..., min_length=1)
    direction: Literal["BUY", "SELL", "HOLD"]
    size: float = Field(..., ge=0.0, le=1.0)
    rationale: str = Field(..., min_length=1)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    agent_id: str = Field(..., min_length=1)
```

### FillEvent

```python
class FillEvent(Event):
    event_type: EventType = EventType.ORDER
    symbol: str = Field(..., min_length=1)
    direction: Literal["BUY", "SELL"]
    quantity: float = Field(..., gt=0)
    fill_price: float = Field(..., gt=0)
```

### SystemEventKind.RISK_VIOLATION

```python
RISK_VIOLATION = "risk_violation"
```

## AgentSettings Schema (Task 2)

```python
class AgentSettings(BaseSettings):
    llm_provider: str = "anthropic"          # AGENT__LLM_PROVIDER
    llm_model: str = "claude-sonnet-4-6"     # AGENT__LLM_MODEL
    context_bars: int = 3                    # AGENT__CONTEXT_BARS (gt=0)
    reasoning_db: str = "data/reasoning.db"  # AGENT__REASONING_DB
```

No `api_key` fields — INFRA-04 compliance: `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` loaded directly from env by provider plugins.

## RiskSettings Extensions (Task 2)

```python
max_position_pct: float = 0.20    # RISK__MAX_POSITION_PCT (gt=0, le=1)
max_trade_size: float = 0.25      # RISK__MAX_TRADE_SIZE (gt=0, le=1)
daily_loss_pct: float = 0.10      # RISK__DAILY_LOSS_PCT (gt=0, le=1)
```

## Dependencies Installed (Task 3)

| Package | Version | Purpose |
|---------|---------|---------|
| langgraph | 1.1.10 | Agent graph orchestration |
| langchain | 1.2.17 | init_chat_model, with_structured_output |
| langchain-anthropic | 1.4.3 | Anthropic provider plugin |
| langchain-openai | 1.2.1 | OpenAI provider plugin |
| anthropic | 0.97.0 | Direct Anthropic SDK |
| openai | 2.33.0 | Direct OpenAI SDK |
| aiosqlite | 0.22.1 | Async SQLite for decision logging |

## Wave 0 Stub Locations

| Requirement | File | Status |
|-------------|------|--------|
| AGENT-01 | tests/agents/test_provider_abstraction.py | Failing — ImportError (trading_harness.agents.llm_provider) |
| AGENT-02 | tests/agents/test_agent_loop.py | Failing — ImportError (trading_harness.agents.loop) |
| AGENT-04 | tests/agents/test_decision_logger.py | Failing — ImportError (trading_harness.agents.logger) |
| RISK-01 | tests/risk/test_engine.py | Failing — ImportError (trading_harness.risk.engine) |
| RISK-02 | tests/execution/test_paper_broker.py | Failing — ImportError (trading_harness.execution.paper_broker) |

## Deviations from Plan

None — plan executed exactly as written.

## Known Stubs

The Wave 0 stubs in tests/agents/, tests/risk/, and tests/execution/ are intentionally failing. They reference modules that do not exist yet (pending plans 03-02 through 03-06). This is by design.

## Threat Surface Scan

No new network endpoints or auth paths introduced. The `.env.example` additions (ANTHROPIC_API_KEY, OPENAI_API_KEY) document where secrets belong but contain no values. INFRA-04 compliance maintained throughout — AgentSettings has no api_key fields.

## Self-Check: PASSED

Files verified:
- `src/trading_harness/core/events.py` — contains TradeSignal, FillEvent, RISK_VIOLATION
- `src/trading_harness/config/settings.py` — contains AgentSettings, extended RiskSettings
- `.env.example` — contains AGENT__ and RISK__ commented examples
- `tests/core/test_events_phase3.py` — 20 tests green
- `tests/config/test_agent_settings.py` — 17 tests green
- `tests/agents/__init__.py`, `tests/risk/__init__.py`, `tests/execution/__init__.py` — created
- 5 Wave 0 stubs — failing with ImportError as expected

Commits verified:
- 24cdf0b (RED test task 1), 8744546 (GREEN task 1), 58a63ee (RED test task 2), b7797c7 (GREEN task 2), f1e25d6 (task 3)
- Phase 1-2 regression: 147 tests green (excluding Wave 0 stubs)

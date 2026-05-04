---
phase: 03
slug: single-agent-loop-paper-trading
status: draft
nyquist_compliant: false
wave_0_complete: false
created: 2026-05-03
---

# Phase 03 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.0.3 + pytest-asyncio 1.3.0 |
| **Config file** | `pyproject.toml` (`asyncio_mode = "auto"` already set) |
| **Quick run command** | `uv run pytest tests/agents/ tests/risk/ tests/execution/ -x -q` |
| **Full suite command** | `uv run pytest -x -q` |
| **Estimated runtime** | ~20 seconds |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest tests/agents/ tests/risk/ tests/execution/ -x -q`
- **After every plan wave:** Run `uv run pytest -x -q`
- **Before `/gsd-verify-work`:** Full suite must be green
- **Max feedback latency:** ~20 seconds

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 03-01-01 | 01 | 0 | AGENT-01 | — | N/A | unit | `uv run pytest tests/agents/test_provider_abstraction.py -x` | ❌ Wave 0 | ⬜ pending |
| 03-01-02 | 01 | 0 | AGENT-02 | — | N/A | integration | `uv run pytest tests/agents/test_agent_loop.py -x` | ❌ Wave 0 | ⬜ pending |
| 03-01-03 | 01 | 0 | AGENT-04 | — | N/A | integration | `uv run pytest tests/agents/test_decision_logger.py -x` | ❌ Wave 0 | ⬜ pending |
| 03-01-04 | 01 | 0 | RISK-01 | T-03-01 | RiskViolationError does not leak portfolio state to logs | unit | `uv run pytest tests/risk/test_engine.py -x` | ❌ Wave 0 | ⬜ pending |
| 03-01-05 | 01 | 0 | RISK-02 | — | N/A | unit | `uv run pytest tests/execution/test_paper_broker.py -x` | ❌ Wave 0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/agents/__init__.py` — test package
- [ ] `tests/agents/test_provider_abstraction.py` — AGENT-01 stubs
- [ ] `tests/agents/test_agent_loop.py` — AGENT-02 stubs
- [ ] `tests/agents/test_decision_logger.py` — AGENT-04 stubs
- [ ] `tests/risk/__init__.py` — test package
- [ ] `tests/risk/test_engine.py` — RISK-01 stubs
- [ ] `tests/execution/__init__.py` — test package
- [ ] `tests/execution/test_paper_broker.py` — RISK-02 stubs
- [ ] `tests/conftest.py` — extend `mock_env` with `AGENT__LLM_PROVIDER`, `AGENT__LLM_MODEL`, `AGENT__CONTEXT_BARS` env vars
- [ ] `uv add langgraph==1.1.10 langchain==1.2.17 langchain-anthropic==1.4.3 langchain-openai==1.2.1 anthropic==0.97.0 openai==2.33.0 aiosqlite==0.22.1`

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Live LLM call produces valid TradeSignal | AGENT-02 | Requires real API key + network | Set ANTHROPIC_API_KEY in .env, run AgentLoop with StubNewsAdapter and BinanceAdapter in test mode, observe TradeSignal in logs |
| Provider swap Claude → GPT-4o | AGENT-01 | Requires both API keys | Change AGENT__LLM_PROVIDER=openai, AGENT__LLM_MODEL=gpt-4o, run one decision cycle, confirm signal produced |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 20s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending

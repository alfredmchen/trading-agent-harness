---
phase: 4
slug: observability
status: draft
nyquist_compliant: false
wave_0_complete: false
created: 2026-05-03
---

# Phase 4 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 7.x (existing — see pyproject.toml) |
| **Config file** | `pyproject.toml` ([tool.pytest.ini_options]) |
| **Quick run command** | `uv run pytest tests/observability/ -x -q` |
| **Full suite command** | `uv run pytest -x -q` |
| **Estimated runtime** | ~10 seconds |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest tests/observability/ -x -q`
- **After every plan wave:** Run `uv run pytest -x -q`
- **Before `/gsd-verify-work`:** Full suite must be green
- **Max feedback latency:** 15 seconds

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 4-01-01 | 01 | 0 | OBS-01..03 | — | N/A | unit | `uv run pytest tests/observability/ -x -q` | ❌ W0 | ⬜ pending |
| 4-XX-01 | XX | 1 | OBS-01 | T-4-01 | Langfuse keys absent from source code | unit | `uv run pytest tests/observability/test_langfuse.py -x -q` | ❌ W0 | ⬜ pending |
| 4-XX-02 | XX | 1 | OBS-02 | — | N/A | unit | `uv run pytest tests/observability/test_cli.py -x -q` | ❌ W0 | ⬜ pending |
| 4-XX-03 | XX | 1 | OBS-03 | — | N/A | unit | `uv run pytest tests/observability/test_cli.py::test_langfuse_cost -x -q` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/observability/__init__.py` — test package init
- [ ] `tests/observability/conftest.py` — shared fixtures (mock_env with LANGFUSE_TRACING_ENABLED=false, in-memory SQLite with seeded DecisionRow rows)
- [ ] `tests/observability/test_langfuse.py` — stubs for OBS-01 (CallbackHandler injection, trace capture)
- [ ] `tests/observability/test_cli.py` — stubs for OBS-02 (list/show subcommands) and OBS-03 (cost query)
- [ ] `uv add langfuse==4.5.1 rich>=13.0.0` — install new dependencies

*Wave 0 installs dependencies and creates test scaffolding before any feature code is written.*

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Langfuse Cloud traces appear in web UI after a decision cycle | OBS-01 | Requires live LANGFUSE_PUBLIC_KEY/SECRET_KEY and network | Set real keys in .env, run one full decision cycle, check cloud.langfuse.com for trace |
| LLM cost estimate is nonzero and updates after each run | OBS-03 | Requires live Langfuse Cloud pricing config for claude-sonnet-4-6 | Run decision cycle with real keys, query Langfuse UI for token usage > 0 |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 15s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending

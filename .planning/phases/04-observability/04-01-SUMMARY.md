---
phase: 04-observability
plan: 01
subsystem: observability
tags: [langfuse, rich, test-scaffolding, wave-0, dependencies]
dependency_graph:
  requires: []
  provides:
    - langfuse==4.5.1 installed in venv
    - rich>=13.0.0 installed in venv
    - LANGFUSE_TRACING_ENABLED=false in mock_env fixture
    - tests/observability/ RED test package
    - tests/cli/ RED test package
  affects:
    - tests/conftest.py (mock_env extended)
    - pyproject.toml (two new deps)
    - .env.example (Phase 4 section)
tech_stack:
  added:
    - langfuse==4.5.1 (Langfuse SDK for observability tracing)
    - rich==15.0.0 (installed, satisfies rich>=13.0.0 floor pin)
  patterns:
    - LANGFUSE_TRACING_ENABLED=false to disable SDK network in tests
    - NotImplementedError stub pattern for Wave 0 RED tests
key_files:
  created:
    - tests/observability/__init__.py
    - tests/observability/test_query_engine.py
    - tests/cli/__init__.py
    - tests/cli/test_cli_decisions.py
  modified:
    - pyproject.toml
    - .env.example
    - tests/conftest.py
    - uv.lock
decisions:
  - "langfuse pinned at ==4.5.1 per D-02 research; rich floor-pinned at >=13.0.0 (major-version-stable)"
  - "LANGFUSE_TRACING_ENABLED=false added to mock_env to gate SDK network calls in all tests (Pitfall 3)"
  - "Wave 0 stubs use NotImplementedError rather than pytest.skip to enforce RED state — skips would hide missing implementation"
metrics:
  duration: 2 minutes
  completed: "2026-05-04T03:04:30Z"
  tasks_completed: 2
  tasks_total: 2
  files_created: 4
  files_modified: 4
---

# Phase 4 Plan 01: Wave 0 Foundation — Dependencies and Test Scaffolding Summary

**One-liner:** Wave 0 foundation — langfuse==4.5.1 + rich pinned in pyproject.toml, Phase 4 env vars documented in .env.example, mock_env extended with LANGFUSE_TRACING_ENABLED=false, 12 failing RED test stubs in tests/observability/ and tests/cli/ targeting Wave 1 QueryEngine and CLI subcommand implementations.

## What Was Built

This plan establishes the foundation for Phase 4 observability work. It installs two new production dependencies, documents required env vars, extends the shared test fixture to prevent Langfuse SDK network calls during testing, and creates two new test packages with failing stubs that define the target surface for Wave 1 implementation plans (04-02 and 04-03).

## Tasks Completed

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | Install langfuse and rich, document Phase 4 env vars | ccd022c | pyproject.toml, .env.example, uv.lock |
| 2 | Extend mock_env fixture and create Wave 0 failing test scaffolding | b774dd1 | tests/conftest.py, tests/observability/__init__.py, tests/observability/test_query_engine.py, tests/cli/__init__.py, tests/cli/test_cli_decisions.py |

## Verification Results

- `uv pip list | grep -E '^langfuse '` shows `langfuse 4.5.1`
- `uv pip list | grep -E '^rich '` shows `rich 15.0.0`
- `python -c "from langfuse.langchain import CallbackHandler"` exits 0
- `python -c "from rich.table import Table; from rich.panel import Panel; from rich.console import Console"` exits 0
- `uv run pytest tests/observability/ tests/cli/ --collect-only -q` collects 12 test items
- `uv run pytest tests/ --ignore=tests/observability --ignore=tests/cli -x -q` passes 212 tests (no regressions)
- New stubs correctly fail (RED state) — `ModuleNotFoundError: No module named 'trading_harness.observability.query'`

## Deviations from Plan

None - plan executed exactly as written.

## Known Stubs

The following stubs are intentional Wave 0 RED-state scaffolding (not implementation gaps):

| File | Pattern | Reason |
|------|---------|--------|
| tests/observability/test_query_engine.py | `raise NotImplementedError(...)` (5 tests) | Wave 1 Plan 03 will implement QueryEngine |
| tests/cli/test_cli_decisions.py | `raise NotImplementedError(...)` (5 tests) | Wave 1 Plan 03 will implement CLI subcommands |

The 2 sanity import tests (`test_query_engine_imports`, `test_cli_module_importable`) will also fail until Wave 1 creates the modules — this is expected RED state.

## Threat Surface Scan

No new network endpoints, auth paths, file access patterns, or schema changes introduced. Only test scaffolding and dev-dependency additions.

T-4-01 (placeholder keys in .env.example): confirmed — LANGFUSE_PUBLIC_KEY=pk-lf-... and LANGFUSE_SECRET_KEY=sk-lf-... use placeholder prefix only, no real key shape.

T-4-02 (test runtime isolation): mock_env fixture sets LANGFUSE_TRACING_ENABLED=false — Langfuse SDK is a no-op in all tests.

T-4-03 (dependency pin): langfuse==4.5.1 exact pin in pyproject.toml and uv.lock.

## Self-Check: PASSED

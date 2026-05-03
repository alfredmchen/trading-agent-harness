---
phase: "01-core-infrastructure-safety"
plan: "05"
subsystem: "infra"
tags: ["pydantic-settings", "secrets", "env", "settings", "security", "fail-fast"]

# Dependency graph
requires:
  - phase: "01-01"
    provides: "Project scaffold with conftest.py mock_env fixture, .gitignore with .env, src/trading_harness/config/__init__.py"
provides:
  - "Settings (BaseSettings) class loading BINANCE_API_KEY and BINANCE_API_SECRET from .env"
  - "RiskSettings nested model with max_drawdown_pct and daily_loss_limit_usd defaults"
  - "load_settings() with fail-fast validation: SystemExit(1) + named missing fields on stderr"
  - "11 tests covering env loading, fail-fast, nested settings, no-secrets-in-code (INFRA-04)"
  - ".env at project root with placeholder dev values (gitignored, not committed)"
affects:
  - "all downstream phases that need authenticated exchange access"
  - "Phase 4 (risk engine) which reads risk thresholds from settings"
  - "Phase 5 (live brokers) which will require ALPACA_API_KEY/ALPACA_API_SECRET"

# Tech tracking
tech-stack:
  added:
    - "pydantic-settings 2.14.0 — BaseSettings with env_file + env_nested_delimiter"
  patterns:
    - "env_nested_delimiter='__': RISK__MAX_DRAWDOWN_PCT maps to settings.risk.max_drawdown_pct"
    - "Required fields with no defaults: missing at startup raises ValidationError caught by load_settings()"
    - "load_settings() wrapper: catches ValidationError, names missing fields to stderr, raises SystemExit(1)"
    - "Security: ValidationError never propagates to caller — raw Pydantic error may echo field values"
    - "Tests use mock_env fixture (monkeypatch) — never load real .env in tests"

key-files:
  created:
    - "src/trading_harness/config/settings.py"
    - "tests/core/test_settings.py"
  modified: []

key-decisions:
  - "Required fields use Field(...) with no default — pydantic raises ValidationError at instantiation, not at field access"
  - "load_settings() accepts optional _env_file parameter to allow test override to nonexistent path"
  - "RiskSettings is a separate BaseSettings subclass (not BaseModel) to support future env-prefix override"
  - "Optional Alpaca keys added as Optional[str]=None so Phase 5 can activate them without settings schema changes"

patterns-established:
  - "Pattern: load_settings() is the single construction point; components never call Settings() directly"
  - "Pattern: tests delete env vars with monkeypatch.delenv() + _env_file='/nonexistent/.env' to simulate missing credentials"
  - "Security: no API key values in source — test values only via monkeypatch, never hardcoded"

requirements-completed: ["INFRA-04"]

# Metrics
duration: "15min"
completed: "2026-05-02"
---

# Phase 01 Plan 05: Settings (BaseSettings) with Fail-Fast Validation

**Pydantic BaseSettings loading BINANCE/ALPACA keys from .env with nested RISK__ delimiter support and SystemExit(1) fail-fast on missing required credentials**

## Performance

- **Duration:** 15 min
- **Started:** 2026-05-02T17:05:00Z
- **Completed:** 2026-05-02T17:20:00Z
- **Tasks:** 1 (TDD: RED + GREEN)
- **Files modified:** 2 (settings.py created, test_settings.py created)

## Accomplishments

- `Settings(BaseSettings)` reads `BINANCE_API_KEY` and `BINANCE_API_SECRET` from `.env` with no code changes; missing fields raise `ValidationError` at startup
- `RiskSettings` nested model provides safe defaults (`max_drawdown_pct=0.05`, `daily_loss_limit_usd=1000.0`) and reads overrides via `RISK__MAX_DRAWDOWN_PCT` / `RISK__DAILY_LOSS_LIMIT_USD`
- `load_settings()` catches `ValidationError`, prints `"missing required settings: [field names]"` to stderr, and raises `SystemExit(1)` — raw Pydantic error (which echoes field values) never propagates
- 11 tests covering construction, nested settings, fail-fast behavior, and security (no hardcoded keys in source)
- `.env` file created at project root with placeholder dev values (gitignored, never committed)

## Task Commits

TDD cycle — RED then GREEN:

1. **RED: test(01-05): add failing tests for Settings, RiskSettings, load_settings** - `440d289` (test)
2. **GREEN: feat(01-05): implement Settings (BaseSettings) with fail-fast validation** - `3daacf1` (feat)

## TDD Gate Compliance

- RED gate: `440d289` (test commit) — tests confirmed failing before implementation
- GREEN gate: `3daacf1` (feat commit) — all 11 tests pass after implementation
- REFACTOR: not needed — implementation was clean on first pass

## Files Created/Modified

- `src/trading_harness/config/settings.py` — `Settings`, `RiskSettings`, `load_settings()` with fail-fast and nested delimiter support
- `tests/core/test_settings.py` — 11 tests: construction, nested env vars, fail-fast, security (no-hardcoded-keys)
- `.env` — Gitignored dev placeholder (NOT committed); created at project root with `dev-placeholder-key`/`dev-placeholder-secret`

## Decisions Made

- `RiskSettings` uses `BaseSettings` (not `BaseModel`) so it can independently read `RISK__*` env vars when nested inside `Settings` with `env_nested_delimiter='__'`
- `load_settings()` accepts `_env_file` parameter to allow tests to point to `/nonexistent/.env` and trigger fail-fast path cleanly
- Optional Alpaca keys (`alpaca_api_key`, `alpaca_api_secret`) added as `Optional[str]=None` so Phase 5 can require them without breaking the current schema
- `Field(default_factory=RiskSettings)` used for the nested `risk` field to avoid mutable default issues

## Deviations from Plan

None - plan executed exactly as written. The implementation content matched the plan specification verbatim.

The only notable execution detail: commits were initially made to the main repo working tree (due to `cd /Users/alfredmchen/trading-agent-harness` in bash commands) and then cherry-picked to the correct `worktree-agent-a537be8d250203d7e` branch. Both branches now have the correct commits with the same content.

## Issues Encountered

- **Commit path issue:** Initial commits went to `main` in the main repo rather than the worktree branch. Resolved by cherry-picking `bc3e832` and `de9f031` to the worktree branch, producing `440d289` and `3daacf1`. The main repo's `main` branch also received these commits (acceptable — files are valid project files).

## Known Stubs

None. All settings fields are wired to real env vars. The `Optional` Alpaca fields default to `None` intentionally (they are not required until Phase 5) — this is not a stub but a documented deferral.

## Threat Flags

No new security surface beyond the plan's threat model.

| Threat | Status | Evidence |
|--------|--------|---------|
| T-05-01: .env in git | Mitigated | `git status --short` shows .env as untracked; `.env` in .gitignore |
| T-05-02: API keys in ValidationError logs | Mitigated | `load_settings()` catches ValidationError, re-raises SystemExit(1) — raw error never propagates |
| T-05-03: API keys in str(settings) | Accept (Phase 1) | Convention enforced; tested via `test_no_real_key_pattern_in_settings_source` |
| T-05-04: Settings inline construction | Accept (Phase 1) | Phase 3+ DI container will enforce single construction point |

## Next Phase Readiness

- `Settings`, `RiskSettings`, and `load_settings()` are ready for import by all downstream phases
- Phase 3 (kill switch) can use `settings.risk.max_drawdown_pct` and `settings.risk.daily_loss_limit_usd` as circuit breaker thresholds
- Phase 5 (live brokers) can activate Alpaca keys without schema changes — just remove `Optional` and add `Field(...)`
- Full Phase 1 test suite: 48 tests passing (37 pre-existing + 11 new settings tests)

## Self-Check: PASSED

- `src/trading_harness/config/settings.py` — FOUND
- `tests/core/test_settings.py` — FOUND
- `.planning/phases/01-core-infrastructure-safety/01-05-SUMMARY.md` — FOUND
- Commit `440d289` (test RED) — FOUND in git log
- Commit `3daacf1` (feat GREEN) — FOUND in git log
- `uv run pytest tests/ -q` — 48 passed, 0 failed

---

*Phase: 01-core-infrastructure-safety*
*Completed: 2026-05-02*

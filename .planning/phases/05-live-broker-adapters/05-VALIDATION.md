---
phase: 5
slug: live-broker-adapters
status: draft
nyquist_compliant: false
wave_0_complete: false
created: 2026-05-04
---

# Phase 5 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest + pytest-asyncio (existing — pyproject.toml) |
| **Config file** | `pyproject.toml` ([tool.pytest.ini_options]) |
| **Quick run command** | `uv run pytest tests/execution/ tests/core/ -x -q` |
| **Full suite command** | `uv run pytest -x -q` |
| **Estimated runtime** | ~12 seconds |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest tests/execution/ tests/core/ -x -q`
- **After every plan wave:** Run `uv run pytest -x -q`
- **Before `/gsd-verify-work`:** Full suite must be green
- **Max feedback latency:** 15 seconds

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 5-01-01 | 01 | 0 | RISK-03 | — | N/A | unit | `uv run pytest tests/execution/ tests/core/ --collect-only -q` | ❌ W0 | ⬜ pending |
| 5-XX-01 | XX | 1 | RISK-03 | T-5-01 | X-Kill-Token uses hmac.compare_digest (timing-safe) | unit | `uv run pytest tests/execution/test_kill_server.py -x -q` | ❌ W0 | ⬜ pending |
| 5-XX-02 | XX | 1 | RISK-03 | T-5-02 | KILL_SWITCH_TOKEN absent from logs | unit | `uv run pytest tests/execution/test_alpaca_broker.py -x -q` | ❌ W0 | ⬜ pending |
| 5-XX-03 | XX | 1 | RISK-03 | T-5-03 | Order IDs persisted via ? placeholders (no SQL injection) | unit | `uv run pytest tests/execution/test_order_store.py -x -q` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/execution/__init__.py` — test package init
- [ ] `tests/execution/conftest.py` — shared fixtures: mock alpaca TradingClient, mock ccxt.async_support.binance, in-memory SQLite orders DB, mock KillSwitch
- [ ] `tests/execution/test_kill_server.py` — stubs for HTTP kill server (RISK-03)
- [ ] `tests/execution/test_alpaca_broker.py` — stubs for AlpacaLiveBroker (RISK-03)
- [ ] `tests/execution/test_binance_broker.py` — stubs for BinanceLiveBroker (RISK-03)
- [ ] `tests/execution/test_order_store.py` — stubs for SQLite orders idempotency table (RISK-03)
- [ ] `tests/execution/test_reconciliation.py` — stubs for startup position reconciliation (RISK-03)

*Wave 0 creates RED test scaffolding that Wave 1 plans turn GREEN.*

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Live Alpaca order submits and fills against real market | RISK-03 SC1/SC2 | Requires live Alpaca credentials and funded account | Set EXECUTION_MODE=live, ALPACA_API_KEY/SECRET, run one decision cycle, verify FillEvent on bus |
| POST /kill stops trading within 30 seconds | RISK-03 SC4 | Requires running harness process and external network client | Start harness, `curl -X POST http://host:8765/kill -H "X-Kill-Token: ..."`, verify kill switch triggers in logs within 30s |
| Startup reconciliation detects position mismatch | RISK-03 SC3 | Requires real exchange positions | Pre-seed position mismatch, start harness, verify POSITION_RECONCILIATION SystemEvent in logs |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 15s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending

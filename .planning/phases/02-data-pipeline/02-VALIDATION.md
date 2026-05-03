---
phase: 02
slug: data-pipeline
status: draft
nyquist_compliant: false
wave_0_complete: false
created: 2026-05-02
---

# Phase 02 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.0.3 + pytest-asyncio 1.3.0 |
| **Config file** | `pyproject.toml` (`asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope = "function"`) |
| **Quick run command** | `uv run pytest tests/data/ -q --tb=short` |
| **Full suite command** | `uv run pytest tests/ -q` |
| **Estimated runtime** | ~15 seconds |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest tests/data/ -q --tb=short`
- **After every plan wave:** Run `uv run pytest tests/ -q`
- **Before `/gsd-verify-work`:** Full suite must be green
- **Max feedback latency:** ~15 seconds

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 02-01-01 | 01 | 0 | DATA-01 | — | N/A | unit | `uv run pytest tests/data/test_events_ext.py -x` | ❌ Wave 0 | ⬜ pending |
| 02-01-02 | 01 | 0 | DATA-01 | — | N/A | unit | `uv run pytest tests/data/test_binance_adapter.py -x` | ❌ Wave 0 | ⬜ pending |
| 02-01-03 | 01 | 0 | DATA-01 | — | N/A | unit | `uv run pytest tests/data/test_alpaca_adapter.py -x` | ❌ Wave 0 | ⬜ pending |
| 02-02-01 | 02 | 0 | DATA-02 | T-02-01 | future-dated news rejected before agent delivery | unit | `uv run pytest tests/data/test_alpaca_adapter.py::test_future_news_rejected -x` | ❌ Wave 0 | ⬜ pending |
| 02-02-02 | 02 | 0 | DATA-02 | — | N/A | unit | `uv run pytest tests/data/test_stub_news.py -x` | ❌ Wave 0 | ⬜ pending |
| 02-03-01 | 03 | 0 | DATA-03 | — | N/A | unit | `uv run pytest tests/data/test_indicator_engine.py::test_indicator_values_after_warmup -x` | ❌ Wave 0 | ⬜ pending |
| 02-03-02 | 03 | 0 | DATA-03 | — | N/A | unit | `uv run pytest tests/data/test_indicator_engine.py::test_no_emit_during_warmup -x` | ❌ Wave 0 | ⬜ pending |
| 02-04-01 | 04 | 0 | DATA-04 | T-02-02 | OHLCV cross-field validation blocks anomalous ticks | unit | `uv run pytest tests/data/test_quality_monitor.py::test_anomalous_tick -x` | ❌ Wave 0 | ⬜ pending |
| 02-04-02 | 04 | 0 | DATA-04 | — | N/A | unit | `uv run pytest tests/data/test_quality_monitor.py::test_bar_gap -x` | ❌ Wave 0 | ⬜ pending |
| 02-04-03 | 04 | 0 | DATA-04 | — | N/A | unit | `uv run pytest tests/data/test_quality_monitor.py::test_stale_feed -x` | ❌ Wave 0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/data/__init__.py` — test package init
- [ ] `tests/data/test_events_ext.py` — BarEvent/IndicatorEvent/NewsEvent schema stubs (DATA-01)
- [ ] `tests/data/test_binance_adapter.py` — BinanceAdapter stub (DATA-01)
- [ ] `tests/data/test_alpaca_adapter.py` — AlpacaAdapter + news stubs (DATA-01, DATA-02)
- [ ] `tests/data/test_stub_news.py` — StubNewsAdapter stubs (DATA-02)
- [ ] `tests/data/test_indicator_engine.py` — IndicatorEngine stubs (DATA-03)
- [ ] `tests/data/test_quality_monitor.py` — DataQualityMonitor stubs (DATA-04)
- [ ] `uv add talipp==2.7.0` — indicator library (ccxt 4.5.51 and alpaca-py 0.43.4 already in project)

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Live Binance WebSocket bar arrival (real network) | DATA-01 | Requires live API credentials + network | Set BINANCE_* creds in .env, run BinanceAdapter in isolation, observe BarEvent logs |
| Live Alpaca equity bar + news stream | DATA-01, DATA-02 | Requires live Alpaca credentials | Set ALPACA_API_KEY/SECRET in .env, run AlpacaAdapter, observe events for 60s |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 15s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending

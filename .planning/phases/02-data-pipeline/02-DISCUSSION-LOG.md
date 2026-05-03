# Phase 2: Data Pipeline - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-05-03
**Phase:** 02-data-pipeline
**Areas discussed:** Bar schema gaps, Indicator delivery, News source, Adapter connection

---

## Bar Schema Gaps

### Q1: Extend BarEvent with interval and bar_start_time?

| Option | Description | Selected |
|--------|-------------|----------|
| Yes, add both | interval + bar_start_time — agents know timeframe; backtesting has correct period time | ✓ |
| Interval only | Simpler, but timestamp ambiguity needs a comment contract | |
| Leave as-is | Agents infer timeframe from context — breaks with multi-timeframe | |

**User's choice:** Yes, add both

### Q2: Add source field to BarEvent?

| Option | Description | Selected |
|--------|-------------|----------|
| Yes, add source | "binance"/"alpaca" — lets agents filter by feed; data quality reports name the adapter | ✓ |
| No, infer from symbol | BTC/USDT → Binance; AAPL → Alpaca. Breaks with second exchange for same asset class | |

**User's choice:** Yes, add source

---

## Indicator Delivery

### Q1: How do indicators reach agents?

| Option | Description | Selected |
|--------|-------------|----------|
| Separate IndicatorEvent | dict of values keyed by name; clean separation from BarEvent | ✓ |
| Enrich BarEvent inline | Add optional indicator fields to BarEvent; simpler but bloats schema | |
| Shared state store | In-memory dict agents query; decoupled from bus but complex | |

**User's choice:** Separate IndicatorEvent

### Q2: Per-symbol config or global config?

| Option | Description | Selected |
|--------|-------------|----------|
| Single global config | One set for all symbols; per-symbol deferred to Phase 3 | ✓ |
| Per-symbol config | More flexible; overhead before agents exist to express preferences | |

**User's choice:** Single global config

---

## News Source

### Q1: Real feed or stubs for Phase 2?

| Option | Description | Selected |
|--------|-------------|----------|
| Alpaca news API + stub for crypto | Real equities news (free with subscription); synthetic crypto stub; locked schema | ✓ |
| All stubs | Fast to ship; schema gaps discovered only in Phase 3 | |
| Real feeds for both | Most realistic; adds second API key before any agent exists | |

**User's choice:** Alpaca news API + stub for crypto

### Q2: What should NewsEvent contain?

| Option | Description | Selected |
|--------|-------------|----------|
| symbol + headline + published_at + source | Minimum for agents to reason; sentiment derived via LLM in Phase 3 | ✓ |
| Add sentiment score | Pre-computed sentiment float; adds computation dependency to Phase 2 | |
| Headline + published_at only | Agents can't filter by symbol | |

**User's choice:** symbol + headline + published_at + source

---

## Adapter Connection

### Q1: ccxt vs. Binance SDK?

| Option | Description | Selected |
|--------|-------------|----------|
| ccxt | Unified; second exchange is config change not rewrite | ✓ |
| Binance SDK | Binance-specific; two incompatible adapters if second exchange added | |

**User's choice:** ccxt (specifically ccxt.pro for async WebSocket)

### Q2: WebSocket vs. polled REST?

| Option | Description | Selected |
|--------|-------------|----------|
| WebSocket streaming | Push-based; natural fit for event bus; lower latency | ✓ |
| Polled REST | Simpler; adds latency and request overhead in live mode | |

**User's choice:** WebSocket streaming

### Q3: SimulatedClock injection for tests?

| Option | Description | Selected |
|--------|-------------|----------|
| SimulatedClock injection | Deterministic test timing; consistent with Phase 1 Clock pattern | ✓ |
| Real timing in tests | Simpler adapter code; slower and occasionally flaky tests | |

**User's choice:** SimulatedClock injection

---

## Claude's Discretion

- WebSocket reconnection/backoff strategy
- Indicator lookback window initialization (partial warmup vs. wait for full window)
- Internal buffer structure for per-symbol bar history
- StubNewsAdapter reproducibility (fixed seed vs. random)

## Deferred Ideas

- Per-symbol indicator config → Phase 3 (agents will have preferences)
- Real crypto news source (CryptoPanic/NewsAPI) → deferred until Phase 3 agents exist
- Pre-computed sentiment on NewsEvent → agents use LLM in Phase 3
- Historical bar backfill for backtesting → Phase 3+
- Second crypto exchange → trivial with ccxt, deferred until needed

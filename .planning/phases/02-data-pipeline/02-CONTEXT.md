# Phase 2: Data Pipeline - Context

**Gathered:** 2026-05-03
**Status:** Ready for planning

<domain>
## Phase Boundary

Ingest OHLCV bar data and news/sentiment from Binance (crypto, via ccxt WebSocket) and Alpaca (equities, WebSocket + news API). Compute configurable technical indicators on each bar and emit them as agent-ready payloads. Validate data quality — stale feeds, bar gaps, anomalous ticks — before anything reaches an agent. This phase produces zero trading logic. It ends at the event bus boundary: everything downstream subscribes to `BarEvent`, `IndicatorEvent`, and `NewsEvent`.

</domain>

<decisions>
## Implementation Decisions

### Bar Schema Extension
- **D-01:** Extend `BarEvent` with three new fields: `interval: str` (e.g. `"1m"`, `"5m"`, `"1h"`), `bar_start_time: datetime` (UTC datetime when the bar period opened), and `source: str` (e.g. `"binance"`, `"alpaca"`). The existing `timestamp` field remains the event creation time.
- **D-02:** `bar_start_time` must be timezone-aware (UTC). Consistent with the SimulatedClock UTC contract enforced in Phase 1.

### Indicator Delivery
- **D-03:** Indicators are delivered via a **separate `IndicatorEvent`** emitted after each `BarEvent`. The event carries a `values: dict[str, float]` (e.g. `{"sma_20": 42300.5, "rsi_14": 58.2}`), plus `symbol`, `interval`, `source`, and `bar_start_time` to link back to the originating bar.
- **D-04:** **Single global indicator config** — one set of indicators applied to all symbols. Per-symbol config deferred to Phase 3 when agents have preferences. Config lives in `Settings` via `.env` (e.g. `INDICATORS__SMA_PERIODS=20`, `INDICATORS__RSI_PERIOD=14`).
- **D-05:** Phase 2 ships SMA (configurable period), RSI (configurable period), and VWAP (volume-weighted average price) as the initial indicator set. Indicator engine is pluggable — adding a new indicator is adding a function, not redesigning the pipeline.

### News Events
- **D-06:** `NewsEvent` carries: `symbol: str`, `headline: str`, `published_at: datetime` (UTC, timezone-aware), `source: str` (e.g. `"alpaca"`, `"stub"`). No pre-computed sentiment in Phase 2 — agents derive sentiment from headline text via LLM in Phase 3.
- **D-07:** **Equities news**: Alpaca news API (included in existing Alpaca subscription, already authenticated via `ALPACA_API_KEY`/`ALPACA_API_SECRET` in Settings).
- **D-08:** **Crypto news**: synthetic stub in Phase 2 — the `StubNewsAdapter` emits `NewsEvent`s with `source="stub"` and realistic-looking synthetic headlines. Schema is locked; a real crypto news source (CryptoPanic, NewsAPI) is deferred to v2 when an agent actually needs it.
- **D-09:** Future-data gating: `NewsEvent.published_at` is validated against `Clock.now()` — items with `published_at > now` are rejected and logged as `DATA_QUALITY_VIOLATION`. This satisfies DATA-02.

### Adapter Connection Style
- **D-10:** **ccxt** (async variant: `ccxt.pro`) for the Binance adapter. Unified interface means adding a second exchange is a config change, not a rewrite. Binance SDK (`python-binance`) is explicitly NOT used.
- **D-11:** **WebSocket streaming** for both adapters — push-based bar delivery, one event per closed bar. No REST polling for live data. Alpaca uses the Alpaca Data WebSocket stream (`alpaca-trade-api` or `alpaca-py`).
- **D-12:** All adapters accept a `Clock` constructor parameter (Phase 1 Clock ABC). Tests inject `SimulatedClock` for deterministic bar arrival timing — no real asyncio sleeps in tests.

### Data Quality
- **D-13:** Data quality violations emit a `SystemEvent` with `kind=SYSTEM_DATA_QUALITY_VIOLATION` (new `SystemEventKind` enum value) and halt agent data delivery for the affected symbol. The global kill switch is NOT triggered — a stale Binance feed should not halt an Alpaca position.
- **D-14:** Quality checks: (a) stale feed — no bar received within `2 × interval` of the expected next bar time; (b) bar gap — `bar_start_time` of new bar is not `prev_bar_start_time + interval`; (c) anomalous tick — OHLCV cross-field validation (`high >= low`, `high >= open`, `high >= close`, `low <= open`, `low <= close`, `volume >= 0`).

### Claude's Discretion
- Exact WebSocket reconnection/backoff strategy for adapters
- How indicator lookback windows are initialized (partial warmup vs. wait for full window)
- Internal buffer structure for per-symbol bar history (needed for SMA/RSI lookback)
- Whether `StubNewsAdapter` uses a fixed seed for reproducibility or random headlines

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Project Context
- `.planning/PROJECT.md` — Project goals, multi-agent topology flexibility requirement, Python constraint
- `.planning/REQUIREMENTS.md` — DATA-01 through DATA-04 (the 4 requirements this phase covers)
- `.planning/ROADMAP.md` §Phase 2 — Success criteria (bars on bus, news timestamp validation, indicators in payloads, stale-feed quality alert)

### Phase 1 Foundations (required reading)
- `.planning/phases/01-core-infrastructure-safety/01-02-SUMMARY.md` — EventBus design: Queue-per-subscriber, `@bus.subscribe`, halt/resume, `bus.publish()` API
- `.planning/phases/01-core-infrastructure-safety/01-03-SUMMARY.md` — Clock ABC: `LiveClock`/`SimulatedClock`, UTC contract, `Clock` injection pattern
- `.planning/phases/01-core-infrastructure-safety/01-05-SUMMARY.md` — Settings/BaseSettings pattern, how to add new `INDICATORS__*` env vars
- `src/trading_harness/core/events.py` — Existing `BarEvent`, `EventType`, `SystemEvent`, `SystemEventKind` — Phase 2 extends these

### External Library Docs
- ccxt.pro async WebSocket docs (fetch via Context7 or web): `exchange.watch_ohlcv()` for streaming bars
- Alpaca Data WebSocket stream docs: bar subscription pattern, news API endpoint
- `pandas-ta` or `ta-lib` (whichever researcher recommends): indicator computation library

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `EventBus` (`src/trading_harness/core/bus.py`): adapters call `await bus.publish(event)`, indicator engine subscribes with `@bus.subscribe(BarEvent)`
- `Clock` ABC (`src/trading_harness/core/clock.py`): inject into adapters; `SimulatedClock.advance()` drives deterministic test sequences
- `Settings` / `load_settings()` (`src/trading_harness/config/settings.py`): add `INDICATORS__*` and `DATA__*` fields to `Settings` for adapter config
- `SystemEvent` + `SystemEventKind` (`src/trading_harness/core/events.py`): extend `SystemEventKind` with `DATA_QUALITY_VIOLATION`
- `BarEvent` (`src/trading_harness/core/events.py`): extend with `interval`, `bar_start_time`, `source` per D-01

### Established Patterns
- **Frozen Pydantic BaseModel for events** — `NewsEvent` and `IndicatorEvent` follow the same pattern as `BarEvent`
- **UTC-aware datetimes everywhere** — `bar_start_time` and `NewsEvent.published_at` must use `tzinfo=timezone.utc`; SimulatedClock raises `ValueError` on naive datetimes (Phase 1 fix)
- **`@bus.subscribe(EventType)` decorator** — indicator engine subscribes to `BarEvent` this way, not via constructor wiring
- **No bare `datetime.now()` calls** — all time access through injected `Clock` instance (Phase 1 rule, enforced at code review)

### Integration Points
- Adapters publish `BarEvent` and `NewsEvent` to the bus
- Indicator engine subscribes to `BarEvent`, computes, publishes `IndicatorEvent`
- Data quality monitor subscribes to `BarEvent`, tracks per-symbol timing, publishes `SystemEvent` violations
- Phase 3 agents will subscribe to `IndicatorEvent` (and optionally `NewsEvent`)

</code_context>

<specifics>
## Specific Ideas

- ccxt.pro (async WebSocket variant) specifically — not synchronous ccxt
- Alpaca news API for equities real feed; StubNewsAdapter for crypto with `source="stub"` marker
- `SystemEventKind.DATA_QUALITY_VIOLATION` as the new enum value (not a separate event type)
- Indicator config via `INDICATORS__SMA_PERIODS`, `INDICATORS__RSI_PERIOD` env vars in Settings

</specifics>

<deferred>
## Deferred Ideas

- Per-symbol indicator config — deferred to Phase 3 when agents have preferences (D-04)
- Real crypto news source (CryptoPanic, NewsAPI) — deferred until Phase 3 agents exist to consume it (D-08)
- Pre-computed sentiment scoring on NewsEvent — agents use LLM for this in Phase 3 (D-06)
- Historical bar backfill / REST fallback for backtesting — Phase 2 is live streaming only; historical data access is a Phase 3+ concern
- Second crypto exchange support — ccxt makes this trivial to add; deferred until needed

</deferred>

---

*Phase: 2-Data Pipeline*
*Context gathered: 2026-05-03*

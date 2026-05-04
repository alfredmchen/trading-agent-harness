# Phase 3: Single-Agent Loop & Paper Trading - Pattern Map

**Mapped:** 2026-05-02
**Files analyzed:** 14
**Analogs found:** 14 / 14

---

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|-------------------|------|-----------|----------------|---------------|
| `src/trading_harness/core/events.py` (modify) | model | event-driven | self (existing) | exact — add new event classes to the same file |
| `src/trading_harness/config/settings.py` (modify) | config | request-response | self (existing) | exact — add nested `AgentSettings`, extend `RiskSettings` |
| `src/trading_harness/agents/__init__.py` | config | — | `src/trading_harness/data/__init__.py` | exact |
| `src/trading_harness/agents/loop.py` | service | event-driven | `src/trading_harness/data/indicators.py` | exact — BarEvent subscriber with per-symbol deque state |
| `src/trading_harness/agents/graph.py` | service | request-response | `src/trading_harness/data/pipeline.py` (composition pattern) | role-match |
| `src/trading_harness/agents/snapshot.py` | utility | transform | `src/trading_harness/data/indicators.py` (_get_or_create_state pure transform) | partial |
| `src/trading_harness/agents/logger.py` | service | batch | `src/trading_harness/data/quality.py` (start/stop lifecycle + async writes) | role-match |
| `src/trading_harness/risk/__init__.py` | config | — | `src/trading_harness/data/__init__.py` | exact |
| `src/trading_harness/risk/engine.py` | service | request-response | `src/trading_harness/core/kill_switch.py` (pure Python, KillSwitch injection) | role-match |
| `src/trading_harness/execution/__init__.py` | config | — | `src/trading_harness/data/__init__.py` | exact |
| `src/trading_harness/execution/paper_broker.py` | service | CRUD | `src/trading_harness/core/risk_state.py` (mutable position state) + `data/quality.py` (bus.publish pattern) | role-match |
| `tests/agents/test_agent_loop.py` | test | event-driven | `tests/data/test_indicator_engine.py` | exact |
| `tests/risk/test_engine.py` | test | request-response | `tests/data/test_quality_monitor.py` | role-match |
| `tests/execution/test_paper_broker.py` | test | CRUD | `tests/data/test_pipeline_integration.py` | role-match |

---

## Pattern Assignments

### `src/trading_harness/core/events.py` (modify — add TradeSignal, FillEvent, RISK_VIOLATION)

**Analog:** self — extend the existing file at `/Users/alfredmchen/trading-agent-harness/src/trading_harness/core/events.py`

**Existing event class pattern to copy** (lines 46–65, BarEvent as template):
```python
class BarEvent(Event):
    """OHLCV price bar for a single symbol and time period."""
    event_type: EventType = EventType.BAR
    symbol: str = Field(..., min_length=1, description="e.g. BTC/USDT or AAPL")
    open: float = Field(..., gt=0)
    high: float = Field(..., gt=0)
    low: float = Field(..., gt=0)
    close: float = Field(..., gt=0)
    volume: float = Field(..., ge=0)
    interval: str = Field(..., min_length=1, description="Bar interval, e.g. '1m', '5m', '1h'")
    bar_start_time: datetime = Field(..., description="UTC-aware datetime when bar period opened")
    source: str = Field(..., min_length=1, description="Adapter source, e.g. 'binance', 'alpaca'")

    @field_validator("bar_start_time")
    @classmethod
    def _bar_start_time_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("bar_start_time must be timezone-aware (use tzinfo=timezone.utc)")
        return v
```

**Existing enum extension pattern** (lines 17–24, 158–164):
```python
class EventType(Enum):
    """Canonical event categories. Extend here when new event families are added."""
    BAR = auto()
    SIGNAL = auto()
    ORDER = auto()
    SYSTEM = auto()
    INDICATOR = auto()
    NEWS = auto()

class SystemEventKind(str, Enum):
    STARTUP = "startup"
    SHUTDOWN = "shutdown"
    KILL_SWITCH_TRIGGERED = "kill_switch_triggered"
    CIRCUIT_BREAKER_TRIGGERED = "circuit_breaker_triggered"
    DATA_QUALITY_VIOLATION = "data_quality_violation"
    # Phase 3: add RISK_VIOLATION = "risk_violation"
```

**Existing SignalEvent to supersede** (lines 119–133) — `TradeSignal` replaces this:
```python
class SignalEvent(Event):
    """Structured trade signal produced by an agent."""
    event_type: EventType = EventType.SIGNAL
    symbol: str = Field(..., min_length=1)
    direction: SignalDirection
    size: float = Field(..., gt=0, description="Fractional position size, e.g. 0.1 = 10% of capital")
    rationale: str = Field(..., min_length=1, description="Agent reasoning for this signal")
    agent_id: str = Field(..., min_length=1)
```

**What to add for Phase 3** (follow BarEvent frozen Pydantic pattern exactly):
- `TradeSignal(Event)` with `event_type = EventType.SIGNAL`, `direction: Literal["BUY", "SELL", "HOLD"]`, `size: float = Field(..., ge=0.0, le=1.0)`, `confidence: float = Field(default=0.5, ge=0.0, le=1.0)`, `rationale: str`, `agent_id: str`
- `FillEvent(Event)` with `event_type = EventType.ORDER`, `symbol`, `direction: Literal["BUY", "SELL"]`, `quantity: float = Field(..., gt=0)`, `fill_price: float = Field(..., gt=0)`
- `SystemEventKind.RISK_VIOLATION = "risk_violation"` appended to the existing enum

**Critical note:** `TradeSignal` is frozen (inherits `model_config = ConfigDict(frozen=True)` from `Event`). Timestamp stamping must use `signal.model_copy(update={"timestamp": clock.now()})` — see Pitfall 5 in RESEARCH.md. Search existing tests for `SignalEvent` usage before deciding replace vs. coexist.

---

### `src/trading_harness/config/settings.py` (modify — add AgentSettings, extend RiskSettings)

**Analog:** self — `/Users/alfredmchen/trading-agent-harness/src/trading_harness/config/settings.py`

**Nested sub-model pattern to copy** (lines 45–65, IndicatorSettings):
```python
class IndicatorSettings(BaseSettings):
    """Global indicator configuration (D-04: single global config in Phase 2).

    Override via .env using double-underscore delimiter:
        INDICATORS__SMA_PERIOD=20
        INDICATORS__RSI_PERIOD=14
    """
    model_config = SettingsConfigDict(
        extra="ignore",
    )

    sma_period: int = Field(
        default=20,
        gt=0,
        description="Simple moving average lookback in bars (D-05)",
    )
    rsi_period: int = Field(
        default=14,
        gt=0,
        description="RSI lookback in bars (D-05)",
    )
```

**Root Settings nesting pattern** (lines 108–112):
```python
    # --- Nested risk settings ---
    risk: RiskSettings = Field(default_factory=RiskSettings)

    # --- Nested indicator settings (Phase 2: DATA-03) ---
    indicators: IndicatorSettings = Field(default_factory=IndicatorSettings)
```

**What to add for Phase 3:**
1. New `AgentSettings(BaseSettings)` class with `model_config = SettingsConfigDict(extra="ignore")` and fields: `llm_provider: str = Field(default="anthropic")`, `llm_model: str = Field(default="claude-sonnet-4-6")`, `context_bars: int = Field(default=3, gt=0)`, `reasoning_db: str = Field(default="data/reasoning.db")`
2. Extend `RiskSettings` with: `max_position_pct: float = Field(default=0.20, gt=0.0, le=1.0)`, `max_trade_size: float = Field(default=0.25, gt=0.0, le=1.0)`, `daily_loss_pct: float = Field(default=0.10, gt=0.0, le=1.0)`
3. Add `agent: AgentSettings = Field(default_factory=AgentSettings)` to `Settings` alongside existing `risk` and `indicators` fields
4. Env vars: `AGENT__LLM_PROVIDER`, `AGENT__LLM_MODEL`, `AGENT__CONTEXT_BARS`, `AGENT__REASONING_DB`, `RISK__MAX_POSITION_PCT`, `RISK__MAX_TRADE_SIZE`, `RISK__DAILY_LOSS_PCT` — all resolved automatically by the `env_nested_delimiter="__"` in root `Settings`

---

### `src/trading_harness/agents/loop.py` (AgentLoop — event-driven service)

**Analog:** `src/trading_harness/data/indicators.py`

**Constructor subscribe-at-init pattern** (lines 39–67):
```python
class IndicatorEngine:
    def __init__(self, bus: EventBus, settings: IndicatorSettings,
                 quality_monitor=None) -> None:
        self._bus = bus
        self._settings = settings
        self._quality_monitor = quality_monitor
        self._state: dict[tuple[str, str], SymbolIndicatorState] = {}

        # Pitfall 5: subscribe at construction time, BEFORE bus.start()
        @bus.subscribe(BarEvent)
        async def _on_bar_subscriber(event: BarEvent) -> None:
            await self._on_bar(event)
```

**Halted-symbol gate pattern** (lines 80–85 of indicators.py):
```python
    async def _on_bar(self, event: BarEvent) -> None:
        if self._quality_monitor and event.symbol in self._quality_monitor.halted_symbols:
            return
        state = self._get_or_create_state(event.symbol, event.interval)
```

**What AgentLoop copies from this pattern:**
- Constructor subscribes to both `IndicatorEvent` and `NewsEvent` before `bus.start()` (Pitfall 5)
- Uses `defaultdict(lambda: deque(maxlen=...))` for per-symbol buffering (same per-symbol isolation as `_state: dict[tuple[str, str], ...]`)
- Gates on `quality_monitor.halted_symbols` before triggering a decision cycle (same `if event.symbol in self._quality_monitor.halted_symbols: return`)
- Publishes `TradeSignal` via `await self._bus.publish(signal)` (same as `await self._bus.publish(IndicatorEvent(...))` in indicators.py line 109)
- Uses `structlog.get_logger(__name__)` — never `logging.getLogger`

**Key difference:** AgentLoop triggers an async LangGraph `ainvoke` after buffering, whereas IndicatorEngine emits synchronously after computation. The `_on_indicator` handler must `await self._decide(symbol)` which in turn awaits `graph.ainvoke(state)`.

---

### `src/trading_harness/agents/graph.py` (LangGraph StateGraph — service)

**Analog:** `src/trading_harness/data/pipeline.py` (composition pattern)

**Component composition and dependency injection pattern** (lines 41–54 of pipeline.py):
```python
class DataPipeline:
    def __init__(self, bus: EventBus, clock: Clock, settings) -> None:
        self._bus = bus
        self._clock = clock
        self._settings = settings

        # Pitfall 5: subscribers MUST be created before bus.start()
        # CR-02: quality_monitor must be constructed FIRST so it can be injected
        # into IndicatorEngine, which gates bar processing on halted_symbols.
        self.quality_monitor = DataQualityMonitor(bus=bus, clock=clock)
        self.indicator_engine = IndicatorEngine(
            bus=bus,
            settings=settings.indicators,
            quality_monitor=self.quality_monitor,
        )
```

**Task lifecycle pattern** (lines 65–79 of pipeline.py):
```python
    async def start(
        self,
        *,
        run_adapters: bool = True,
    ) -> None:
        await self._bus.start()
        if not run_adapters:
            return
        ...
        self._adapter_tasks.append(
            asyncio.create_task(
                self.binance.run(binance_symbols, binance_timeframe),
                name="binance_adapter",
            )
        )

    async def stop(self) -> None:
        for task in self._adapter_tasks:
            task.cancel()
        for task in self._adapter_tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._adapter_tasks.clear()
```

**What graph.py adapts from this pattern:**
- `build_agent_graph(settings, risk_engine, paper_broker, clock)` factory function (not a class) — returns `compiled_graph`
- Uses injected dependencies (risk_engine, paper_broker, clock) captured in node closures
- No `bus.start()` call here — that belongs to `DataPipeline`; graph.py only builds the LangGraph StateGraph
- All async nodes use `await`, never `asyncio.run()` (Pitfall from RESEARCH.md)

---

### `src/trading_harness/agents/snapshot.py` (MarketSnapshot serializer — utility/transform)

**Analog:** `src/trading_harness/data/indicators.py` (`_get_or_create_state` pure transform helper)

No direct structural analog exists — this is a pure stateless transform function. The closest existing pattern is the `_parse_interval` utility in `src/trading_harness/data/quality.py` (lines 32–40): a standalone module-level function with no class wrapper, used by other components.

**Utility function pattern** (quality.py lines 32–40):
```python
def _parse_interval(interval: str) -> timedelta:
    """Parse '1m' / '5m' / '1h' / '30s' into a timedelta."""
    if interval.endswith("m"):
        return timedelta(minutes=int(interval[:-1]))
    if interval.endswith("h"):
        return timedelta(hours=int(interval[:-1]))
    if interval.endswith("s"):
        return timedelta(seconds=int(interval[:-1]))
    raise ValueError(f"unsupported interval format: {interval!r}")
```

**What snapshot.py follows:**
- Module-level function `build_snapshot_json(indicator_buffer, news_buffer, symbol, available_bars, context_bars) -> str`
- Returns a JSON string (or dict) — pure transform, no side effects, no injected dependencies
- Renders indicator bars from the deque, news headlines, and warmup note when `available_bars < context_bars`
- Prompt injection mitigation: news rendered as a JSON array field, not raw string interpolation (RESEARCH.md Security section)

---

### `src/trading_harness/agents/logger.py` (DecisionLogger — batch async writer)

**Analog:** `src/trading_harness/data/quality.py` (async lifecycle start/stop + `await self._bus.publish(...)` async I/O pattern)

**Async lifecycle with persistent resource** (quality.py `__init__` and `_emit_violation`):
```python
class DataQualityMonitor:
    def __init__(self, bus: EventBus, clock: Clock) -> None:
        self._bus = bus
        self._clock = clock
        self._last_bar: dict[str, BarEvent] = {}
        self._bar_received: dict[str, asyncio.Event] = {}
        self._halted_symbols: set[str] = set()

        @bus.subscribe(BarEvent)
        async def _on_bar_subscriber(event: BarEvent) -> None:
            await self._on_bar(event)

    async def _emit_violation(self, symbol: str, check: str, message: str) -> None:
        ...
        await self._bus.publish(SystemEvent(
            kind=SystemEventKind.DATA_QUALITY_VIOLATION,
            message=f"[{check}] {message}",
        ))
```

**What DecisionLogger copies from this pattern:**
- `async def start(self) -> None` — opens persistent `aiosqlite.connect()`, runs `CREATE TABLE IF NOT EXISTS`, enables `PRAGMA journal_mode=WAL`
- `async def write(self, row) -> None` — `await self._conn.execute(INSERT ...)` + `await self._conn.commit()`
- `async def stop(self) -> None` — `await self._conn.close()`
- No `@bus.subscribe` — DecisionLogger is called inline by AgentLoop, not a subscriber
- Uses `assert self._conn is not None` guard before write (fail-fast on wrong lifecycle order)
- `structlog.get_logger(__name__)` for logging, never stdlib logging

---

### `src/trading_harness/risk/engine.py` (RiskEngine + RiskViolationError — pure Python service)

**Analog:** `src/trading_harness/core/kill_switch.py` (pure Python class with injected KillSwitch, deterministic logic, no bus subscription)

**Pure Python class with KillSwitch injection** (kill_switch.py lines 22–41):
```python
class KillSwitch:
    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._triggered: bool = False

    def trigger(self, reason: str) -> None:
        """Halt the bus. Idempotent — safe to call multiple times."""
        if self._triggered:
            return
        self._triggered = True
        logger.critical("kill_switch_triggered", reason=reason)
        self._bus.halt()
```

**CircuitBreakerMiddleware threshold check pattern** (kill_switch.py lines 75–93):
```python
    async def publish(self, event) -> None:
        """Check risk thresholds, then forward to bus.publish() if safe."""
        self._risk_state.reset_daily_if_new_day()

        if self._risk_state.current_drawdown_pct >= self._max_drawdown_pct:
            self._kill_switch.trigger(
                f"max_drawdown breach: {self._risk_state.current_drawdown_pct:.2%} "
                f">= limit {self._max_drawdown_pct:.2%}"
            )
            return

        if self._risk_state.daily_loss_usd >= self._daily_loss_limit_usd:
            self._kill_switch.trigger(
                f"daily_loss breach: ${self._risk_state.daily_loss_usd:.2f} "
                f">= limit ${self._daily_loss_limit_usd:.2f}"
            )
            return
```

**What engine.py copies from this pattern:**
- `class RiskViolationError(Exception)` — plain exception, no bus involvement
- `RiskEngine.__init__(self, settings: RiskSettings, kill_switch: KillSwitch)` — inject both; store as `self._kill_switch`
- `def check(self, signal: TradeSignal, portfolio: PortfolioState) -> None` — synchronous, not async (D-11: pure Python)
- Error message format: `f"per-trade cap: size={signal.size:.2%} > limit={self._max_trade_size:.2%}"` (mirrors CircuitBreakerMiddleware's `:.2%` formatting)
- `kill_switch.trigger(reason)` only for daily loss halt; individual rejections raise `RiskViolationError` without touching kill switch (D-10)
- `HOLD` direction returns immediately without checks (D-05)
- `logger.warning(...)` at WARNING level — never log portfolio values at INFO (security, RESEARCH.md V7)

---

### `src/trading_harness/execution/paper_broker.py` (PaperBroker + Position — CRUD service)

**Analog:** `src/trading_harness/core/risk_state.py` (mutable state dataclass) + `src/trading_harness/data/quality.py` (`await self._bus.publish(...)` publish pattern)

**Mutable state dataclass pattern** (risk_state.py lines 15–39):
```python
@dataclass
class RiskState:
    """Mutable in-memory state for circuit breaker thresholds."""
    current_drawdown_pct: float = 0.0
    daily_loss_usd: float = 0.0
    _reset_date: date = field(default_factory=_today, repr=False)

    def reset_daily_if_new_day(self) -> None:
        today = _today()
        if today != self._reset_date:
            self.daily_loss_usd = 0.0
            self._reset_date = today
```

**Bus publish pattern** (quality.py lines 129–132):
```python
        await self._bus.publish(SystemEvent(
            kind=SystemEventKind.DATA_QUALITY_VIOLATION,
            message=f"[{check}] {message}",
        ))
```

**What paper_broker.py copies from these patterns:**
- `@dataclass class Position` — mirrors `RiskState` dataclass; fields: `symbol: str`, `quantity: float`, `avg_entry_price: float`, `latest_price: float`; `@property unrealized_pnl` computed from fields
- `PaperBroker.__init__(self, bus, clock: Clock, settings)` — stores `self._bus`, `self._clock`; initializes `self._positions: dict[str, Position] = {}`, `self._cash: float`, `self._initial_capital: float`
- `async def fill(self, signal: TradeSignal) -> FillEvent | None` — constructs `FillEvent` using `self._clock.now()` for timestamp (never `datetime.now()`), then `await self._bus.publish(fill)`
- `SLIPPAGE_BPS = 5` as module-level constant (not configurable per D-12)
- Subscribe to `BarEvent` at construction time (Pitfall 5) to update `position.latest_price` for unrealized P&L marking (D-13)

---

## Shared Patterns

### Pitfall 5: Subscribe-Before-Start Ordering
**Source:** `src/trading_harness/data/indicators.py` lines 63–67; `src/trading_harness/data/quality.py` lines 56–59
**Apply to:** `AgentLoop`, `PaperBroker` (BarEvent subscriber for price updates)

```python
# Pitfall 5: subscribe at construction time, BEFORE bus.start()
@bus.subscribe(BarEvent)
async def _on_bar_subscriber(event: BarEvent) -> None:
    await self._on_bar(event)
```

All components that subscribe to the bus MUST do so in `__init__`, before `await pipeline.start()` / `await bus.start()` is ever called. The `DataPipeline.__init__` comment documents this ordering constraint — Phase 3's `TradingPipeline` (or main entrypoint) must construct `AgentLoop` and call `agent_loop.register()` before calling `await pipeline.start()`.

### structlog Usage
**Source:** Every src file — `src/trading_harness/data/quality.py` line 29, `src/trading_harness/data/pipeline.py` line 29, `src/trading_harness/core/kill_switch.py` line 19
**Apply to:** All Phase 3 files

```python
import structlog
logger = structlog.get_logger(__name__)
```

Never use `import logging; logging.getLogger(...)`. All log calls use keyword arguments: `logger.warning("event_key", symbol=symbol, reason=reason)`.

### Clock Injection (No Bare `datetime.now()`)
**Source:** `src/trading_harness/core/clock.py` (injected everywhere)
**Apply to:** `AgentLoop`, `PaperBroker`, `RiskEngine` (for daily loss date check)

```python
# In __init__:
self._clock = clock

# In methods:
timestamp = self._clock.now()   # UTC-aware datetime
```

Never call `datetime.now()` or `datetime.utcnow()` directly. All timestamps go through the injected `Clock` instance so `SimulatedClock` works in tests.

### Frozen Pydantic Event Construction
**Source:** `src/trading_harness/core/events.py` lines 27–39 (`Event` base class)
**Apply to:** `TradeSignal`, `FillEvent` (new events added in Phase 3)

```python
class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(tz=timezone.utc),
        description="UTC timestamp when the event was created.",
    )
    event_type: EventType
```

All new event types inherit from `Event` and get `frozen=True` for free. To "mutate" a frozen model (e.g., stamp timestamp): use `signal.model_copy(update={"timestamp": clock.now()})` — creates a new frozen instance.

### Exception Isolation in Bus Consumers
**Source:** `src/trading_harness/core/bus.py` lines 72–89 (`_consume` method)
**Apply to:** Any code relying on bus subscriber resilience

```python
async def _consume(self, queue, handler, event_type_name) -> None:
    while True:
        event = await queue.get()
        try:
            ...
            await handler(event)
        except Exception:
            logger.error(
                "subscriber_exception",
                event_type=event_type_name,
                handler=handler.__name__,
                exc_info=True,
            )
        finally:
            queue.task_done()
```

Bus catches all exceptions in consumers and logs them — the bus continues running. `RiskViolationError` raised inside `AgentLoop._decide()` must be caught by the agent loop itself before it reaches the bus consumer, otherwise it is swallowed silently. Wrap `graph.ainvoke()` in try/except within the subscriber handler.

### Settings Nested Sub-Model Pattern
**Source:** `src/trading_harness/config/settings.py` lines 45–65 (`IndicatorSettings`)
**Apply to:** New `AgentSettings` class, `RiskSettings` extension

```python
class IndicatorSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    sma_period: int = Field(default=20, gt=0, description="...")
```

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )
    indicators: IndicatorSettings = Field(default_factory=IndicatorSettings)
```

Each nested settings class uses `SettingsConfigDict(extra="ignore")` (no `env_file` on nested models — only root `Settings` reads `.env`). Fields use `Field(default=..., gt=..., description="...")`.

---

## Test Patterns

### Unit Test Pattern for Pure Python Components (RiskEngine, PaperBroker fills)
**Analog:** `tests/data/test_quality_monitor.py`

```python
# Fixture pattern from test_quality_monitor.py (conftest.py provides bus + sim_clock)
async def test_anomalous_tick_high_below_low_emits_violation(bus, sim_clock):
    from trading_harness.data.quality import DataQualityMonitor
    monitor = DataQualityMonitor(bus=bus, clock=sim_clock)
    violations = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        violations.append(event)

    await bus.start()

    await bus.publish(_make_bar(open=100.0, high=99.0, low=101.0, close=100.0))
    await asyncio.sleep(0.05)

    assert len(violations) == 1
    assert violations[0].kind == SystemEventKind.DATA_QUALITY_VIOLATION
```

**What risk engine tests copy:**
- One test function per behavior (no class grouping)
- Inline `_make_bar` / `_make_signal` / `_make_portfolio` factory helpers at top of file
- `from trading_harness.risk.engine import RiskEngine` deferred import inside test (avoids import errors before module exists)
- Synchronous `RiskEngine` tests need no `bus` or `sim_clock` fixtures — just `MagicMock()` for kill_switch
- `pytest.raises(RiskViolationError, match="per-trade cap")` to assert on message substring

### Integration Test Pattern (Full Loop)
**Analog:** `tests/data/test_pipeline_integration.py`

```python
def _settings(sma_period=3, rsi_period=3):
    """Minimal Settings-like object for DataPipeline tests."""
    return SimpleNamespace(
        indicators=IndicatorSettings(sma_period=sma_period, rsi_period=rsi_period),
        alpaca_api_key=None,
        alpaca_api_secret=None,
        binance_api_key="test",
        binance_api_secret="test",
    )

async def test_end_to_end_valid_bar_produces_indicator_event(bus, sim_clock):
    from trading_harness.data.pipeline import DataPipeline
    pipeline = DataPipeline(bus=bus, clock=sim_clock, settings=_settings(sma_period=3, rsi_period=3))

    indicators: list[IndicatorEvent] = []

    @bus.subscribe(IndicatorEvent)
    async def i_handler(event: IndicatorEvent):
        indicators.append(event)

    await pipeline.start(run_adapters=False)

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    for i, close in enumerate([100.0, 101.0, 102.0, 103.0, 104.0]):
        await bus.publish(_make_bar(close=close, bar_start_time=base + timedelta(minutes=i)))
    await asyncio.sleep(0.1)

    assert len(indicators) > 0
```

**What agent loop integration tests copy:**
- `SimpleNamespace` for minimal settings object that has `agent` and `risk` sub-namespaces
- `run_adapters=False` equivalent — start bus only, drive events synthetically
- Subscriber registered AFTER pipeline/agent construction but BEFORE `await pipeline.start()` (Pitfall 5 ordering)
- `await asyncio.sleep(0.1)` to yield to the event loop after publishing
- `_make_bar` factory helper with sane defaults for all required fields

### conftest.py Extension Pattern
**Analog:** `tests/conftest.py`

```python
@pytest.fixture
def mock_env(monkeypatch):
    """Inject minimal required env vars so Settings() succeeds in tests."""
    monkeypatch.setenv("BINANCE_API_KEY", "test-api-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "test-api-secret")
    monkeypatch.setenv("ALPACA_API_KEY", "test-alpaca-key")
    monkeypatch.setenv("ALPACA_API_SECRET", "test-alpaca-secret")
```

**Phase 3 additions to conftest.py:** Extend `mock_env` with `AGENT__LLM_PROVIDER`, `AGENT__LLM_MODEL`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` using `monkeypatch.setenv`. Do NOT add a new fixture — extend the existing `mock_env` body.

---

## No Analog Found

All Phase 3 files have usable analogs. The following files have the weakest analog match and should lean more heavily on RESEARCH.md patterns:

| File | Role | Data Flow | Reason |
|------|------|-----------|--------|
| `src/trading_harness/agents/graph.py` | service | request-response | No LangGraph StateGraph exists in codebase yet — RESEARCH.md Pattern 1 is the primary reference |
| `src/trading_harness/agents/logger.py` | service | batch | No aiosqlite usage exists yet — RESEARCH.md Pattern 6 is the primary reference; lifecycle pattern from quality.py is secondary |
| `tests/agents/test_provider_abstraction.py` | test | request-response | No LLM mock tests exist yet — RESEARCH.md Testing section (`AsyncMock` pattern) is the primary reference |

---

## Metadata

**Analog search scope:** `src/trading_harness/` (all subdirectories), `tests/` (all subdirectories)
**Files scanned:** 22 source + test files
**Pattern extraction date:** 2026-05-02

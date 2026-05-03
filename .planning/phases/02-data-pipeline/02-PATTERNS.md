# Phase 2: Data Pipeline - Pattern Map

**Mapped:** 2026-05-02
**Files analyzed:** 13 new/modified files
**Analogs found:** 11 / 13

---

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|---|---|---|---|---|
| `src/trading_harness/core/events.py` | model | event-driven | self (existing file, being extended) | exact |
| `src/trading_harness/config/settings.py` | config | request-response | self (existing file, being extended) | exact |
| `src/trading_harness/data/__init__.py` | config | — | existing stub | exact |
| `src/trading_harness/data/adapters/__init__.py` | config | — | `src/trading_harness/core/__init__.py` | role-match |
| `src/trading_harness/data/adapters/binance.py` | service | streaming | `src/trading_harness/core/kill_switch.py` (constructor injection, bus dependency) | partial |
| `src/trading_harness/data/adapters/alpaca.py` | service | streaming | `src/trading_harness/core/kill_switch.py` | partial |
| `src/trading_harness/data/adapters/stub_news.py` | service | event-driven | `src/trading_harness/core/kill_switch.py` | partial |
| `src/trading_harness/data/indicators.py` | service | event-driven | `src/trading_harness/core/kill_switch.py` (bus subscriber pattern) | partial |
| `src/trading_harness/data/quality.py` | service | event-driven | `src/trading_harness/core/kill_switch.py` | partial |
| `tests/data/__init__.py` | config | — | `tests/core/__init__.py` | exact |
| `tests/data/test_events_ext.py` | test | event-driven | `tests/core/test_events.py` | exact |
| `tests/data/test_binance_adapter.py` | test | streaming | `tests/core/test_bus.py` | role-match |
| `tests/data/test_alpaca_adapter.py` | test | streaming | `tests/core/test_bus.py` | role-match |
| `tests/data/test_stub_news.py` | test | event-driven | `tests/core/test_events.py` | role-match |
| `tests/data/test_indicator_engine.py` | test | event-driven | `tests/core/test_bus.py` | role-match |
| `tests/data/test_quality_monitor.py` | test | event-driven | `tests/core/test_bus.py` + `tests/core/test_kill_switch.py` | role-match |

---

## Pattern Assignments

### `src/trading_harness/core/events.py` (model, event-driven) — EXTEND

**Analog:** self — `src/trading_harness/core/events.py` (lines 1-110, read in full)

**Existing frozen Pydantic BaseModel pattern** (lines 25-36):
```python
class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(tz=timezone.utc),
        description="UTC timestamp when the event was created.",
    )
    event_type: EventType
```

**Existing BarEvent subclass pattern** (lines 44-53):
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
```

**Existing SystemEventKind enum pattern** (lines 98-103):
```python
class SystemEventKind(str, Enum):
    STARTUP = "startup"
    SHUTDOWN = "shutdown"
    KILL_SWITCH_TRIGGERED = "kill_switch_triggered"
    CIRCUIT_BREAKER_TRIGGERED = "circuit_breaker_triggered"
```

**What to add for Phase 2:**
- Extend `BarEvent` with three new fields: `interval: str`, `bar_start_time: datetime`, `source: str`
- Add `DATA_QUALITY_VIOLATION = "data_quality_violation"` to `SystemEventKind`
- Add `IndicatorEvent(Event)` frozen Pydantic model following the `BarEvent` pattern above
- Add `NewsEvent(Event)` frozen Pydantic model following the `BarEvent` pattern above
- All new datetime fields must be UTC-aware (use `Field(..., description="UTC-aware datetime")` and validate with a `@field_validator` or `Annotated` type)
- New event models do NOT need new `EventType` enum values — `BAR`, `SYSTEM` already cover them; `IndicatorEvent` and `NewsEvent` should use a new `INDICATOR` and `NEWS` value added to `EventType`

---

### `src/trading_harness/config/settings.py` (config, request-response) — EXTEND

**Analog:** self — `src/trading_harness/config/settings.py` (lines 1-121, read in full)

**Existing nested settings subclass pattern** (lines 21-43):
```python
class RiskSettings(BaseSettings):
    """Risk circuit breaker thresholds.

    Override via .env using double-underscore delimiter:
        RISK__MAX_DRAWDOWN_PCT=0.03
        RISK__DAILY_LOSS_LIMIT_USD=500
    """
    model_config = SettingsConfigDict(
        extra="ignore",
    )

    max_drawdown_pct: float = Field(
        default=0.05,
        gt=0.0,
        le=1.0,
        description="Fraction of portfolio; 0.05 = 5% peak-to-trough drawdown halts trading",
    )
    daily_loss_limit_usd: float = Field(
        default=1000.0,
        gt=0.0,
        description="USD; cumulative realized loss for today before halt",
    )
```

**How nested settings are wired into root Settings** (lines 85):
```python
    risk: RiskSettings = Field(default_factory=RiskSettings)
```

**Root Settings model_config with env_nested_delimiter** (lines 57-62):
```python
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",   # RISK__MAX_DRAWDOWN_PCT -> risk.max_drawdown_pct
        extra="ignore",
    )
```

**What to add for Phase 2:**
- Add `IndicatorSettings(BaseSettings)` following the `RiskSettings` pattern: `sma_period: int = Field(default=20, gt=0)`, `rsi_period: int = Field(default=14, gt=0)`. Override via `INDICATORS__SMA_PERIOD=20`, `INDICATORS__RSI_PERIOD=14`.
- Wire into `Settings` as `indicators: IndicatorSettings = Field(default_factory=IndicatorSettings)`
- Add `binance_symbols: list[str] = Field(default=["BTC/USDT"])` and `binance_timeframe: str = Field(default="1m")` as optional fields in `Settings`
- Upgrade `alpaca_api_key` and `alpaca_api_secret` from `Optional[str] = None` to required (or add a guard comment explaining they are required at adapter construction time). Per RESEARCH.md recommendation, use `Optional[str] = None` for now but guard at adapter construction.

---

### `src/trading_harness/data/adapters/binance.py` (service, streaming)

**Analog for constructor/dependency injection pattern:** `src/trading_harness/core/kill_switch.py` (lines 22-42)

**Constructor injection pattern** (kill_switch.py lines 22-42):
```python
class KillSwitch:
    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._triggered: bool = False
```

**Analog for structlog usage:** `src/trading_harness/core/bus.py` (lines 17-18)
```python
import structlog
logger = structlog.get_logger(__name__)
```

**Analog for structlog warning call** (bus.py lines 102-107):
```python
                logger.warning(
                    "subscriber_queue_full",
                    event_type=type(event).__name__,
                    msg="Event dropped due to backpressure — consumer is too slow",
                )
```

**Core adapter pattern** (from RESEARCH.md — no analog in codebase yet, copy this):
```python
import ccxt.pro as ccxtpro
import asyncio
import structlog
from datetime import datetime, timezone
from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.config.settings import Settings
from trading_harness.core.events import BarEvent

logger = structlog.get_logger(__name__)

class BinanceAdapter:
    def __init__(self, bus: EventBus, clock: Clock, settings: Settings):
        self._bus = bus
        self._clock = clock
        self._exchange = ccxtpro.binance({
            "apiKey": settings.binance_api_key,
            "secret": settings.binance_api_secret,
            "newUpdates": True,
        })
        self._last_bar_ts: dict[str, int] = {}

    async def stream_symbol(self, symbol: str, timeframe: str) -> None:
        while True:
            try:
                bars = await self._exchange.watch_ohlcv(symbol, timeframe)
                for bar in bars:
                    ts_ms, open_, high, low, close, volume = bar
                    if ts_ms > self._last_bar_ts.get(symbol, 0):
                        self._last_bar_ts[symbol] = ts_ms
                        event = BarEvent(
                            timestamp=self._clock.now(),
                            symbol=symbol,
                            open=open_, high=high, low=low, close=close, volume=volume,
                            interval=timeframe,
                            bar_start_time=datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc),
                            source="binance",
                        )
                        await self._bus.publish(event)
            except Exception as e:
                logger.warning("binance_adapter_error", symbol=symbol, exc=str(e))

    async def run(self, symbols: list[str], timeframe: str) -> None:
        tasks = [asyncio.create_task(self.stream_symbol(s, timeframe)) for s in symbols]
        try:
            await asyncio.gather(*tasks)
        finally:
            await self._exchange.close()
```

---

### `src/trading_harness/data/adapters/alpaca.py` (service, streaming)

**Analog for constructor pattern:** `src/trading_harness/core/kill_switch.py` (lines 60-74) — multi-dependency constructor:
```python
    def __init__(
        self,
        bus: EventBus,
        risk_state: RiskState,
        kill_switch: KillSwitch,
        max_drawdown_pct: float,
        daily_loss_limit_usd: float,
    ) -> None:
        self._bus = bus
        self._risk_state = risk_state
        ...
```

**Core adapter pattern** (from RESEARCH.md — no analog in codebase yet, copy this):
```python
from alpaca.data.live import StockDataStream, NewsDataStream
from alpaca.data.models import Bar, News
from datetime import timezone
from trading_harness.core.events import BarEvent, NewsEvent
from trading_harness.core.clock import Clock
from trading_harness.core.bus import EventBus

class AlpacaAdapter:
    def __init__(self, bus: EventBus, clock: Clock, settings: Settings):
        self._bus = bus
        self._clock = clock
        self._stock_stream = StockDataStream(
            api_key=settings.alpaca_api_key,
            secret_key=settings.alpaca_api_secret,
        )
        self._news_stream = NewsDataStream(
            api_key=settings.alpaca_api_key,
            secret_key=settings.alpaca_api_secret,
        )

    async def _on_bar(self, bar: Bar) -> None:
        event = BarEvent(
            timestamp=self._clock.now(),
            symbol=bar.symbol,
            open=float(bar.open), high=float(bar.high),
            low=float(bar.low), close=float(bar.close),
            volume=float(bar.volume),
            interval="1m",
            bar_start_time=bar.timestamp.replace(tzinfo=timezone.utc),
            source="alpaca",
        )
        await self._bus.publish(event)

    async def _on_news(self, news: News) -> None:
        # Future-date gating (D-09)
        if news.created_at > self._clock.now():
            logger.warning("future_dated_news_rejected", created_at=str(news.created_at))
            await self._bus.publish(SystemEvent(
                kind=SystemEventKind.DATA_QUALITY_VIOLATION,
                message=f"future-dated news rejected: published_at={news.created_at}",
            ))
            return
        symbols = news.symbols if news.symbols else ["*"]
        for symbol in symbols:
            event = NewsEvent(
                symbol=symbol,
                headline=news.headline,
                published_at=news.created_at,
                source="alpaca",
            )
            await self._bus.publish(event)

    async def run(self, symbols: list[str]) -> None:
        self._stock_stream.subscribe_bars(self._on_bar, *symbols)
        self._news_stream.subscribe_news(self._on_news, "*")
        # Use _run_forever() not run() — run() calls asyncio.run() internally
        await asyncio.gather(
            asyncio.create_task(self._stock_stream._run_forever()),
            asyncio.create_task(self._news_stream._run_forever()),
        )
```

---

### `src/trading_harness/data/adapters/stub_news.py` (service, event-driven)

**Analog for constructor pattern:** `src/trading_harness/core/kill_switch.py` (lines 22-30)

**Core pattern** (no codebase analog — stub generator):
```python
import random
from trading_harness.core.events import NewsEvent
from trading_harness.core.clock import Clock
from trading_harness.core.bus import EventBus

class StubNewsAdapter:
    """Emits synthetic NewsEvent for crypto symbols. source="stub". Fixed seed for reproducibility."""

    _HEADLINE_TEMPLATES = [
        "{symbol} breaks key resistance level",
        "Analysts bullish on {symbol} following volume surge",
        "{symbol} sees increased institutional interest",
    ]

    def __init__(self, bus: EventBus, clock: Clock, seed: int = 42):
        self._bus = bus
        self._clock = clock
        self._rng = random.Random(seed)  # fixed seed for deterministic test output

    async def emit(self, symbol: str) -> None:
        template = self._rng.choice(self._HEADLINE_TEMPLATES)
        event = NewsEvent(
            symbol=symbol,
            headline=template.format(symbol=symbol),
            published_at=self._clock.now(),
            source="stub",
        )
        await self._bus.publish(event)
```

---

### `src/trading_harness/data/indicators.py` (service, event-driven)

**Analog for bus subscriber pattern:** `src/trading_harness/core/bus.py` subscribe decorator (lines 41-57):
```python
    def subscribe(self, event_type: Type) -> Callable:
        def decorator(
            handler: Callable[..., Coroutine[Any, Any, None]]
        ) -> Callable[..., Coroutine[Any, Any, None]]:
            q: asyncio.Queue = asyncio.Queue(maxsize=1000)
            self._subscribers.setdefault(event_type, []).append((q, handler))
            return handler
        return decorator
```

**Usage pattern from test_bus.py** (lines 43-47):
```python
    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)
```

**Core indicator engine pattern** (from RESEARCH.md — no analog in codebase yet, copy this):
```python
from dataclasses import dataclass, field
from datetime import date
from talipp.indicators import SMA, RSI, VWAP
from talipp.ohlcv import OHLCV
from trading_harness.core.events import BarEvent, IndicatorEvent
from trading_harness.core.bus import EventBus
from trading_harness.config.settings import IndicatorSettings

@dataclass
class SymbolIndicatorState:
    sma: SMA
    rsi: RSI
    vwap: VWAP
    last_bar_date: date | None = None

class IndicatorEngine:
    def __init__(self, bus: EventBus, settings: IndicatorSettings):
        self._bus = bus
        self._settings = settings
        self._state: dict[tuple[str, str], SymbolIndicatorState] = {}

        @bus.subscribe(BarEvent)
        async def on_bar(event: BarEvent) -> None:
            await self._on_bar(event)

    def _get_or_create_state(self, symbol: str, interval: str) -> SymbolIndicatorState:
        key = (symbol, interval)
        if key not in self._state:
            self._state[key] = SymbolIndicatorState(
                sma=SMA(self._settings.sma_period),
                rsi=RSI(self._settings.rsi_period),
                vwap=VWAP(),
            )
        return self._state[key]

    async def _on_bar(self, event: BarEvent) -> None:
        state = self._get_or_create_state(event.symbol, event.interval)
        bar_date = event.bar_start_time.date()
        if state.last_bar_date is not None and bar_date != state.last_bar_date:
            state.vwap = VWAP()  # daily VWAP reset at UTC midnight
        state.last_bar_date = bar_date
        ohlcv = OHLCV(event.open, event.high, event.low, event.close, event.volume)
        state.sma.add(event.close)
        state.rsi.add(event.close)
        state.vwap.add(ohlcv)
        sma_val = state.sma[-1] if state.sma else None
        rsi_val = state.rsi[-1] if state.rsi else None
        vwap_val = state.vwap[-1] if state.vwap else None
        if sma_val is None or rsi_val is None or vwap_val is None:
            return  # warmup — do not emit partial indicators
        await self._bus.publish(IndicatorEvent(
            symbol=event.symbol,
            interval=event.interval,
            source=event.source,
            bar_start_time=event.bar_start_time,
            values={
                f"sma_{self._settings.sma_period}": sma_val,
                f"rsi_{self._settings.rsi_period}": rsi_val,
                "vwap": vwap_val,
            },
        ))
```

**Critical ordering rule** (from RESEARCH.md Pitfall 5): Instantiate `IndicatorEngine` before calling `await bus.start()`. The `@bus.subscribe` decorator registers the handler queue at instantiation time; `start()` spawns the consumer task. Instantiating after `start()` means no consumer task is ever spawned.

---

### `src/trading_harness/data/quality.py` (service, event-driven)

**Analog for bus subscriber + SystemEvent emission pattern:** `src/trading_harness/core/kill_switch.py` (lines 75-93):
```python
    async def publish(self, event) -> None:
        ...
        if self._risk_state.current_drawdown_pct >= self._max_drawdown_pct:
            self._kill_switch.trigger(...)
            return
        ...
        await self._bus.publish(event)
```

**Core quality monitor pattern** (from RESEARCH.md — no analog in codebase yet, copy this):
```python
import asyncio
from datetime import timedelta
from trading_harness.core.events import BarEvent, SystemEvent, SystemEventKind
from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock

class DataQualityMonitor:
    def __init__(self, bus: EventBus, clock: Clock):
        self._bus = bus
        self._clock = clock
        self._last_bar: dict[str, BarEvent] = {}
        self._bar_received: dict[str, asyncio.Event] = {}
        self._halted_symbols: set[str] = set()

        @bus.subscribe(BarEvent)
        async def on_bar(event: BarEvent) -> None:
            await self._on_bar(event)

    async def _on_bar(self, event: BarEvent) -> None:
        symbol = event.symbol
        if not self._is_valid_ohlcv(event):
            await self._emit_violation(symbol, "anomalous_tick",
                f"{symbol}: OHLCV cross-field validation failed")
            return
        if symbol in self._last_bar:
            prev = self._last_bar[symbol]
            interval_td = self._parse_interval(event.interval)
            expected_start = prev.bar_start_time + interval_td
            if event.bar_start_time != expected_start:
                await self._emit_violation(symbol, "bar_gap",
                    f"{symbol}: expected bar at {expected_start}, got {event.bar_start_time}")
        self._last_bar[symbol] = event
        if symbol in self._bar_received:
            self._bar_received[symbol].set()

    def _is_valid_ohlcv(self, e: BarEvent) -> bool:
        return (e.high >= e.low and e.high >= e.open and e.high >= e.close
                and e.low <= e.open and e.low <= e.close and e.volume >= 0)

    async def _emit_violation(self, symbol: str, check: str, message: str) -> None:
        self._halted_symbols.add(symbol)
        await self._bus.publish(SystemEvent(
            kind=SystemEventKind.DATA_QUALITY_VIOLATION,
            message=f"[{check}] {message}",
        ))

    async def _stale_monitor(self, symbol: str, interval_seconds: float) -> None:
        deadline = 2 * interval_seconds
        event = asyncio.Event()
        self._bar_received[symbol] = event
        while True:
            event.clear()
            try:
                async with asyncio.timeout(deadline):
                    await event.wait()
            except TimeoutError:
                await self._emit_violation(symbol, "stale_feed",
                    f"{symbol}: no bar received within {deadline}s (2x interval)")
```

---

### `tests/data/test_events_ext.py` (test, event-driven)

**Analog:** `tests/core/test_events.py` (lines 1-101, read in full)

**Imports pattern** (test_events.py lines 1-18):
```python
import pytest
from datetime import datetime, timezone
from pydantic import ValidationError

from trading_harness.core.events import (
    BarEvent,
    EventType,
    ...
    SystemEvent,
    SystemEventKind,
)
```

**Test class structure** (test_events.py lines 21-58):
```python
class TestBarEvent:
    def test_bar_event_constructs_with_required_fields(self):
        event = BarEvent(
            symbol="BTC/USDT",
            open=50000.0, high=51000.0, low=49000.0, close=50500.0, volume=100.0,
        )
        assert event.symbol == "BTC/USDT"
        assert event.event_type == EventType.BAR

    def test_bar_event_is_frozen(self):
        event = BarEvent(...)
        with pytest.raises((ValidationError, TypeError)):
            event.symbol = "ETH/USDT"  # type: ignore[misc]

    def test_bar_event_json_serializable(self):
        event = BarEvent(...)
        d = event.model_dump()
        assert "timestamp" in d
        json_str = event.model_dump_json()
        assert "BTC/USDT" in json_str

    def test_bar_event_rejects_zero_price(self):
        with pytest.raises(ValidationError):
            BarEvent(symbol="BTC/USDT", open=0.0, ...)
```

**What test_events_ext.py should cover:**
- `TestBarEventExtension`: `interval`, `bar_start_time`, `source` fields present; `bar_start_time` is UTC-aware; naive `bar_start_time` is rejected
- `TestIndicatorEvent`: constructs with `values` dict; frozen; json-serializable
- `TestNewsEvent`: constructs; `published_at` is UTC-aware; frozen
- `TestSystemEventKindDataQualityViolation`: `SystemEventKind.DATA_QUALITY_VIOLATION` enum value exists

---

### `tests/data/test_binance_adapter.py` (test, streaming)

**Analog:** `tests/core/test_bus.py` (async test pattern, lines 39-52)

**Async test function pattern** (test_bus.py lines 39-52):
```python
async def test_subscriber_receives_published_event():
    bus = EventBus()
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    await bus.publish(_make_bar())
    await asyncio.sleep(0.05)
    assert len(received) == 1
    assert received[0].symbol == "BTC/USDT"
```

**pytest-asyncio configuration** (pyproject.toml lines 29-31):
```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
```
All async tests are auto-detected — no `@pytest.mark.asyncio` needed (though it is also used in some Phase 1 tests for explicit marking — both styles work).

**Mock exchange pattern for BinanceAdapter tests** (no analog — use `unittest.mock.AsyncMock`):
```python
from unittest.mock import AsyncMock, patch

async def test_binance_adapter_emits_bar_event():
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()

    # Mock ccxt.pro exchange
    mock_exchange = AsyncMock()
    mock_exchange.watch_ohlcv.side_effect = [
        [[1704067200000, 42000.0, 42100.0, 41900.0, 42050.0, 10.5]],
        asyncio.CancelledError(),  # stop the loop on second call
    ]
    mock_exchange.close = AsyncMock()

    with patch("trading_harness.data.adapters.binance.ccxtpro.binance", return_value=mock_exchange):
        adapter = BinanceAdapter(bus=bus, clock=clock, settings=...)
        with pytest.raises(asyncio.CancelledError):
            await adapter.stream_symbol("BTC/USDT", "1m")

    assert len(received) == 1
    assert received[0].source == "binance"
    assert received[0].interval == "1m"
```

---

### `tests/data/test_alpaca_adapter.py` (test, streaming)

**Analog:** `tests/core/test_bus.py` + `tests/core/test_kill_switch.py`

**conftest.py mock_env fixture for settings in tests** (conftest.py lines 41-46):
```python
@pytest.fixture
def mock_env(monkeypatch):
    monkeypatch.setenv("BINANCE_API_KEY", "test-api-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "test-api-secret")
```
Phase 2 tests should extend `mock_env` (or create a new fixture) that also sets `ALPACA_API_KEY` / `ALPACA_API_SECRET`.

**Test pattern for callback-based adapters** (no exact analog — inject callback directly):
```python
async def test_alpaca_on_bar_emits_bar_event():
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    received = []

    @bus.subscribe(BarEvent)
    async def handler(event: BarEvent):
        received.append(event)

    await bus.start()
    adapter = AlpacaAdapter.__new__(AlpacaAdapter)  # skip __init__ to avoid real stream
    adapter._bus = bus
    adapter._clock = clock

    mock_bar = MagicMock()
    mock_bar.symbol = "AAPL"
    mock_bar.open = Decimal("150.0")
    ...
    mock_bar.timestamp = datetime(2024, 1, 1, tzinfo=timezone.utc)

    await adapter._on_bar(mock_bar)
    await asyncio.sleep(0.05)

    assert len(received) == 1
    assert received[0].source == "alpaca"
```

---

### `tests/data/test_indicator_engine.py` (test, event-driven)

**Analog:** `tests/core/test_bus.py` (subscriber-receives-event pattern)

**Key test pattern — warmup then emit:**
```python
async def test_indicator_values_after_warmup():
    bus = EventBus()
    settings = IndicatorSettings(sma_period=3, rsi_period=3)  # short periods for tests
    engine = IndicatorEngine(bus=bus, settings=settings)
    received = []

    @bus.subscribe(IndicatorEvent)
    async def handler(event: IndicatorEvent):
        received.append(event)

    await bus.start()  # AFTER IndicatorEngine instantiation (Pitfall 5)

    for close in [100.0, 101.0, 102.0, 103.0, 104.0]:  # 5 bars > sma_period=3
        await bus.publish(_make_bar(close=close))
    await asyncio.sleep(0.1)

    assert len(received) > 0
    assert "sma_3" in received[-1].values
    assert "rsi_3" in received[-1].values
    assert "vwap" in received[-1].values
```

---

### `tests/data/test_quality_monitor.py` (test, event-driven)

**Analog:** `tests/core/test_kill_switch.py` (tests that verify SystemEvent emission, lines 65-106)

**Pattern for testing SystemEvent emission:**
```python
@pytest.mark.asyncio
async def test_manual_trigger_halts_bus():
    bus = EventBus()
    ks = KillSwitch(bus)
    await bus.start()
    assert not bus.is_halted
    ks.trigger("manual test trigger")
    assert bus.is_halted
    assert ks.is_triggered
```

**Quality monitor test pattern:**
```python
async def test_anomalous_tick_emits_violation():
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    monitor = DataQualityMonitor(bus=bus, clock=clock)
    system_events = []

    @bus.subscribe(SystemEvent)
    async def handler(event: SystemEvent):
        system_events.append(event)

    await bus.start()
    # Publish a bar where high < low (invalid)
    await bus.publish(BarEvent(
        timestamp=clock.now(), symbol="BTC/USDT",
        open=100.0, high=99.0, low=101.0, close=100.0,  # high < low: invalid
        volume=1.0, interval="1m",
        bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source="binance",
    ))
    await asyncio.sleep(0.05)

    assert len(system_events) == 1
    assert system_events[0].kind == SystemEventKind.DATA_QUALITY_VIOLATION
    assert "anomalous_tick" in system_events[0].message
```

---

## Shared Patterns

### Constructor Dependency Injection
**Source:** `src/trading_harness/core/kill_switch.py` lines 22-30 and 60-74
**Apply to:** All adapter classes, `IndicatorEngine`, `DataQualityMonitor`
```python
def __init__(self, bus: EventBus, clock: Clock, settings: Settings) -> None:
    self._bus = bus
    self._clock = clock
    # ... other private state
```
Rule: `bus`, `clock`, `settings` are always the first three constructor parameters in that order. Store as `self._bus`, `self._clock` with leading underscore (private by convention throughout the codebase).

### Structlog Usage
**Source:** `src/trading_harness/core/bus.py` lines 17-18, 102-107
**Apply to:** All adapter classes, `DataQualityMonitor`
```python
import structlog
logger = structlog.get_logger(__name__)
# ...
logger.warning("event_name_in_snake_case", key1=value1, key2=value2)
logger.error("event_name", exc_info=True)
logger.critical("event_name", reason=reason)
```
Never use `logging.getLogger`. Always `structlog.get_logger(__name__)`. Event name (first positional arg) is always `snake_case`. Never include API key values in log calls.

### EventBus Subscription Pattern
**Source:** `src/trading_harness/core/bus.py` lines 41-57 (decorator definition)
**Source:** `tests/core/test_bus.py` lines 43-47 (usage)
**Apply to:** `IndicatorEngine`, `DataQualityMonitor`
```python
# In __init__, after storing self._bus:
@bus.subscribe(BarEvent)
async def on_bar(event: BarEvent) -> None:
    await self._on_bar(event)
```
The decorator captures `bus` from the enclosing scope at class instantiation time. The inner method `self._on_bar` provides the instance binding. Instantiate subscriber classes BEFORE calling `await bus.start()`.

### UTC-Aware Datetime Rule
**Source:** `src/trading_harness/core/clock.py` lines 44-45, 58-61
**Apply to:** All new event fields (`bar_start_time`, `NewsEvent.published_at`), all `clock.now()` calls
```python
# Correct — UTC-aware
datetime.now(tz=timezone.utc)
datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
self._clock.now()  # always UTC-aware per Clock contract

# Wrong — naive datetime (will raise in SimulatedClock)
datetime.now()
datetime(2024, 1, 1)  # no tzinfo
```

### Frozen Pydantic Event Model
**Source:** `src/trading_harness/core/events.py` lines 25-36
**Apply to:** `IndicatorEvent`, `NewsEvent` (new event models)
```python
class MyEvent(Event):
    model_config = ConfigDict(frozen=True)  # inherited from Event — no need to re-declare
    event_type: EventType = EventType.MY_TYPE  # override with default
    # ... fields with Field(...) validators
```
`Event` already sets `frozen=True` via `ConfigDict`. Subclasses inherit it — do not re-declare `model_config` unless overriding something else. Always use `Field(..., gt=0)` / `Field(..., ge=0)` / `Field(..., min_length=1)` for validated fields.

### Nested Settings Extension
**Source:** `src/trading_harness/config/settings.py` lines 21-43, 85
**Apply to:** `IndicatorSettings` nested model
```python
class IndicatorSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")
    sma_period: int = Field(default=20, gt=0)
    rsi_period: int = Field(default=14, gt=0)
```
Wire via `indicators: IndicatorSettings = Field(default_factory=IndicatorSettings)` in root `Settings`. Access in code as `settings.indicators.sma_period`. Override via `INDICATORS__SMA_PERIOD=20` in `.env`.

### Async Test Pattern
**Source:** `tests/core/test_bus.py` lines 39-52 and `pyproject.toml` lines 29-31
**Apply to:** All tests in `tests/data/`
```python
# asyncio_mode = "auto" in pyproject.toml — async def test functions work without decorator
async def test_something():
    bus = EventBus()
    ...
    await asyncio.sleep(0.05)  # allow consumer tasks to drain
    assert ...

# OR with explicit mark (used in test_kill_switch.py — both styles work):
@pytest.mark.asyncio
async def test_something():
    ...
```
Use `await asyncio.sleep(0.05)` after `publish()` to give consumer tasks time to drain the queue. Use `asyncio.sleep(0.1)` for tests with multiple events or slower consumers.

### conftest.py Fixtures
**Source:** `tests/conftest.py` (lines 14-46)
**Apply to:** All `tests/data/` test files
Available shared fixtures (no import needed):
- `sim_clock` — `SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))`
- `bus` — fresh `EventBus()`
- `mock_env(monkeypatch)` — sets `BINANCE_API_KEY` and `BINANCE_API_SECRET`

Phase 2 tests should extend `mock_env` to also set `ALPACA_API_KEY` and `ALPACA_API_SECRET` (add to conftest.py or use a local fixture in the test file with `monkeypatch.setenv`).

---

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `src/trading_harness/data/adapters/binance.py` | service | streaming | No streaming adapters exist in codebase. Pattern sourced from RESEARCH.md + ccxt.pro docs. |
| `src/trading_harness/data/adapters/alpaca.py` | service | streaming | No streaming adapters exist in codebase. Pattern sourced from RESEARCH.md + alpaca-py docs. |

---

## Metadata

**Analog search scope:** `src/trading_harness/` (all subdirectories), `tests/` (all subdirectories)
**Files scanned:** 10 source files, 5 test files
**Pattern extraction date:** 2026-05-02

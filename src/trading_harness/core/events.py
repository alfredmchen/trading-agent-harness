"""Typed event hierarchy for the trading harness event bus.

All inter-component communication uses these event types.
Events are frozen Pydantic BaseModel instances — immutable and JSON-serializable.

Design choice (Claude's Discretion): pydantic.BaseModel (frozen) over stdlib dataclass.
Rationale: Phase 4 OBS-01 requires JSON serialization of events for reasoning traces;
Pydantic provides this for free via .model_dump() and .model_dump_json().
"""
from datetime import datetime, timezone
from enum import Enum, auto
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EventType(Enum):
    """Canonical event categories. Extend here when new event families are added."""
    BAR = auto()        # OHLCV market data (Phase 2: data pipeline)
    SIGNAL = auto()     # Agent trade signal (Phase 3: agent loop)
    ORDER = auto()      # Order lifecycle (Phase 3: execution)
    SYSTEM = auto()     # Harness lifecycle events (kill switch, startup, etc.)
    INDICATOR = auto()  # Computed indicator value (Phase 2: data pipeline)
    NEWS = auto()       # News headline event (Phase 2: data pipeline)
    PEER_SIGNAL = auto()  # Phase 6: inter-agent peer signal (AGENT-03, D-01)


class Event(BaseModel):
    """Immutable base event. All harness events extend this class.

    Using frozen=True enforces immutability after construction — events are
    value objects; they should never be mutated after creation.
    """
    model_config = ConfigDict(frozen=True)

    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(tz=timezone.utc),
        description="UTC timestamp when the event was created.",
    )
    event_type: EventType


# ---------------------------------------------------------------------------
# Market Data Events (INFRA-01: market data event type)
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Indicator Events (DATA-03: technical indicators delivered as agent inputs)
# ---------------------------------------------------------------------------

class IndicatorEvent(Event):
    """Computed technical indicator values for a single (symbol, interval, bar) tuple.

    Per D-03: emitted by IndicatorEngine after each BarEvent, once warmup is complete.
    """
    event_type: EventType = EventType.INDICATOR
    symbol: str = Field(..., min_length=1)
    interval: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    bar_start_time: datetime = Field(..., description="UTC-aware bar open time this indicator pertains to")
    values: dict[str, float] = Field(..., description="e.g. {'sma_20': 42300.5, 'rsi_14': 58.2, 'vwap': 42100.0}")

    @field_validator("bar_start_time")
    @classmethod
    def _bar_start_time_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("bar_start_time must be timezone-aware (use tzinfo=timezone.utc)")
        return v


# ---------------------------------------------------------------------------
# News Events (DATA-02: news/sentiment with validated timestamps)
# ---------------------------------------------------------------------------

class NewsEvent(Event):
    """News headline event for a single symbol.

    Per D-06: no pre-computed sentiment in Phase 2 — agents derive sentiment from headline text.
    Per D-09: published_at is validated against Clock.now() at adapter boundary; future-dated news is rejected.
    """
    event_type: EventType = EventType.NEWS
    symbol: str = Field(..., min_length=1)
    headline: str = Field(..., min_length=1)
    published_at: datetime = Field(..., description="UTC-aware datetime when news was published")
    source: str = Field(..., min_length=1, description="e.g. 'alpaca', 'stub'")

    @field_validator("published_at")
    @classmethod
    def _published_at_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("published_at must be timezone-aware (use tzinfo=timezone.utc)")
        return v


# ---------------------------------------------------------------------------
# Signal Events (INFRA-01: signal event type)
# ---------------------------------------------------------------------------

class SignalDirection(str, Enum):
    LONG = "long"
    SHORT = "short"
    FLAT = "flat"


class SignalEvent(Event):
    """Structured trade signal produced by an agent."""
    event_type: EventType = EventType.SIGNAL
    symbol: str = Field(..., min_length=1)
    direction: SignalDirection
    size: float = Field(..., gt=0, description="Fractional position size, e.g. 0.1 = 10% of capital")
    rationale: str = Field(..., min_length=1, description="Agent reasoning for this signal")
    agent_id: str = Field(..., min_length=1)


# ---------------------------------------------------------------------------
# Phase 3: Agent Trade Signal and Fill Confirmation (D-04, D-14)
# ---------------------------------------------------------------------------

class TradeSignal(Event):
    """Structured trade signal produced by an LLM agent (D-04).

    direction: BUY | SELL | HOLD
    size: fraction of available capital (0.0–1.0)
    confidence: optional signal weight (0.0–1.0), default 0.5
    timestamp: set by harness via injected Clock, not by agent
    """
    event_type: EventType = EventType.SIGNAL
    symbol: str = Field(..., min_length=1)
    direction: Literal["BUY", "SELL", "HOLD"]
    size: float = Field(..., ge=0.0, le=1.0, description="Fraction of available capital")
    rationale: str = Field(..., min_length=1)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    agent_id: str = Field(..., min_length=1)


class FillEvent(Event):
    """Fill confirmation from the paper broker (D-14)."""
    event_type: EventType = EventType.ORDER
    symbol: str = Field(..., min_length=1)
    direction: Literal["BUY", "SELL"]
    quantity: float = Field(..., gt=0)
    fill_price: float = Field(..., gt=0)


# ---------------------------------------------------------------------------
# Phase 6: Peer Signal (D-01, D-02, D-03, D-04 — AGENT-03)
# ---------------------------------------------------------------------------

class PeerSignalEvent(Event):
    """Peer agent decision broadcast for inter-agent context (Phase 6: AGENT-03).

    Per D-01: published by each AgentLoop after every _decide() call.
    Per D-02: consumed by all other AgentLoop instances and injected as
      context into the next LLM prompt.
    Per D-03: peer signals are CONTEXT ONLY — they never trigger auto-execution.
    Per D-04: one-way broadcast — every agent publishes; every agent subscribes.
      Self-exclusion (Pitfall 4) is enforced in the AgentLoop subscriber, not here.

    Security (T-03-16 extension): rationale is rendered as a labeled prompt
    section, not as system instructions. SYSTEM_PROMPT explicitly states peer
    context must not be auto-executed.
    """
    event_type: EventType = EventType.PEER_SIGNAL
    agent_id: str = Field(..., min_length=1, description="Publishing agent's ID (D-01)")
    symbol: str = Field(..., min_length=1)
    direction: Literal["BUY", "SELL", "HOLD"]
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    rationale: str = Field(..., min_length=1, description="Full rationale from agent decision (D-01)")


# ---------------------------------------------------------------------------
# Order Events (INFRA-01: order event type)
# ---------------------------------------------------------------------------

class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderEvent(Event):
    """Order lifecycle event — created when an approved signal becomes an order."""
    event_type: EventType = EventType.ORDER
    order_id: str = Field(..., min_length=1)
    symbol: str = Field(..., min_length=1)
    side: OrderSide
    quantity: float = Field(..., gt=0)
    price: Optional[float] = Field(default=None, description="None = market order")


# ---------------------------------------------------------------------------
# System Events (INFRA-01: system event type)
# ---------------------------------------------------------------------------

class SystemEventKind(str, Enum):
    STARTUP = "startup"
    SHUTDOWN = "shutdown"
    KILL_SWITCH_TRIGGERED = "kill_switch_triggered"
    CIRCUIT_BREAKER_TRIGGERED = "circuit_breaker_triggered"
    DATA_QUALITY_VIOLATION = "data_quality_violation"
    RISK_VIOLATION = "risk_violation"
    POSITION_RECONCILIATION = "position_reconciliation"  # Phase 5: D-12


class SystemEvent(Event):
    """Harness lifecycle and safety events."""
    event_type: EventType = EventType.SYSTEM
    kind: SystemEventKind
    message: str = Field(default="", description="Human-readable detail")

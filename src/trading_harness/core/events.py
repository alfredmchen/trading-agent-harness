"""Typed event hierarchy for the trading harness event bus.

All inter-component communication uses these event types.
Events are frozen Pydantic BaseModel instances — immutable and JSON-serializable.

Design choice (Claude's Discretion): pydantic.BaseModel (frozen) over stdlib dataclass.
Rationale: Phase 4 OBS-01 requires JSON serialization of events for reasoning traces;
Pydantic provides this for free via .model_dump() and .model_dump_json().
"""
from datetime import datetime, timezone
from enum import Enum, auto
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class EventType(Enum):
    """Canonical event categories. Extend here when new event families are added."""
    BAR = auto()        # OHLCV market data (Phase 2: data pipeline)
    SIGNAL = auto()     # Agent trade signal (Phase 3: agent loop)
    ORDER = auto()      # Order lifecycle (Phase 3: execution)
    SYSTEM = auto()     # Harness lifecycle events (kill switch, startup, etc.)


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


class SystemEvent(Event):
    """Harness lifecycle and safety events."""
    event_type: EventType = EventType.SYSTEM
    kind: SystemEventKind
    message: str = Field(default="", description="Human-readable detail")

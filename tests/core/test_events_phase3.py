"""Phase 3 tests for TradeSignal, FillEvent, and SystemEventKind.RISK_VIOLATION.

TDD Wave 0: tests written first (RED), then events.py extended (GREEN).
"""
import pytest
from datetime import datetime, timezone
from pydantic import ValidationError

from trading_harness.core.events import (
    TradeSignal,
    FillEvent,
    SystemEventKind,
    SignalEvent,
    EventType,
)


def _trade_signal_kwargs(**overrides):
    """Helper to build valid TradeSignal kwargs."""
    base = dict(
        symbol="BTC/USDT",
        direction="BUY",
        size=0.1,
        rationale="RSI oversold, SMA uptrend",
        confidence=0.75,
        agent_id="test-agent",
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )
    base.update(overrides)
    return base


def _fill_event_kwargs(**overrides):
    """Helper to build valid FillEvent kwargs."""
    base = dict(
        symbol="BTC/USDT",
        direction="BUY",
        quantity=0.5,
        fill_price=50000.0,
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# TradeSignal tests
# ---------------------------------------------------------------------------

def test_trade_signal_valid_buy():
    """TradeSignal with valid BUY direction constructs successfully."""
    signal = TradeSignal(**_trade_signal_kwargs(direction="BUY"))
    assert signal.symbol == "BTC/USDT"
    assert signal.direction == "BUY"
    assert signal.size == 0.1
    assert signal.event_type == EventType.SIGNAL


def test_trade_signal_valid_sell():
    """TradeSignal with valid SELL direction constructs successfully."""
    signal = TradeSignal(**_trade_signal_kwargs(direction="SELL"))
    assert signal.direction == "SELL"


def test_trade_signal_valid_hold():
    """TradeSignal with valid HOLD direction constructs successfully."""
    signal = TradeSignal(**_trade_signal_kwargs(direction="HOLD", size=0.0))
    assert signal.direction == "HOLD"


def test_trade_signal_default_confidence():
    """TradeSignal defaults confidence to 0.5 when not provided."""
    kwargs = _trade_signal_kwargs()
    del kwargs["confidence"]
    signal = TradeSignal(**kwargs)
    assert signal.confidence == 0.5


def test_trade_signal_rejects_oversized():
    """TradeSignal rejects size=1.5 (exceeds le=1.0 constraint)."""
    with pytest.raises(ValidationError):
        TradeSignal(**_trade_signal_kwargs(size=1.5))


def test_trade_signal_rejects_negative_size():
    """TradeSignal rejects size=-0.1 (violates ge=0.0 constraint)."""
    with pytest.raises(ValidationError):
        TradeSignal(**_trade_signal_kwargs(size=-0.1))


def test_trade_signal_rejects_legacy_direction():
    """TradeSignal rejects direction='long' (legacy SignalDirection enum value forbidden)."""
    with pytest.raises(ValidationError):
        TradeSignal(**_trade_signal_kwargs(direction="long"))


def test_trade_signal_rejects_short_direction():
    """TradeSignal rejects direction='short' (legacy SignalDirection enum value forbidden)."""
    with pytest.raises(ValidationError):
        TradeSignal(**_trade_signal_kwargs(direction="short"))


def test_trade_signal_is_frozen():
    """TradeSignal is immutable — assigning to size raises ValidationError."""
    signal = TradeSignal(**_trade_signal_kwargs())
    with pytest.raises(ValidationError):
        signal.size = 0.5  # type: ignore[misc]


def test_trade_signal_rejects_invalid_confidence():
    """TradeSignal rejects confidence > 1.0."""
    with pytest.raises(ValidationError):
        TradeSignal(**_trade_signal_kwargs(confidence=1.5))


def test_trade_signal_size_zero_valid():
    """TradeSignal accepts size=0.0 (valid for HOLD direction)."""
    signal = TradeSignal(**_trade_signal_kwargs(size=0.0))
    assert signal.size == 0.0


def test_trade_signal_size_one_valid():
    """TradeSignal accepts size=1.0 (boundary value — valid)."""
    signal = TradeSignal(**_trade_signal_kwargs(size=1.0))
    assert signal.size == 1.0


# ---------------------------------------------------------------------------
# FillEvent tests
# ---------------------------------------------------------------------------

def test_fill_event_valid_buy():
    """FillEvent with valid BUY direction constructs successfully."""
    fill = FillEvent(**_fill_event_kwargs(direction="BUY"))
    assert fill.symbol == "BTC/USDT"
    assert fill.direction == "BUY"
    assert fill.quantity == 0.5
    assert fill.fill_price == 50000.0
    assert fill.event_type == EventType.ORDER


def test_fill_event_valid_sell():
    """FillEvent with valid SELL direction constructs successfully."""
    fill = FillEvent(**_fill_event_kwargs(direction="SELL"))
    assert fill.direction == "SELL"


def test_fill_event_rejects_zero_quantity():
    """FillEvent rejects quantity <= 0 (gt=0 constraint)."""
    with pytest.raises(ValidationError):
        FillEvent(**_fill_event_kwargs(quantity=0.0))


def test_fill_event_rejects_negative_quantity():
    """FillEvent rejects negative quantity."""
    with pytest.raises(ValidationError):
        FillEvent(**_fill_event_kwargs(quantity=-1.0))


def test_fill_event_rejects_zero_fill_price():
    """FillEvent rejects fill_price <= 0 (gt=0 constraint)."""
    with pytest.raises(ValidationError):
        FillEvent(**_fill_event_kwargs(fill_price=0.0))


def test_fill_event_rejects_hold_direction():
    """FillEvent rejects HOLD direction (only BUY/SELL allowed)."""
    with pytest.raises(ValidationError):
        FillEvent(**_fill_event_kwargs(direction="HOLD"))


# ---------------------------------------------------------------------------
# SystemEventKind.RISK_VIOLATION tests
# ---------------------------------------------------------------------------

def test_system_event_kind_risk_violation_exists():
    """SystemEventKind.RISK_VIOLATION exists with value 'risk_violation'."""
    assert SystemEventKind.RISK_VIOLATION == "risk_violation"
    assert SystemEventKind.RISK_VIOLATION.value == "risk_violation"


# ---------------------------------------------------------------------------
# Coexistence: SignalEvent must still exist (A3 — bus routes by Python type)
# ---------------------------------------------------------------------------

def test_signal_event_still_exists():
    """SignalEvent class must be preserved — coexists with TradeSignal per A3."""
    from trading_harness.core.events import SignalEvent, SignalDirection
    signal = SignalEvent(
        symbol="BTC/USDT",
        direction=SignalDirection.LONG,
        size=0.1,
        rationale="test",
        agent_id="test",
    )
    assert signal.event_type == EventType.SIGNAL

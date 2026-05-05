"""Tests for trading_harness.core.events.

TDD plan: write all tests first; run pytest to confirm RED; implement events.py; confirm GREEN.
"""
import pytest
from datetime import datetime, timezone
from pydantic import ValidationError

from trading_harness.core.events import (
    BarEvent,
    EventType,
    OrderEvent,
    OrderSide,
    SignalDirection,
    SignalEvent,
    SystemEvent,
    SystemEventKind,
)


def _bar_kwargs(**overrides):
    """Helper to build valid BarEvent kwargs (Phase 2: includes interval, bar_start_time, source)."""
    base = dict(
        symbol="BTC/USDT",
        open=50000.0, high=51000.0, low=49000.0, close=50500.0, volume=100.0,
        interval="1m",
        bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source="test",
    )
    base.update(overrides)
    return base


class TestBarEvent:
    def test_bar_event_constructs_with_required_fields(self):
        event = BarEvent(**_bar_kwargs())
        assert event.symbol == "BTC/USDT"
        assert event.event_type == EventType.BAR

    def test_bar_event_has_utc_timestamp(self):
        event = BarEvent(**_bar_kwargs(symbol="ETH/USDT", open=3000.0, high=3100.0, low=2900.0, close=3050.0, volume=50.0))
        assert event.timestamp.tzinfo is not None
        assert event.timestamp.tzinfo.utcoffset(event.timestamp).total_seconds() == 0

    def test_bar_event_is_frozen(self):
        event = BarEvent(**_bar_kwargs())
        with pytest.raises((ValidationError, TypeError)):
            event.symbol = "ETH/USDT"  # type: ignore[misc]

    def test_bar_event_json_serializable(self):
        event = BarEvent(**_bar_kwargs())
        d = event.model_dump()
        assert d["symbol"] == "BTC/USDT"
        assert "timestamp" in d
        json_str = event.model_dump_json()
        assert "BTC/USDT" in json_str

    def test_bar_event_rejects_zero_price(self):
        with pytest.raises(ValidationError):
            BarEvent(**_bar_kwargs(open=0.0))

    def test_bar_event_rejects_empty_symbol(self):
        with pytest.raises(ValidationError):
            BarEvent(**_bar_kwargs(symbol=""))


class TestSignalEvent:
    def test_signal_event_constructs(self):
        event = SignalEvent(
            symbol="AAPL",
            direction=SignalDirection.LONG,
            size=0.1,
            rationale="RSI oversold",
            agent_id="agent-001",
        )
        assert event.event_type == EventType.SIGNAL
        assert event.direction == SignalDirection.LONG

    def test_signal_event_is_frozen(self):
        event = SignalEvent(symbol="AAPL", direction=SignalDirection.LONG, size=0.1, rationale="x", agent_id="a")
        with pytest.raises((ValidationError, TypeError)):
            event.symbol = "GOOG"  # type: ignore[misc]


class TestOrderEvent:
    def test_order_event_constructs_market_order(self):
        event = OrderEvent(order_id="ord-001", symbol="BTC/USDT", side=OrderSide.BUY, quantity=0.5)
        assert event.event_type == EventType.ORDER
        assert event.price is None

    def test_order_event_constructs_limit_order(self):
        event = OrderEvent(order_id="ord-002", symbol="BTC/USDT", side=OrderSide.SELL, quantity=0.5, price=50000.0)
        assert event.price == 50000.0


class TestSystemEvent:
    def test_system_event_kill_switch_kind(self):
        event = SystemEvent(kind=SystemEventKind.KILL_SWITCH_TRIGGERED, message="manual trigger")
        assert event.event_type == EventType.SYSTEM
        assert event.kind == SystemEventKind.KILL_SWITCH_TRIGGERED


class TestEventTypeDistinctness:
    def test_all_four_event_types_are_distinct(self):
        types = {EventType.BAR, EventType.SIGNAL, EventType.ORDER, EventType.SYSTEM}
        assert len(types) == 4


def test_position_reconciliation_kind():
    """Phase 5 D-12: SystemEventKind has POSITION_RECONCILIATION member."""
    from trading_harness.core.events import SystemEventKind
    assert SystemEventKind.POSITION_RECONCILIATION.value == "position_reconciliation"

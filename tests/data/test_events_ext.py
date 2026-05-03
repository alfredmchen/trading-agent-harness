"""Tests for Phase 2 event extensions: BarEvent extension, IndicatorEvent, NewsEvent, DATA_QUALITY_VIOLATION.

TDD Wave 0 (RED state): Write all tests first; run pytest to confirm RED;
implement events.py extensions (Task 3) to turn GREEN.
"""
import pytest
from datetime import datetime, timezone
from pydantic import ValidationError

from trading_harness.core.events import (
    BarEvent,
    EventType,
    IndicatorEvent,
    NewsEvent,
    SystemEventKind,
)


def _ok_bar_kwargs():
    return dict(
        symbol="BTC/USDT",
        open=50000.0, high=51000.0, low=49000.0, close=50500.0, volume=100.0,
        interval="1m",
        bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source="binance",
    )


class TestBarEventExtension:
    def test_bar_event_accepts_new_fields(self):
        event = BarEvent(**_ok_bar_kwargs())
        assert event.interval == "1m"
        assert event.bar_start_time == datetime(2024, 1, 1, tzinfo=timezone.utc)
        assert event.source == "binance"

    def test_bar_event_rejects_naive_bar_start_time(self):
        kwargs = _ok_bar_kwargs()
        kwargs["bar_start_time"] = datetime(2024, 1, 1)  # naive — no tzinfo
        with pytest.raises(ValidationError):
            BarEvent(**kwargs)

    def test_bar_event_rejects_empty_interval(self):
        kwargs = _ok_bar_kwargs()
        kwargs["interval"] = ""
        with pytest.raises(ValidationError):
            BarEvent(**kwargs)

    def test_bar_event_rejects_empty_source(self):
        kwargs = _ok_bar_kwargs()
        kwargs["source"] = ""
        with pytest.raises(ValidationError):
            BarEvent(**kwargs)

    def test_bar_event_extension_is_frozen(self):
        event = BarEvent(**_ok_bar_kwargs())
        with pytest.raises((ValidationError, TypeError)):
            event.source = "alpaca"  # type: ignore[misc]


class TestIndicatorEvent:
    def test_indicator_event_constructs(self):
        event = IndicatorEvent(
            symbol="BTC/USDT",
            interval="1m",
            source="binance",
            bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
            values={"sma_20": 42300.5, "rsi_14": 58.2, "vwap": 42100.0},
        )
        assert event.event_type == EventType.INDICATOR

    def test_indicator_event_rejects_naive_bar_start_time(self):
        with pytest.raises(ValidationError):
            IndicatorEvent(
                symbol="BTC/USDT",
                interval="1m",
                source="binance",
                bar_start_time=datetime(2024, 1, 1),  # naive
                values={"sma_20": 42300.5},
            )

    def test_indicator_event_is_frozen(self):
        event = IndicatorEvent(
            symbol="BTC/USDT",
            interval="1m",
            source="binance",
            bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
            values={"sma_20": 42300.5},
        )
        with pytest.raises((ValidationError, TypeError)):
            event.symbol = "ETH/USDT"  # type: ignore[misc]

    def test_indicator_event_json_serializable(self):
        event = IndicatorEvent(
            symbol="BTC/USDT",
            interval="1m",
            source="binance",
            bar_start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
            values={"sma_20": 42300.5, "rsi_14": 58.2, "vwap": 42100.0},
        )
        json_str = event.model_dump_json()
        assert "sma_20" in json_str


class TestNewsEvent:
    def test_news_event_constructs(self):
        event = NewsEvent(
            symbol="AAPL",
            headline="Apple beats earnings",
            published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            source="alpaca",
        )
        assert event.event_type == EventType.NEWS

    def test_news_event_rejects_naive_published_at(self):
        with pytest.raises(ValidationError):
            NewsEvent(
                symbol="AAPL",
                headline="Apple beats earnings",
                published_at=datetime(2024, 1, 1),  # naive
                source="alpaca",
            )

    def test_news_event_rejects_empty_headline(self):
        with pytest.raises(ValidationError):
            NewsEvent(
                symbol="AAPL",
                headline="",
                published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                source="alpaca",
            )

    def test_news_event_is_frozen(self):
        event = NewsEvent(
            symbol="AAPL",
            headline="Apple beats earnings",
            published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            source="alpaca",
        )
        with pytest.raises((ValidationError, TypeError)):
            event.headline = "changed"  # type: ignore[misc]


class TestSystemEventKindExtension:
    def test_data_quality_violation_value(self):
        assert SystemEventKind.DATA_QUALITY_VIOLATION.value == "data_quality_violation"


class TestEventTypeExtension:
    def test_indicator_and_news_event_types_exist(self):
        assert EventType.INDICATOR in EventType
        assert EventType.NEWS in EventType

"""Tests for trading_harness.core.clock.

TDD plan: write all tests first; run pytest to confirm RED; implement clock.py; confirm GREEN.
Covers INFRA-02: unified clock abstraction, same consumer code for live and simulated time.
"""
import asyncio
import time
import pytest
from datetime import datetime, timedelta, timezone

from trading_harness.core.clock import Clock, LiveClock, SimulatedClock


_START = datetime(2024, 1, 1, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# LiveClock
# ---------------------------------------------------------------------------

class TestLiveClock:
    def test_now_returns_utc_aware_datetime(self):
        clock = LiveClock()
        t = clock.now()
        assert isinstance(t, datetime)
        assert t.tzinfo is not None
        assert t.utcoffset().total_seconds() == 0

    def test_now_is_monotonically_nondecreasing(self):
        clock = LiveClock()
        t1 = clock.now()
        t2 = clock.now()
        assert t2 >= t1

    async def test_sleep_uses_real_wall_time(self):
        clock = LiveClock()
        wall_start = time.monotonic()
        await clock.sleep(0.05)
        elapsed = time.monotonic() - wall_start
        # Allow 20ms tolerance for CI jitter
        assert elapsed >= 0.04, f"Expected >= 0.04s elapsed, got {elapsed:.3f}s"


# ---------------------------------------------------------------------------
# SimulatedClock
# ---------------------------------------------------------------------------

class TestSimulatedClock:
    def test_now_returns_start_time(self):
        clock = SimulatedClock(start=_START)
        assert clock.now() == _START

    def test_now_without_explicit_start_returns_default(self):
        """Default start is 2024-01-01T00:00:00Z."""
        clock = SimulatedClock()
        assert clock.now().tzinfo is not None

    def test_advance_moves_time_forward(self):
        clock = SimulatedClock(start=_START)
        clock.advance(timedelta(hours=1))
        expected = _START + timedelta(hours=1)
        assert clock.now() == expected

    def test_advance_accumulates(self):
        clock = SimulatedClock(start=_START)
        clock.advance(timedelta(minutes=30))
        clock.advance(timedelta(minutes=30))
        assert clock.now() == _START + timedelta(hours=1)

    async def test_sleep_advances_clock_not_wall_time(self):
        clock = SimulatedClock(start=_START)
        wall_start = time.monotonic()
        await clock.sleep(3600.0)  # 1 hour simulated
        elapsed_wall = time.monotonic() - wall_start
        # Wall time must be near-instant (< 0.1s)
        assert elapsed_wall < 0.1, f"SimulatedClock.sleep() should be instant, took {elapsed_wall:.3f}s"
        # Simulated time advanced by 3600s
        assert clock.now() == _START + timedelta(seconds=3600)

    def test_set_time_jumps_to_target(self):
        clock = SimulatedClock(start=_START)
        target = datetime(2025, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
        clock.set_time(target)
        assert clock.now() == target

    def test_set_time_then_advance(self):
        clock = SimulatedClock(start=_START)
        target = datetime(2025, 1, 1, tzinfo=timezone.utc)
        clock.set_time(target)
        clock.advance(timedelta(days=1))
        assert clock.now() == target + timedelta(days=1)


# ---------------------------------------------------------------------------
# Polymorphism — same consumer code works with both clock types
# ---------------------------------------------------------------------------

class TestClockPolymorphism:
    def _consume_clock(self, clock: Clock) -> datetime:
        """A function that accepts any Clock — verifies the ABC works."""
        return clock.now()

    def test_live_clock_satisfies_clock_abc(self):
        result = self._consume_clock(LiveClock())
        assert isinstance(result, datetime)

    def test_simulated_clock_satisfies_clock_abc(self):
        result = self._consume_clock(SimulatedClock(start=_START))
        assert result == _START

    def test_both_clocks_return_aware_datetime(self):
        for clock in [LiveClock(), SimulatedClock(start=_START)]:
            t = clock.now()
            assert t.tzinfo is not None, f"{type(clock).__name__}.now() returned naive datetime"


# ---------------------------------------------------------------------------
# conftest sim_clock fixture integration
# ---------------------------------------------------------------------------

async def test_sim_clock_fixture_starts_at_2024(sim_clock: SimulatedClock):
    """Verify the shared conftest sim_clock fixture provides the expected start time."""
    assert sim_clock.now() == datetime(2024, 1, 1, tzinfo=timezone.utc)

"""Clock abstraction for the trading harness.

Design (INFRA-02, Claude's Discretion):
- Clock ABC with now() + sleep() — single interface for all components
- LiveClock: wraps datetime.now(tz=UTC) + asyncio.sleep() — production use
- SimulatedClock: holds mutable _now, sleep() advances time instantly — tests + backtest replay
- advance(delta) on SimulatedClock — for manual time control in tests
- set_time(t) on SimulatedClock — jump to arbitrary timestamp in test setup

Rule: No component in trading_harness may call bare datetime.now or time.time directly.
All time access goes through an injected Clock instance. Enforced at code review time.
"""
import asyncio
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone


class Clock(ABC):
    """Abstract clock. Inject this into all components that need the current time.

    Using an injected Clock instead of calling datetime.now directly:
    - Makes components testable with SimulatedClock (no real time passing)
    - Makes backtest replay possible — SimulatedClock advances per bar (BACK-01, v2)
    - Makes the same agent code run identically in paper and live modes (INFRA-02)
    """

    @abstractmethod
    def now(self) -> datetime:
        """Return current time as a UTC-aware datetime."""
        ...

    @abstractmethod
    async def sleep(self, seconds: float) -> None:
        """Async sleep.
        LiveClock: real wall-clock sleep via asyncio.sleep().
        SimulatedClock: instant — advances _now by `seconds`.
        """
        ...


class LiveClock(Clock):
    """Production clock — wraps OS wall time and asyncio.sleep()."""

    def now(self) -> datetime:
        return datetime.now(tz=timezone.utc)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class SimulatedClock(Clock):
    """Controllable clock for testing and future backtest replay (BACK-01).

    All mutating methods are synchronous — no concurrency safety needed
    because simulated clocks are test-local and single-threaded.
    """

    def __init__(self, start: datetime | None = None) -> None:
        start = start or datetime(2024, 1, 1, tzinfo=timezone.utc)
        if start.tzinfo is None:
            raise ValueError("SimulatedClock requires a timezone-aware datetime (use tzinfo=timezone.utc)")
        self._now: datetime = start

    def now(self) -> datetime:
        return self._now

    async def sleep(self, seconds: float) -> None:
        """Advance time by `seconds` without blocking real wall time."""
        self._now += timedelta(seconds=seconds)

    def advance(self, delta: timedelta) -> None:
        """Manually advance time by `delta`. Used in test setup and backtest replay."""
        self._now += delta

    def set_time(self, t: datetime) -> None:
        """Jump to an arbitrary timestamp. Used in test setup."""
        if t.tzinfo is None:
            raise ValueError("SimulatedClock requires a timezone-aware datetime (use tzinfo=timezone.utc)")
        self._now = t

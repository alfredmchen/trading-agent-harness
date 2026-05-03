"""In-memory circuit breaker state counters.

Design (D-12): RiskState tracks current drawdown and today's realized loss.
Resets on process restart (persistence deferred — no real trades in Phase 1).
"""
from dataclasses import dataclass, field
from datetime import date
from typing import Callable


# Patchable date factory for testing (see test_kill_switch.py::test_reset_daily_resets_on_new_day)
_today: Callable[[], date] = date.today


@dataclass
class RiskState:
    """Mutable in-memory state for circuit breaker thresholds.

    Updated by the execution layer when fills and P&L events arrive (Phase 3+).
    Read by CircuitBreakerMiddleware before every publish().
    """
    current_drawdown_pct: float = 0.0
    """Current peak-to-trough drawdown as a fraction (0.05 = 5%). Updated on each fill."""

    daily_loss_usd: float = 0.0
    """Cumulative realized loss in USD for today. Reset at midnight."""

    _reset_date: date = field(default_factory=_today, repr=False)

    def reset_daily_if_new_day(self) -> None:
        """Reset daily_loss_usd if the calendar date has changed.

        Called at the start of every CircuitBreakerMiddleware.publish() to ensure
        the daily loss counter is always relative to today.
        """
        today = _today()
        if today != self._reset_date:
            self.daily_loss_usd = 0.0
            self._reset_date = today

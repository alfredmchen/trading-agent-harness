"""Kill switch and circuit breaker middleware.

Design (D-11, D-12, D-13):
- KillSwitch wraps EventBus.halt() with a trigger log and idempotency guard
- CircuitBreakerMiddleware is the ONLY external caller of bus.publish() from outside core/
  All components that emit events must use CircuitBreakerMiddleware.publish(), not bus.publish()

Threat mitigation:
- T-02-01: bus.halt() is internal; only KillSwitch.trigger() crosses the boundary
- All risk thresholds are checked in pure Python before any event is delivered (INFRA-03)
"""
import logging

import structlog

from trading_harness.core.bus import EventBus
from trading_harness.core.risk_state import RiskState

logger = structlog.get_logger(__name__)


class KillSwitch:
    """Halts the EventBus and logs a critical-level entry.

    Trigger paths (INFRA-03):
    1. Manual: operator calls kill_switch.trigger("manual")
    2. Max drawdown: CircuitBreakerMiddleware calls trigger() when threshold breached
    3. Daily loss limit: CircuitBreakerMiddleware calls trigger() when threshold breached
    """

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

    @property
    def is_triggered(self) -> bool:
        return self._triggered


class CircuitBreakerMiddleware:
    """Wraps bus.publish() with risk threshold checks.

    This is the single approved path for all external publish() calls.
    Components outside of trading_harness.core must use this, not bus.publish() directly.

    Checks (in order, per D-12/D-13):
    1. Reset daily loss counter if new calendar day
    2. Check max drawdown >= MAX_DRAWDOWN_PCT → trigger kill switch + drop event
    3. Check daily loss >= DAILY_LOSS_LIMIT_USD → trigger kill switch + drop event
    4. Forward event to bus.publish()
    """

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
        self._kill_switch = kill_switch
        self._max_drawdown_pct = max_drawdown_pct
        self._daily_loss_limit_usd = daily_loss_limit_usd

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

        await self._bus.publish(event)

"""RiskEngine — pure Python hard-rule enforcement (RISK-01, D-09, D-10, D-11).

Invoked synchronously by the agent graph. Never delegates risk decisions to LLM.
Daily loss halt triggers KillSwitch; per-trade and position caps raise without halting.

Threat mitigations:
- T-03-07: Pure Python; no LLM involvement (D-11); deterministic comparisons against settings.risk.*
- T-03-08: structlog at WARNING for violations; never log full portfolio at INFO (V7)
- T-03-11: RiskEngine triggers kill_switch BEFORE raising (Pattern 5 ordering — Pitfall 4)
"""
from typing import Protocol

import structlog

from trading_harness.config.settings import RiskSettings
from trading_harness.core.events import TradeSignal
from trading_harness.core.kill_switch import KillSwitch

logger = structlog.get_logger(__name__)


class RiskViolationError(Exception):
    """Raised when a TradeSignal violates a hard risk rule (D-10)."""


class PortfolioState(Protocol):
    """Read-only view of portfolio state required by RiskEngine."""

    @property
    def daily_loss_pct(self) -> float:
        """Fraction of portfolio lost today (0.0–1.0)."""
        ...

    def position_pct(self, symbol: str) -> float:
        """Fraction of portfolio allocated to this symbol (0.0–1.0)."""
        ...


class RiskEngine:
    """Hard-rule risk enforcement (D-09, D-11).

    Three hard rules checked in order:
    1. Daily loss halt — triggers KillSwitch (D-10) BEFORE raising (Pitfall 4 mitigation)
    2. Per-trade cap — raises without touching kill switch
    3. Position cap — raises without touching kill switch

    HOLD signals bypass all checks (D-05).
    """

    def __init__(self, settings: RiskSettings, kill_switch: KillSwitch) -> None:
        self._max_position_pct = settings.max_position_pct
        self._max_trade_size = settings.max_trade_size
        self._daily_loss_pct = settings.daily_loss_pct
        self._kill_switch = kill_switch

    def check(self, signal: TradeSignal, portfolio: PortfolioState) -> None:
        """Raise RiskViolationError if signal violates any hard rule.

        HOLD signals always pass (D-05). Daily loss halt triggers KillSwitch (D-10).

        Order of checks (Pitfall 4):
        1. Daily loss halt is checked FIRST so kill_switch.trigger() is called
           before raising — the SystemEvent(RISK_VIOLATION) publish path completes.
        2. Per-trade cap
        3. Position cap

        Args:
            signal: The TradeSignal to validate.
            portfolio: Read-only portfolio state snapshot.

        Raises:
            RiskViolationError: If any hard rule is violated.
        """
        # D-05: HOLD signals pass unchanged — no position or size checks
        if signal.direction == "HOLD":
            return

        # Daily loss halt FIRST: trigger kill switch BEFORE raising (Pitfall 4 / T-03-11)
        if portfolio.daily_loss_pct >= self._daily_loss_pct:
            reason = (
                f"daily_loss halt: {portfolio.daily_loss_pct:.2%} "
                f">= limit {self._daily_loss_pct:.2%}"
            )
            logger.warning("risk_daily_loss_halt", reason=reason)
            self._kill_switch.trigger(reason)
            raise RiskViolationError("daily loss halt triggered — kill switch engaged")

        # Per-trade size cap (D-09)
        if signal.size > self._max_trade_size:
            msg = (
                f"per-trade cap: size={signal.size:.2%} "
                f"> limit={self._max_trade_size:.2%}"
            )
            logger.warning("risk_per_trade_cap", symbol=signal.symbol, size=signal.size)
            raise RiskViolationError(msg)

        # Position cap: existing + new must not exceed max_position_pct (D-09)
        existing = portfolio.position_pct(signal.symbol)
        if existing + signal.size > self._max_position_pct:
            msg = (
                f"position cap: current={existing:.2%} + new={signal.size:.2%} "
                f"> limit={self._max_position_pct:.2%}"
            )
            logger.warning("risk_position_cap", symbol=signal.symbol)
            raise RiskViolationError(msg)

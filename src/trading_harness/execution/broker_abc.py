"""BrokerABC — abstract base class for all broker implementations (Phase 5: D-02, RISK-03).

PaperBroker, AlpacaLiveBroker, and BinanceLiveBroker all implement this.
TradingPipeline is typed as BrokerABC — enforces config-only swap (D-01) at the type level.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from trading_harness.core.events import FillEvent, TradeSignal

if TYPE_CHECKING:
    from trading_harness.execution.paper_broker import Position, PortfolioStateImpl


class BrokerABC(ABC):
    """Abstract base class for all broker implementations.

    Required methods:
      - fill(signal, mid_price) -> FillEvent | None
      - get_positions() -> dict[str, Position]
      - get_portfolio_state() -> PortfolioStateImpl  (RiskEngine consumer)

    Optional lifecycle hooks (default no-op):
      - start() / stop() / reconcile()
    """

    @abstractmethod
    async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
        """Submit or simulate a fill. Returns FillEvent or None (HOLD/reject)."""

    @abstractmethod
    def get_positions(self) -> "dict[str, Position]":
        """Return current harness-internal position map."""

    @abstractmethod
    def get_portfolio_state(self) -> "PortfolioStateImpl":
        """Return PortfolioState snapshot for RiskEngine.check() consumption.

        RiskEngine is typed against PortfolioState protocol (risk/engine.py:26).
        Concrete return type is PortfolioStateImpl from paper_broker.
        """

    async def start(self) -> None:
        """Optional lifecycle hook — called by TradingPipeline.start()."""
        return None

    async def stop(self) -> None:
        """Optional lifecycle hook — called by TradingPipeline.stop()."""
        return None

    async def reconcile(self) -> None:
        """Optional startup reconciliation — called before agent loop begins.

        Default no-op; only live brokers override (D-13: paper mode skips).
        """
        return None

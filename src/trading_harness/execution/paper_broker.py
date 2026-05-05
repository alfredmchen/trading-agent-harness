"""PaperBroker — simulated fills with 5 bps slippage (RISK-02, D-12, D-13, D-14).

Fills are simulated in-process with deterministic slippage. No network calls.
Positions are tracked in-memory. FillEvent is published to the bus after each fill.
PaperBroker subscribes to BarEvent at construction time to keep latest_price current (Pitfall 5).

Threat mitigations:
- T-03-09: SLIPPAGE_BPS hardcoded module constant (D-12); no runtime override path
- T-03-10: BarEvent subscriber exception isolation handled by bus._consume (Pitfall 5 / D-07)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import structlog

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import BarEvent, FillEvent, TradeSignal
from trading_harness.execution.broker_abc import BrokerABC
from trading_harness.risk.engine import PortfolioState

if TYPE_CHECKING:
    pass

logger = structlog.get_logger(__name__)

# D-12: fixed 5 bps slippage — not configurable at runtime (T-03-09)
SLIPPAGE_BPS = 5

# Phase 3 default initial capital (configurable via Settings in a later phase)
INITIAL_CAPITAL = 100_000.0


@dataclass
class Position:
    """Mutable in-memory position for a single symbol (D-13).

    avg_entry_price is the quantity-weighted average of all BUY fill prices.
    latest_price is updated on every BarEvent for this symbol.
    """
    symbol: str
    quantity: float
    avg_entry_price: float
    latest_price: float

    @property
    def unrealized_pnl(self) -> float:
        """Unrealized P&L = (latest_price - avg_entry_price) * quantity."""
        return (self.latest_price - self.avg_entry_price) * self.quantity


@dataclass
class PortfolioStateImpl:
    """Snapshot of portfolio state satisfying the PortfolioState protocol.

    Constructed by PaperBroker.get_portfolio_state() for RiskEngine consumption.
    Immutable snapshot — does not update as fills happen after construction.
    """
    _positions: dict[str, Position] = field(default_factory=dict)
    _portfolio_value: float = INITIAL_CAPITAL
    _realized_pnl_today: float = 0.0

    @property
    def daily_loss_pct(self) -> float:
        """Daily realized loss as a fraction of initial capital (0.0–1.0).

        Positive means loss (capital decreased today).
        """
        if self._portfolio_value <= 0:
            return 1.0
        loss = max(0.0, -self._realized_pnl_today)
        return loss / self._portfolio_value

    def position_pct(self, symbol: str) -> float:
        """Fraction of portfolio currently allocated to this symbol."""
        if symbol not in self._positions or self._portfolio_value <= 0:
            return 0.0
        pos = self._positions[symbol]
        notional = pos.quantity * pos.latest_price
        return notional / self._portfolio_value


class PaperBroker(BrokerABC):
    """Simulated broker with deterministic 5 bps slippage (RISK-02).

    Responsibilities:
    - Apply fixed slippage to compute fill_price (D-12)
    - Track _positions dict with weighted avg entry price (D-13)
    - Publish FillEvent to bus after each fill (D-14)
    - Subscribe to BarEvent at construction time to update latest_price (Pitfall 5)
    - Use injected Clock for all timestamps (INFRA-02)

    Lifecycle:
        broker = PaperBroker(bus=bus, clock=clock)
        # ... (broker is subscribed to BarEvent at this point — Pitfall 5)
        await bus.start()
        fill = await broker.fill(signal, mid_price=100.0)
    """

    def __init__(self, bus: EventBus, clock: Clock) -> None:
        self._bus = bus
        self._clock = clock
        self._positions: dict[str, Position] = {}
        self._cash: float = INITIAL_CAPITAL
        self._initial_capital: float = INITIAL_CAPITAL
        self._realized_pnl_today: float = 0.0
        # Track latest bar price for all symbols even before a position exists.
        # Required so get_latest_price() returns a valid mid_price for the first fill.
        self._latest_prices: dict[str, float] = {}

        # Pitfall 5: subscribe to BarEvent at construction time, BEFORE bus.start()
        # This ensures the subscriber is registered before bus spawns consumer tasks.
        @bus.subscribe(BarEvent)
        async def _on_bar_subscriber(event: BarEvent) -> None:
            self._on_bar(event)

    def _on_bar(self, event: BarEvent) -> None:
        """Update position.latest_price for unrealized P&L marking and track all prices (D-13)."""
        # Always track the most recent close price — needed for first-fill mid_price calculation
        self._latest_prices[event.symbol] = event.close
        if event.symbol in self._positions:
            self._positions[event.symbol].latest_price = event.close

    async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
        """Simulate a fill for the given signal at mid_price with 5 bps slippage.

        Returns None for HOLD signals without publishing anything.

        Args:
            signal: TradeSignal to execute.
            mid_price: Current mid-market price for the symbol.

        Returns:
            FillEvent with slippage-adjusted price, or None for HOLD.
        """
        if signal.direction == "HOLD":
            return None

        # WR-02: reject SELL signals for symbols with no open position to prevent phantom cash
        if signal.direction == "SELL" and signal.symbol not in self._positions:
            logger.warning("sell_without_position_rejected", symbol=signal.symbol)
            return None

        # D-12: apply fixed 5 bps slippage based on direction
        slippage_factor = SLIPPAGE_BPS / 10_000
        if signal.direction == "BUY":
            fill_price = mid_price * (1 + slippage_factor)
        else:  # SELL
            fill_price = mid_price * (1 - slippage_factor)

        # Compute notional and quantity from signal.size (fraction of portfolio value)
        portfolio_value = self._portfolio_value
        notional = signal.size * portfolio_value
        quantity = notional / fill_price

        # Construct FillEvent with timestamp from injected clock (INFRA-02)
        fill = FillEvent(
            timestamp=self._clock.now(),
            symbol=signal.symbol,
            direction=signal.direction,
            quantity=quantity,
            fill_price=fill_price,
        )

        # Update position state (D-13)
        if signal.direction == "BUY":
            self._update_position_buy(signal.symbol, quantity, fill_price)
            self._cash -= notional
        else:  # SELL
            # Capture avg_entry_price BEFORE _update_position_sell may delete the position
            # on a full close (CR-02: realized P&L was silently dropped for full closes)
            if signal.symbol in self._positions:
                avg_entry = self._positions[signal.symbol].avg_entry_price
                realized = (fill_price - avg_entry) * quantity
                self._realized_pnl_today += realized
            self._update_position_sell(signal.symbol, quantity, fill_price)
            self._cash += notional

        # D-14: publish FillEvent to bus
        await self._bus.publish(fill)
        logger.info(
            "paper_fill",
            symbol=fill.symbol,
            direction=fill.direction,
            quantity=fill.quantity,
            fill_price=fill.fill_price,
        )
        return fill

    def _update_position_buy(self, symbol: str, quantity: float, fill_price: float) -> None:
        """Update or create position for a BUY fill (weighted average entry)."""
        if symbol in self._positions:
            pos = self._positions[symbol]
            total_qty = pos.quantity + quantity
            pos.avg_entry_price = (
                (pos.quantity * pos.avg_entry_price + quantity * fill_price) / total_qty
            )
            pos.quantity = total_qty
        else:
            self._positions[symbol] = Position(
                symbol=symbol,
                quantity=quantity,
                avg_entry_price=fill_price,
                latest_price=fill_price,
            )

    def _update_position_sell(self, symbol: str, quantity: float, fill_price: float) -> None:
        """Reduce or close position for a SELL fill."""
        if symbol not in self._positions:
            logger.warning("sell_without_position", symbol=symbol)
            return
        pos = self._positions[symbol]
        pos.quantity -= quantity
        if pos.quantity <= 0:
            del self._positions[symbol]

    @property
    def _portfolio_value(self) -> float:
        """Total portfolio value: cash + unrealized position value."""
        unrealized = sum(
            pos.quantity * pos.latest_price
            for pos in self._positions.values()
        )
        return self._cash + unrealized

    def get_latest_price(self, symbol: str) -> float | None:
        """Return the latest known price for this symbol, or None if no bar received.

        Used by the graph's execute_fill node to obtain mid_price for slippage calculation.
        Returns None when no BarEvent has arrived for the symbol yet.

        Checks _latest_prices first (tracks all bars) so the first BUY fill works even
        before a position exists for the symbol.
        """
        if symbol in self._latest_prices:
            return self._latest_prices[symbol]
        if symbol in self._positions:
            return self._positions[symbol].latest_price
        return None

    def get_portfolio_state(self) -> PortfolioStateImpl:
        """Return a snapshot of portfolio state for RiskEngine consumption.

        The snapshot is constructed at call time — it does not update after creation.
        """
        return PortfolioStateImpl(
            _positions={sym: Position(
                symbol=pos.symbol,
                quantity=pos.quantity,
                avg_entry_price=pos.avg_entry_price,
                latest_price=pos.latest_price,
            ) for sym, pos in self._positions.items()},
            _portfolio_value=self._portfolio_value,
            _realized_pnl_today=self._realized_pnl_today,
        )

    def get_positions(self) -> dict[str, Position]:
        """Return current in-memory positions (BrokerABC requirement, D-02)."""
        return self._positions

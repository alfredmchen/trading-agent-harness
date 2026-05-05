"""AlpacaLiveBroker — live equities broker via alpaca-py TradingClient (Phase 5: RISK-03, D-02, D-11, D-12).

CRITICAL: alpaca-py TradingClient is synchronous. Every call MUST be wrapped with
asyncio.to_thread() — otherwise it blocks the event loop and freezes the kill server,
data pipeline, and agent loop (T-5-05, RESEARCH Pitfall 1).

Idempotency (D-11): generate a deterministic client_order_id from (symbol, timestamp).
Query get_order_by_client_id BEFORE every submit. If found, return existing fill. If 404,
submit fresh. Other APIError status codes propagate (RESEARCH Pitfall 5).

Reconciliation (D-12): on startup, fetch all positions from Alpaca and adopt as harness
state. Log each discrepancy as SystemEvent(POSITION_RECONCILIATION).

Threat mitigations:
    - T-5-01: ALPACA_API_KEY/SECRET never logged (structlog only receives event metadata)
    - T-5-04: idempotency via OrdersTable + get_order_by_client_id check
    - T-5-05: every TradingClient call wrapped in asyncio.to_thread
"""
from __future__ import annotations

import asyncio
from typing import Optional

import structlog
from alpaca.common.exceptions import APIError
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, TimeInForce
from alpaca.trading.requests import MarketOrderRequest

from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import BarEvent, FillEvent, SystemEvent, SystemEventKind, TradeSignal
from trading_harness.execution.broker_abc import BrokerABC
from trading_harness.execution.order_store import OrdersTable
from trading_harness.execution.paper_broker import (
    INITIAL_CAPITAL,
    Position,
    PortfolioStateImpl,
)

logger = structlog.get_logger(__name__)


class AlpacaLiveBroker(BrokerABC):
    """Live equities broker via alpaca-py (RISK-03, D-02)."""

    def __init__(
        self,
        bus: EventBus,
        clock: Clock,
        settings,
        orders_table: OrdersTable,
    ) -> None:
        # INFRA-04 guard (T-5-01): fail fast if Alpaca keys are missing
        if not settings.alpaca_api_key or not settings.alpaca_api_secret:
            raise ValueError(
                "AlpacaLiveBroker requires ALPACA_API_KEY and ALPACA_API_SECRET in Settings"
            )
        self._bus = bus
        self._clock = clock
        # paper=False → live trading (D-01: EXECUTION_MODE=live selects this broker)
        self._client = TradingClient(
            api_key=settings.alpaca_api_key,
            secret_key=settings.alpaca_api_secret,
            paper=False,
        )
        self._orders_table = orders_table
        self._positions: dict[str, Position] = {}
        self._cash: float = INITIAL_CAPITAL
        self._realized_pnl_today: float = 0.0
        self._latest_prices: dict[str, float] = {}

        # Pitfall 5: subscribe to BarEvent at construction time so latest_price
        # tracking works even before reconciliation has run
        @bus.subscribe(BarEvent)
        async def _on_bar_subscriber(event: BarEvent) -> None:
            self._on_bar(event)

    # ------------------------------------------------------------------
    # Sync-to-async wrappers — every TradingClient call goes through here
    # ------------------------------------------------------------------

    async def _get_order_or_none(self, client_order_id: str):
        """Return Order if found by client_order_id, None on 404. Re-raise other APIErrors.

        T-5-05: TradingClient is synchronous; wrap in asyncio.to_thread.
        Pitfall 5: catch ONLY 404; auth/validation failures (other status codes) must propagate.
        """
        try:
            return await asyncio.to_thread(
                self._client.get_order_by_client_id, client_order_id
            )
        except APIError as e:
            if getattr(e, "status_code", None) == 404:
                return None
            raise

    async def _submit_order(self, order_data: MarketOrderRequest):
        return await asyncio.to_thread(self._client.submit_order, order_data=order_data)

    async def _get_all_positions(self):
        return await asyncio.to_thread(self._client.get_all_positions)

    # ------------------------------------------------------------------
    # BrokerABC interface
    # ------------------------------------------------------------------

    async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
        """Submit or skip an order with idempotency check (D-11).

        Flow:
            1. HOLD → return None
            2. Build deterministic client_order_id from (symbol, timestamp)
            3. Query exchange by client_order_id (asyncio.to_thread wrapped)
            4. If found and filled, return reconstructed FillEvent (no resubmit)
            5. Otherwise build MarketOrderRequest, submit (asyncio.to_thread), upsert orders table
            6. Publish FillEvent and return
        """
        if signal.direction == "HOLD":
            return None

        # WR-02: reject SELL signals for symbols with no open position to prevent accidental
        # short-selling on live margin-enabled accounts (mirrors PaperBroker.fill() guard).
        if signal.direction == "SELL" and signal.symbol not in self._positions:
            logger.warning("alpaca_sell_without_position_rejected", symbol=signal.symbol)
            return None

        # CR-03: include direction and microsecond precision to prevent cross-side key collision
        # when BUY and SELL for the same symbol occur within the same clock second.
        # Also keeps the key within Alpaca's 48-character client_order_id limit.
        client_oid = (
            f"harness-{signal.symbol}-{signal.direction}-"
            f"{int(signal.timestamp.timestamp() * 1_000_000)}"
        )

        try:
            existing = await self._get_order_or_none(client_oid)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("alpaca_lookup_error", symbol=signal.symbol, exc=str(e))
            return None

        if existing is not None:
            logger.info(
                "alpaca_order_already_exists",
                client_order_id=client_oid,
                status=str(existing.status),
            )
            if existing.filled_avg_price and existing.filled_qty:
                fill = FillEvent(
                    timestamp=self._clock.now(),
                    symbol=signal.symbol,
                    direction=signal.direction,  # "BUY" | "SELL" (Literal)
                    quantity=float(existing.filled_qty),
                    fill_price=float(existing.filled_avg_price),
                )
                await self._bus.publish(fill)
                return fill
            return None

        # Fresh submission
        side = OrderSide.BUY if signal.direction == "BUY" else OrderSide.SELL
        qty = self._compute_qty(signal, mid_price)
        order_data = MarketOrderRequest(
            symbol=signal.symbol,
            qty=qty,
            side=side,
            time_in_force=TimeInForce.DAY,
            client_order_id=client_oid,
        )

        try:
            order = await self._submit_order(order_data)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("alpaca_fill_error", symbol=signal.symbol, exc=str(e))
            return None

        # Pitfall 8: order.id is uuid.UUID — must be str()
        await self._orders_table.upsert(
            order_id=str(order.id),
            symbol=signal.symbol,
            side=signal.direction,
            quantity=float(order.qty or 0),
            status=str(order.status),
            exchange="alpaca",
        )

        fill_price = float(order.filled_avg_price) if order.filled_avg_price else float(mid_price)
        filled_qty = float(order.filled_qty) if order.filled_qty else float(qty)
        fill = FillEvent(
            timestamp=self._clock.now(),
            symbol=signal.symbol,
            direction=signal.direction,
            quantity=filled_qty,
            fill_price=fill_price,
        )

        # CR-02: update internal portfolio state after fill (mirrors PaperBroker pattern)
        notional = filled_qty * fill_price
        if signal.direction == "BUY":
            self._update_position_buy(signal.symbol, filled_qty, fill_price)
            self._cash -= notional
        else:  # SELL
            if signal.symbol in self._positions:
                avg_entry = self._positions[signal.symbol].avg_entry_price
                self._realized_pnl_today += (fill_price - avg_entry) * filled_qty
            self._update_position_sell(signal.symbol, filled_qty)
            self._cash += notional

        await self._bus.publish(fill)
        logger.info(
            "alpaca_fill",
            symbol=fill.symbol,
            direction=fill.direction,
            quantity=fill.quantity,
            fill_price=fill.fill_price,
        )
        return fill

    def get_positions(self) -> dict[str, Position]:
        return self._positions

    def get_portfolio_state(self) -> PortfolioStateImpl:
        """PortfolioState snapshot for RiskEngine.check() consumption.

        Mirrors PaperBroker.get_portfolio_state — same construction.
        """
        unrealized = sum(
            pos.quantity * pos.latest_price for pos in self._positions.values()
        )
        portfolio_value = self._cash + unrealized
        return PortfolioStateImpl(
            _positions={
                sym: Position(
                    symbol=p.symbol,
                    quantity=p.quantity,
                    avg_entry_price=p.avg_entry_price,
                    latest_price=p.latest_price,
                )
                for sym, p in self._positions.items()
            },
            _portfolio_value=portfolio_value,
            _realized_pnl_today=self._realized_pnl_today,
        )

    async def reconcile(self) -> None:
        """Adopt exchange-side positions on startup (D-12).

        Fetches all positions from Alpaca, builds an in-memory map, and emits
        SystemEvent(POSITION_RECONCILIATION) for each symbol whose state differs.
        Then atomically replaces self._positions with the exchange map.
        """
        try:
            exchange_positions = await self._get_all_positions()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("alpaca_reconcile_fetch_error", exc=str(e))
            return

        exchange_map: dict[str, Position] = {}
        for p in exchange_positions:
            entry = float(p.avg_entry_price)
            current = float(p.current_price) if p.current_price else entry
            exchange_map[p.symbol] = Position(
                symbol=p.symbol,
                quantity=float(p.qty),
                avg_entry_price=entry,
                latest_price=current,
            )

        for symbol, ex_pos in exchange_map.items():
            local_pos = self._positions.get(symbol)
            if local_pos != ex_pos:
                local_qty = getattr(local_pos, "quantity", None)
                await self._bus.publish(SystemEvent(
                    timestamp=self._clock.now(),
                    kind=SystemEventKind.POSITION_RECONCILIATION,
                    message=(
                        f"alpaca: adopted exchange state for {symbol}: "
                        f"local_qty={local_qty} exchange_qty={ex_pos.quantity}"
                    ),
                ))
        # Also emit reconciliation event for symbols dropped from exchange
        for symbol in list(self._positions.keys()):
            if symbol not in exchange_map:
                await self._bus.publish(SystemEvent(
                    timestamp=self._clock.now(),
                    kind=SystemEventKind.POSITION_RECONCILIATION,
                    message=(
                        f"alpaca: dropped local-only position {symbol} "
                        f"(local_qty={self._positions[symbol].quantity} exchange_qty=0)"
                    ),
                ))
        self._positions = exchange_map
        logger.info("alpaca_reconcile_complete", position_count=len(exchange_map))

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _update_position_buy(self, symbol: str, quantity: float, fill_price: float) -> None:
        """Update or create position for a BUY fill (weighted average entry). Mirrors PaperBroker."""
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

    def _update_position_sell(self, symbol: str, quantity: float) -> None:
        """Reduce or close position for a SELL fill. Mirrors PaperBroker."""
        if symbol not in self._positions:
            logger.warning("alpaca_sell_without_position", symbol=symbol)
            return
        pos = self._positions[symbol]
        pos.quantity -= quantity
        if pos.quantity <= 0:
            del self._positions[symbol]

    def _compute_qty(self, signal: TradeSignal, mid_price: float) -> float:
        """Compute share quantity from signal.size (fraction of portfolio) and mid_price.

        Mirrors PaperBroker logic: notional = size * portfolio_value; qty = notional / price.
        """
        unrealized = sum(
            pos.quantity * pos.latest_price for pos in self._positions.values()
        )
        portfolio_value = self._cash + unrealized
        notional = signal.size * portfolio_value
        return notional / mid_price if mid_price > 0 else 0.0

    def _on_bar(self, event: BarEvent) -> None:
        """Track latest bar close for mid_price lookup in the LangGraph execute_fill node."""
        self._latest_prices[event.symbol] = event.close
        if event.symbol in self._positions:
            self._positions[event.symbol].latest_price = event.close

    def get_latest_price(self, symbol: str) -> float | None:
        """Return latest bar close, or current_price from reconciliation if no bar yet."""
        if symbol in self._latest_prices:
            return self._latest_prices[symbol]
        if symbol in self._positions:
            return self._positions[symbol].latest_price
        return None

    async def start(self) -> None:
        logger.info("alpaca_live_broker_started")

    async def stop(self) -> None:
        logger.info("alpaca_live_broker_stopped")

"""BinanceLiveBroker — live crypto broker via ccxt.async_support (Phase 5: RISK-03, D-02, D-03, D-11, D-12).

Uses the SAME exchange family as Phase 2 BinanceAdapter (ccxt 4.5.51) but the async_support
namespace which is fully coroutine-based — no asyncio.to_thread wrapping needed.

Idempotency (D-11): generate a deterministic client_order_id from (symbol, timestamp).
Use fetch_order(client_order_id, symbol) BEFORE every create_order. Catch ONLY
ccxt.OrderNotFound — broad ccxt.ExchangeError would swallow auth/network/rate-limit
errors (Pitfall 4).

Reconciliation (D-12): on startup, call fetch_balance() and turn non-zero spot
balances into Position entries with avg_entry_price=0.0 (Pitfall 6 — fetch_balance
has no cost basis). Emit SystemEvent(POSITION_RECONCILIATION) for each change.

Threat mitigations:
    - T-5-01: BINANCE_API_KEY/SECRET never logged
    - T-5-04: idempotency via OrdersTable + fetch_order check (catches OrderNotFound only)
    - T-5-11: ccxt session leak — stop() awaits exchange.close()
"""
from __future__ import annotations

import asyncio
from typing import Optional

import ccxt.async_support as ccxt
import structlog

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

# Currencies excluded from spot balance → position conversion (Pitfall 6 / RESEARCH Pattern 3)
_QUOTE_AND_RESERVED = frozenset({
    "USDT", "BUSD", "USDC", "BNB",
    "free", "used", "total", "info", "timestamp", "datetime", "debt",
})


class BinanceLiveBroker(BrokerABC):
    """Live crypto broker via ccxt.async_support (RISK-03, D-02, D-03)."""

    def __init__(
        self,
        bus: EventBus,
        clock: Clock,
        settings,
        orders_table: OrdersTable,
    ) -> None:
        # INFRA-04 guard (T-5-01) — settings.binance_api_key is required str at top-level,
        # but defensive check guards against test fixtures that may set "" or None
        if not settings.binance_api_key or not settings.binance_api_secret:
            raise ValueError(
                "BinanceLiveBroker requires BINANCE_API_KEY and BINANCE_API_SECRET in Settings"
            )
        self._bus = bus
        self._clock = clock
        self._exchange = ccxt.binance({
            "apiKey": settings.binance_api_key,
            "secret": settings.binance_api_secret,
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
        })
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
    # Idempotency lookup — Pitfall 4: catch ONLY OrderNotFound
    # ------------------------------------------------------------------

    async def _fetch_order_or_none(self, client_order_id: str, symbol: str):
        """Return ccxt order dict if found, None on OrderNotFound. Re-raise other exceptions."""
        try:
            return await self._exchange.fetch_order(client_order_id, symbol)
        except ccxt.OrderNotFound:
            return None
        # ccxt.ExchangeError (auth, network, rate-limit) propagates — Pitfall 4

    # ------------------------------------------------------------------
    # BrokerABC interface
    # ------------------------------------------------------------------

    async def fill(self, signal: TradeSignal, mid_price: float) -> FillEvent | None:
        """Submit or skip an order with idempotency check (D-11).

        Flow:
            1. HOLD → return None
            2. Build deterministic client_order_id from (symbol, timestamp)
            3. fetch_order(client_oid, symbol) — catch only OrderNotFound
            4. If found and status in ("closed", "filled"), return reconstructed FillEvent
            5. Otherwise create_order(symbol, "market", side, amount), upsert orders table
            6. Publish FillEvent and return
        """
        if signal.direction == "HOLD":
            return None

        # CR-03: include direction and microsecond precision to prevent cross-side key collision
        # when BUY and SELL for the same symbol occur within the same clock second.
        client_oid = (
            f"harness-{signal.symbol}-{signal.direction}-"
            f"{int(signal.timestamp.timestamp() * 1_000_000)}"
        )

        try:
            existing = await self._fetch_order_or_none(client_oid, signal.symbol)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("binance_lookup_error", symbol=signal.symbol, exc=str(e))
            return None

        if existing is not None:
            status = existing.get("status", "").lower()
            logger.info(
                "binance_order_already_exists",
                client_order_id=client_oid,
                status=status,
            )
            if status in ("closed", "filled") and existing.get("filled") and existing.get("average"):
                fill = FillEvent(
                    timestamp=self._clock.now(),
                    symbol=signal.symbol,
                    direction=signal.direction,
                    quantity=float(existing["filled"]),
                    fill_price=float(existing["average"]),
                )
                await self._bus.publish(fill)
                return fill
            return None

        # Fresh submission
        side = "buy" if signal.direction == "BUY" else "sell"
        amount = self._compute_amount(signal, mid_price)

        try:
            order = await self._exchange.create_order(
                signal.symbol, "market", side, amount,
                params={"clientOrderId": client_oid},
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("binance_fill_error", symbol=signal.symbol, exc=str(e))
            return None

        # Persist order_id
        order_id = str(order.get("id") or client_oid)
        await self._orders_table.upsert(
            order_id=order_id,
            symbol=signal.symbol,
            side=signal.direction,
            quantity=float(order.get("filled") or amount),
            status=str(order.get("status") or "submitted"),
            exchange="binance",
        )

        filled_qty = float(order.get("filled") or amount)
        fill_price = float(order.get("average") or mid_price)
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
            "binance_fill",
            symbol=fill.symbol,
            direction=fill.direction,
            quantity=fill.quantity,
            fill_price=fill.fill_price,
        )
        return fill

    def get_positions(self) -> dict[str, Position]:
        return self._positions

    def get_portfolio_state(self) -> PortfolioStateImpl:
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
        """Adopt exchange-side spot balances on startup (D-12).

        Pitfall 6: fetch_balance() does NOT return avg_entry_price. Reconciled positions
        get avg_entry_price=0.0 — documented limitation. Risk engine uses this state but
        will compute incorrect unrealized P&L until a fresh fill updates entry price.
        """
        try:
            balance = await self._exchange.fetch_balance()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("binance_reconcile_fetch_error", exc=str(e))
            return

        exchange_map: dict[str, Position] = {}
        for currency, info in balance.items():
            if currency in _QUOTE_AND_RESERVED:
                continue
            if not isinstance(info, dict):
                continue
            total = info.get("total", 0)
            if not total or float(total) <= 0:
                continue
            symbol = f"{currency}/USDT"
            exchange_map[symbol] = Position(
                symbol=symbol,
                quantity=float(total),
                avg_entry_price=0.0,  # Pitfall 6: not available from fetch_balance
                latest_price=0.0,
            )

        for symbol, ex_pos in exchange_map.items():
            local_pos = self._positions.get(symbol)
            if local_pos != ex_pos:
                local_qty = getattr(local_pos, "quantity", None)
                await self._bus.publish(SystemEvent(
                    timestamp=self._clock.now(),
                    kind=SystemEventKind.POSITION_RECONCILIATION,
                    message=(
                        f"binance: adopted exchange state for {symbol}: "
                        f"local_qty={local_qty} exchange_qty={ex_pos.quantity} "
                        f"avg_entry_price=unknown"
                    ),
                ))
        for symbol in list(self._positions.keys()):
            if symbol not in exchange_map:
                await self._bus.publish(SystemEvent(
                    timestamp=self._clock.now(),
                    kind=SystemEventKind.POSITION_RECONCILIATION,
                    message=(
                        f"binance: dropped local-only position {symbol} "
                        f"(local_qty={self._positions[symbol].quantity} exchange_qty=0)"
                    ),
                ))
        # WR-01: populate latest_price from fetch_ticker() for each reconciled position.
        # Without this, position_pct() returns 0.0 for all reconciled positions, bypassing
        # the max_position_pct circuit breaker until a BarEvent arrives for that symbol.
        for symbol, pos in exchange_map.items():
            try:
                ticker = await self._exchange.fetch_ticker(symbol)
                pos.latest_price = float(ticker.get("last") or 0.0)
            except Exception as e:
                # Pitfall 6 extended: log warning but proceed with latest_price=0.0
                logger.warning(
                    "binance_reconcile_ticker_error",
                    symbol=symbol,
                    exc=str(e),
                )

        self._positions = exchange_map
        logger.info("binance_reconcile_complete", position_count=len(exchange_map))

    async def start(self) -> None:
        logger.info("binance_live_broker_started")

    async def stop(self) -> None:
        """Close the ccxt aiohttp session (T-5-11)."""
        try:
            await self._exchange.close()
        except Exception as e:
            logger.warning("binance_close_error", exc=str(e))
        logger.info("binance_live_broker_stopped")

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
            logger.warning("binance_sell_without_position", symbol=symbol)
            return
        pos = self._positions[symbol]
        pos.quantity -= quantity
        if pos.quantity <= 0:
            del self._positions[symbol]

    def _compute_amount(self, signal: TradeSignal, mid_price: float) -> float:
        """Compute base-currency amount from signal.size (fraction of portfolio) and mid_price."""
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

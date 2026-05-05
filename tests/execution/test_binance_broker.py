"""Wave 0 RED stubs for BinanceLiveBroker (Phase 5: RISK-03). Wave 1 turns these GREEN."""
import pytest


@pytest.mark.skip(reason="Wave 1: implemented in 05-03")
async def test_binance_fill_uses_create_order(bus, sim_clock, mock_env):
    """BinanceLiveBroker.fill() uses ccxt.async_support.create_order."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-03")
async def test_binance_idempotency_order_not_found_then_submit(bus, sim_clock, mock_env):
    """D-11: ccxt.OrderNotFound triggers fresh submission; existing order returns fill (T-5-04)."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-03")
async def test_binance_reconcile_adopts_exchange_balances(bus, sim_clock, mock_env):
    """D-12: reconcile() turns non-zero spot balances into Position entries with avg_entry_price=0."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-03")
async def test_binance_close_called_on_stop(bus, sim_clock, mock_env):
    """ccxt async exchange must be closed on stop() to release the aiohttp session."""

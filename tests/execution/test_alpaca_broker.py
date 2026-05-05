"""Wave 0 RED stubs for AlpacaLiveBroker (Phase 5: RISK-03). Wave 1 turns these GREEN."""
import pytest


@pytest.mark.skip(reason="Wave 1: implemented in 05-02")
async def test_alpaca_fill_uses_asyncio_to_thread(bus, sim_clock, mock_env):
    """AlpacaLiveBroker.fill() must wrap TradingClient calls with asyncio.to_thread (T-5-05)."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-02")
async def test_alpaca_idempotency_existing_order_not_resubmitted(bus, sim_clock, mock_env):
    """D-11: query exchange by order_id; if found, do not resubmit (T-5-04)."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-02")
async def test_alpaca_reconcile_adopts_exchange_state(bus, sim_clock, mock_env):
    """D-12: reconcile() adopts exchange positions and emits POSITION_RECONCILIATION."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-02")
async def test_alpaca_api_key_not_in_logs(bus, sim_clock, mock_env, caplog):
    """T-5-01: structlog must never emit ALPACA_API_KEY value."""

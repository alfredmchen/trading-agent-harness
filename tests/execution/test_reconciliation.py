"""Wave 0 RED stubs for Reconciler (Phase 5: RISK-03, D-13, D-14). Wave 1 turns these GREEN."""
import pytest


@pytest.mark.skip(reason="Wave 1: implemented in 05-04")
async def test_reconciler_runs_all_brokers_concurrently():
    """Reconciler.run() awaits asyncio.gather of every broker's reconcile()."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-04")
async def test_reconciler_timeout_logs_error_does_not_raise():
    """D-14: on timeout, logger.error is called and run() returns without raising."""

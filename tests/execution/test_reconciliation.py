"""Tests for Reconciler (Phase 5: RISK-03, D-13, D-14)."""
import asyncio

import pytest


class _FakeBroker:
    """Minimal BrokerABC-shaped object — only reconcile() is exercised by Reconciler."""
    def __init__(self, sleep_seconds: float = 0.0):
        self._sleep = sleep_seconds
        self.reconcile_called = 0

    async def fill(self, signal, mid_price):
        return None

    def get_positions(self):
        return {}

    def get_portfolio_state(self):
        return None

    async def reconcile(self):
        self.reconcile_called += 1
        if self._sleep > 0:
            await asyncio.sleep(self._sleep)


async def test_reconciler_runs_all_brokers_concurrently():
    """Reconciler.run() awaits asyncio.gather of every broker's reconcile()."""
    from trading_harness.execution.reconciler import Reconciler
    b1, b2, b3 = _FakeBroker(), _FakeBroker(), _FakeBroker()
    rec = Reconciler(brokers=[b1, b2, b3], timeout_seconds=5)
    await rec.run()
    assert b1.reconcile_called == 1
    assert b2.reconcile_called == 1
    assert b3.reconcile_called == 1


async def test_reconciler_empty_brokers_skips_cleanly():
    """Empty broker list → no error, no calls."""
    from trading_harness.execution.reconciler import Reconciler
    rec = Reconciler(brokers=[], timeout_seconds=5)
    await rec.run()  # MUST NOT raise


async def test_reconciler_timeout_logs_error_does_not_raise(capsys):
    """D-14: on timeout, run() logs error and returns; does NOT raise.

    structlog defaults to PrintLoggerFactory (stdout); capsys captures that output.
    """
    from trading_harness.execution.reconciler import Reconciler
    slow_broker = _FakeBroker(sleep_seconds=2.0)
    rec = Reconciler(brokers=[slow_broker], timeout_seconds=1)
    await rec.run()  # MUST NOT raise asyncio.TimeoutError

    captured = capsys.readouterr()
    assert "reconciliation_timeout" in captured.out or "reconciliation_timeout" in captured.err

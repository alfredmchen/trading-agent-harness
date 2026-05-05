"""Reconciler — timeout wrapper around broker.reconcile() calls (Phase 5: RISK-03, D-13, D-14).

D-13: only run for active brokers (live mode). D-14: blocking on startup; timeout
configurable (default 30 s) — on timeout, log error and continue with potentially
stale positions. The risk engine bounds losses if reconciliation drifts.
"""
from __future__ import annotations

import asyncio
from typing import Sequence

import structlog

from trading_harness.execution.broker_abc import BrokerABC

logger = structlog.get_logger(__name__)


class Reconciler:
    """Concurrently runs reconcile() on every provided broker with a wait_for timeout."""

    def __init__(self, brokers: Sequence[BrokerABC], timeout_seconds: int = 30) -> None:
        self._brokers = list(brokers)
        self._timeout_seconds = timeout_seconds

    async def run(self) -> None:
        """Run all broker reconcile() calls concurrently with timeout.

        On asyncio.TimeoutError: logs and RETURNS — does not raise. Trading begins with
        potentially stale positions; the risk engine constrains losses.

        WR-05: Explicitly create Tasks (not bare coroutines) before passing to gather.
        On Python 3.10 and earlier, passing coroutines directly to gather() does not
        guarantee cancellation propagation when wait_for times out — the other coroutines
        may continue running as orphaned background tasks and mutate broker state after
        run() has returned. Creating Tasks explicitly allows us to cancel each one
        individually on timeout.
        """
        if not self._brokers:
            logger.info("reconciliation_skipped", reason="no_brokers")
            return

        tasks = [asyncio.create_task(b.reconcile()) for b in self._brokers]
        try:
            await asyncio.wait_for(
                asyncio.gather(*tasks),
                timeout=float(self._timeout_seconds),
            )
            logger.info(
                "reconciliation_complete",
                broker_count=len(self._brokers),
            )
        except asyncio.TimeoutError:
            # Cancel all tasks that may still be running
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            logger.error(
                "reconciliation_timeout",
                timeout_seconds=self._timeout_seconds,
                broker_count=len(self._brokers),
            )
            # D-14: do NOT raise — return so trading can proceed with potentially stale state
            return

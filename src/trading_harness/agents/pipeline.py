"""TradingPipeline — Phase 5 mode-aware composition (RISK-03, D-01).

Construction order mirrors DataPipeline pattern: all subscribers register at
construction time, BEFORE start() / bus.start() (Pitfall 5).

Security (T-03-22): self._settings is never logged; only booleans (run_adapters) are logged.

Lifecycle (T-03-23):
    pipeline = TradingPipeline(bus=bus, clock=clock, settings=settings)
    await pipeline.start()       # live: orders_table → kill_server task → reconcile → agent_loop → data_pipeline
    # ... trading session ...
    await pipeline.stop()        # data_pipeline → agent_loop → kill_server → brokers → orders_table
"""
from __future__ import annotations

import asyncio
from typing import Optional

import structlog

from trading_harness.agents.llm_provider import LLMProvider
from trading_harness.agents.logger import DecisionLogger
from trading_harness.agents.loop import AgentLoop
from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.kill_switch import KillSwitch
from trading_harness.data.pipeline import DataPipeline
from trading_harness.execution.broker_abc import BrokerABC
from trading_harness.execution.paper_broker import PaperBroker
from trading_harness.risk.engine import RiskEngine

logger = structlog.get_logger(__name__)


class TradingPipeline:
    """Phase 5 mode-aware trading pipeline.

    EXECUTION_MODE=paper (default): wires PaperBroker (Phase 3 behavior).
    EXECUTION_MODE=live: wires OrdersTable + AlpacaLiveBroker + BinanceLiveBroker
                         + KillServer + Reconciler.

    Construction order is identical to Phase 3 to preserve Pitfall 5 invariants
    (all bus subscribers must register BEFORE bus.start()).
    """

    def __init__(
        self,
        *,
        bus: EventBus,
        clock: Clock,
        settings,
        llm_provider_override: Optional[LLMProvider] = None,
    ) -> None:
        self._bus = bus
        self._clock = clock
        self._settings = settings

        # Common to both modes
        self.kill_switch = KillSwitch(bus=bus)
        self.data_pipeline = DataPipeline(bus=bus, clock=clock, settings=settings)

        # Mode-specific broker wiring (D-01)
        self._orders_table = None
        self._kill_server = None
        self._kill_server_task: Optional[asyncio.Task] = None
        self._reconciler = None
        self.alpaca_broker: Optional[BrokerABC] = None
        self.binance_broker: Optional[BrokerABC] = None

        if settings.execution_mode == "live":
            # Late imports keep paper-mode startup independent of alpaca-py / ccxt import side effects
            from trading_harness.execution.alpaca_broker import AlpacaLiveBroker
            from trading_harness.execution.binance_broker import BinanceLiveBroker
            from trading_harness.execution.kill_server import KillServer
            from trading_harness.execution.order_store import OrdersTable
            from trading_harness.execution.reconciler import Reconciler

            self._orders_table = OrdersTable(db_path=settings.agent.reasoning_db)
            self.alpaca_broker = AlpacaLiveBroker(
                bus=bus, clock=clock, settings=settings, orders_table=self._orders_table,
            )
            self.binance_broker = BinanceLiveBroker(
                bus=bus, clock=clock, settings=settings, orders_table=self._orders_table,
            )
            # AgentLoop wiring: still uses the keyword `paper_broker=` for backward compat.
            # We pass AlpacaLiveBroker — graph nodes call .fill/.get_portfolio_state/.get_latest_price
            # all of which AlpacaLiveBroker implements.
            #
            # ARCHITECTURAL NOTE (WR-07): BinanceLiveBroker is intentionally NOT wired
            # into AgentLoop. All fills from the agent loop — including any crypto symbols —
            # are currently routed through AlpacaLiveBroker. BinanceLiveBroker participates
            # only in startup reconciliation and BarEvent-based price tracking.
            #
            # To route crypto symbols (e.g. BTC/USDT) through BinanceLiveBroker, a broker
            # routing layer keyed on symbol type would need to be introduced here.
            # This is a known architectural limitation documented for future work.
            self.paper_broker: BrokerABC = self.alpaca_broker

            # Kill server: only constructed if a token is set (D-07: optional in dev/test)
            token = settings.live_broker.kill_switch_token
            if token:
                self._kill_server = KillServer(
                    kill_switch=self.kill_switch,
                    token=token,
                    host=settings.live_broker.kill_switch_host,
                    port=settings.live_broker.kill_switch_port,
                )
            else:
                logger.warning(
                    "kill_server_disabled",
                    reason="LIVE_BROKER__KILL_SWITCH_TOKEN not set",
                )

            self._reconciler = Reconciler(
                brokers=[self.alpaca_broker, self.binance_broker],
                timeout_seconds=settings.live_broker.reconciliation_timeout_seconds,
            )
        else:
            # paper mode (default)
            self.paper_broker = PaperBroker(bus=bus, clock=clock)

        # Common to both modes (RiskEngine, LLMProvider, DecisionLogger, AgentLoop)
        self.risk_engine = RiskEngine(
            settings=settings.risk, kill_switch=self.kill_switch,
        )

        # Allow tests to inject a mock to avoid real LLM calls (D-06, AGENT-01)
        # T-03-22: Never log self._settings; LLMProvider loads API keys from env directly
        self.llm_provider = llm_provider_override or LLMProvider(settings=settings.agent)

        # DecisionLogger: no bus subscriptions — opened in start()
        self.decision_logger = DecisionLogger(db_path=settings.agent.reasoning_db)

        # AgentLoop subscribes to IndicatorEvent and NewsEvent at construction (Pitfall 5)
        # quality_monitor from DataPipeline gates on halted_symbols (D-13 / CR-03-17)
        self.agent_loop = AgentLoop(
            bus=bus,
            clock=clock,
            settings=settings,
            llm_provider=self.llm_provider,
            risk_engine=self.risk_engine,
            paper_broker=self.paper_broker,  # BrokerABC in both modes
            decision_logger=self.decision_logger,
            quality_monitor=self.data_pipeline.quality_monitor,
        )

    async def start(self, *, run_adapters: bool = True) -> None:
        """Start the pipeline. Live mode: orders_table → kill_server task → reconcile → agent_loop → data_pipeline."""
        # Live-mode startup steps run BEFORE the agent loop opens
        if self._orders_table is not None:
            await self._orders_table.start()
        if self.alpaca_broker is not None:
            await self.alpaca_broker.start()
        if self.binance_broker is not None:
            await self.binance_broker.start()
        if self._kill_server is not None:
            self._kill_server_task = asyncio.create_task(self._kill_server.start())
        if self._reconciler is not None:
            # D-14: blocking reconciliation before any signal is processed
            await self._reconciler.run()

        # Common (paper + live)
        await self.agent_loop.start()
        await self.data_pipeline.start(run_adapters=run_adapters)
        logger.info(
            "trading_pipeline_started",
            run_adapters=run_adapters,
            execution_mode=self._settings.execution_mode,
            kill_server_active=self._kill_server is not None,
            broker_count=2 if self._settings.execution_mode == "live" else 1,
        )

    async def stop(self) -> None:
        """Stop in reverse construction order."""
        # Common
        await self.data_pipeline.stop()
        await self.agent_loop.stop()

        # Live-mode teardown: cancel task FIRST to stop any pending start() iteration,
        # then call stop() to clean up the aiohttp runner (WR-03).
        # If stop() were called first and raised, task cancellation would be skipped.
        if self._kill_server_task is not None:
            self._kill_server_task.cancel()
            await asyncio.gather(self._kill_server_task, return_exceptions=True)
        if self._kill_server is not None:
            await self._kill_server.stop()
        if self.alpaca_broker is not None:
            await self.alpaca_broker.stop()
        if self.binance_broker is not None:
            await self.binance_broker.stop()
        if self._orders_table is not None:
            await self._orders_table.stop()

        logger.info("trading_pipeline_stopped")

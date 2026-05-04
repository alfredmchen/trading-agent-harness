"""TradingPipeline — composes DataPipeline + agent layer (Phase 3 entry point).

Construction order mirrors DataPipeline pattern: all subscribers register at
construction time, BEFORE start() / bus.start() (Pitfall 5).

Security (T-03-22): self._settings is never logged; only booleans (run_adapters) are logged.

Lifecycle (T-03-23):
    pipeline = TradingPipeline(bus=bus, clock=clock, settings=settings)
    await pipeline.start()       # agent_loop.start() FIRST (opens SQLite), then data_pipeline.start()
    # ... trading session ...
    await pipeline.stop()        # data_pipeline.stop() FIRST (drains in-flight events), then agent_loop.stop()
"""
from __future__ import annotations

from typing import Optional

import structlog

from trading_harness.agents.llm_provider import LLMProvider
from trading_harness.agents.logger import DecisionLogger
from trading_harness.agents.loop import AgentLoop
from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.kill_switch import KillSwitch
from trading_harness.data.pipeline import DataPipeline
from trading_harness.execution.paper_broker import PaperBroker
from trading_harness.risk.engine import RiskEngine

logger = structlog.get_logger(__name__)


class TradingPipeline:
    """Phase 3 v1 trading loop — DataPipeline + Agent + Risk + PaperBroker + DecisionLogger.

    Single entry point for Phase 4 (Observability) and Phase 5 (Live Brokers) composition.

    Construction order (all BEFORE bus.start — Pitfall 5):
        1. KillSwitch
        2. DataPipeline (includes DataQualityMonitor + IndicatorEngine, both registered)
        3. PaperBroker (registers BarEvent subscriber)
        4. RiskEngine
        5. LLMProvider (or injected override)
        6. DecisionLogger
        7. AgentLoop (registers IndicatorEvent + NewsEvent subscribers)

    Accepts optional llm_provider_override for test injection — avoids real LLM calls.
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

        # Order matters: every subscriber must register BEFORE bus.start (Pitfall 5).
        # T-03-21: All subscribers registered here at construction time.
        self.kill_switch = KillSwitch(bus=bus)
        self.data_pipeline = DataPipeline(bus=bus, clock=clock, settings=settings)

        # PaperBroker subscribes to BarEvent at construction time (Pitfall 5)
        self.paper_broker = PaperBroker(bus=bus, clock=clock)

        # RiskEngine has no bus subscriptions — no ordering concern
        self.risk_engine = RiskEngine(
            settings=settings.risk,
            kill_switch=self.kill_switch,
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
            paper_broker=self.paper_broker,
            decision_logger=self.decision_logger,
            quality_monitor=self.data_pipeline.quality_monitor,
        )

    async def start(self, *, run_adapters: bool = True) -> None:
        """Start agent layer (opens SQLite), then data pipeline (starts bus + adapters).

        T-03-23: agent_loop.start() first — ensures DecisionLogger can always persist rows.
        data_pipeline.start() second — starts bus and (optionally) live market adapters.
        """
        await self.agent_loop.start()
        await self.data_pipeline.start(run_adapters=run_adapters)
        logger.info("trading_pipeline_started", run_adapters=run_adapters)

    async def stop(self) -> None:
        """Stop in reverse construction order.

        T-03-23: data_pipeline.stop() first — drains in-flight events from bus.
        agent_loop.stop() second — closes DecisionLogger after all rows are written.
        """
        await self.data_pipeline.stop()
        await self.agent_loop.stop()
        logger.info("trading_pipeline_stopped")

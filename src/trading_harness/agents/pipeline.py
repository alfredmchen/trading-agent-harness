"""TradingPipeline — Phase 6 multi-agent composition (RISK-03, D-01, AGENT-03).

Construction order mirrors DataPipeline pattern: all subscribers register at
construction time, BEFORE start() / bus.start() (Pitfall 5).

Security (T-03-22): self._settings is never logged; only booleans (run_adapters) are logged.

Lifecycle (T-03-23):
    pipeline = TradingPipeline(bus=bus, clock=clock, settings=settings)
    await pipeline.start()       # live: orders_table → kill_server task → reconcile → agent_loops → data_pipeline
    # ... trading session ...
    await pipeline.stop()        # data_pipeline → agent_loops (reversed) → kill_server → brokers → orders_table
"""
from __future__ import annotations

import asyncio
import tomllib  # Python 3.11+ stdlib; binary-mode load required (Pitfall 1)
from pathlib import Path
from types import SimpleNamespace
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
        # WR-01 LIMITATION: llm_provider_override only applies in single-agent fallback mode
        # (when agents.toml is absent). In multi-agent mode, each agent constructs its own
        # LLMProvider(settings=agent_settings_override) inside _load_agent_loops. Tests that
        # need to intercept LLM calls in multi-agent mode must patch
        # `trading_harness.agents.pipeline.LLMProvider` at the class level instead.
        self._llm_provider_override = llm_provider_override  # stored for documentation purposes
        self.llm_provider = llm_provider_override or LLMProvider(settings=settings.agent)

        # DecisionLogger: no bus subscriptions — opened in start()
        self.decision_logger = DecisionLogger(db_path=settings.agent.reasoning_db)

        # Phase 6: multi-agent dispatch (D-09, D-10, D-11). Falls back to single-agent
        # if agents.toml is absent. ALL AgentLoops constructed here BEFORE bus.start
        # (Pitfall 5 — subscribers must register at __init__ time).
        self._agent_loops: list[AgentLoop] = self._load_agent_loops()

        # Backward-compat alias: existing tests reference pipeline.agent_loop.
        self.agent_loop = self._agent_loops[0] if self._agent_loops else None

    def _load_agent_loops(self) -> list[AgentLoop]:
        """Load agent configs from agents.toml and construct AgentLoop instances.

        D-11: If agents.toml does not exist, falls back to single-agent mode using the
        existing AgentSettings — all Phase 3/5 behavior preserved unchanged.

        Pitfall 1: tomllib.load REQUIRES binary file mode ('rb').
        Pitfall 5: each AgentLoop registers @bus.subscribe(...) at __init__ — all
          loops must be constructed BEFORE bus.start (which happens in data_pipeline.start).
        Pitfall 7: required fields (id, model, symbols) are validated at startup with
          a clear error, not at first decision cycle.

        Security (T-06-06): agents_config_path is resolved and rejected if it points
        outside the project root (path-traversal mitigation).

        Returns:
            list[AgentLoop] with at least one entry. Single-element list = single-agent fallback.
        """
        # T-06-06: validate agents_config_path is inside cwd before opening
        cfg_path_str = self._settings.agents_config_path
        resolved = Path(cfg_path_str).resolve()
        project_root = Path.cwd().resolve()
        if not resolved.is_relative_to(project_root):
            raise ValueError(
                f"agents_config_path {cfg_path_str!r} resolves outside project root "
                f"{project_root} (T-06-06 path traversal mitigation)"
            )

        if not resolved.exists():
            # D-11: backward-compat single-agent fallback using existing AgentSettings
            logger.info("agents_toml_absent_single_agent_fallback", path=cfg_path_str)
            return [AgentLoop(
                bus=self._bus,
                clock=self._clock,
                settings=self._settings,
                llm_provider=self.llm_provider,
                risk_engine=self.risk_engine,
                paper_broker=self.paper_broker,
                decision_logger=self.decision_logger,
                quality_monitor=self.data_pipeline.quality_monitor,
            )]

        # Multi-agent path: load + validate + construct
        with open(resolved, "rb") as f:   # Pitfall 1: binary mode mandatory
            config = tomllib.load(f)

        agent_entries = config.get("agents", [])
        if not agent_entries:
            raise ValueError(
                f"agents.toml at {cfg_path_str!r} found but contains no [[agents]] entries"
            )

        # Pitfall 7: validate required fields BEFORE constructing anything
        for idx, agent_cfg in enumerate(agent_entries):
            for required_key in ("id", "model", "symbols"):
                if required_key not in agent_cfg:
                    raise ValueError(
                        f"agents.toml entry [{idx}] missing required field "
                        f"{required_key!r}: {agent_cfg}"
                    )

        # Reject duplicate IDs (T-06-17 spoofing/confusion mitigation)
        ids = [e["id"] for e in agent_entries]
        if len(ids) != len(set(ids)):
            duplicates = [i for i in ids if ids.count(i) > 1]
            raise ValueError(
                f"agents.toml contains duplicate agent IDs: {sorted(set(duplicates))}"
            )

        loops: list[AgentLoop] = []
        for agent_cfg in agent_entries:
            # Per-agent LLMProvider — different model per agent (D-05).
            # SimpleNamespace lets us pass overrides without constructing a full AgentSettings.
            provider_name = agent_cfg.get("provider", "anthropic")
            agent_settings_override = SimpleNamespace(
                llm_provider=provider_name,
                llm_model=agent_cfg["model"],
                context_bars=self._settings.agent.context_bars,
                reasoning_db=self._settings.agent.reasoning_db,
            )
            per_agent_llm = LLMProvider(settings=agent_settings_override)

            # Per-agent DecisionLogger (Pitfall 5: aiosqlite is not safe across shared connections)
            per_agent_logger = DecisionLogger(db_path=self._settings.agent.reasoning_db)

            loops.append(AgentLoop(
                bus=self._bus,
                clock=self._clock,
                settings=self._settings,
                llm_provider=per_agent_llm,
                risk_engine=self.risk_engine,
                paper_broker=self.paper_broker,
                decision_logger=per_agent_logger,
                quality_monitor=self.data_pipeline.quality_monitor,
                agent_id=agent_cfg["id"],
                symbols=set(agent_cfg["symbols"]),
                system_prompt=agent_cfg.get("system_prompt"),
            ))

        logger.info(
            "agents_toml_loaded",
            path=cfg_path_str,
            agent_count=len(loops),
            agent_ids=ids,
        )
        return loops

    async def start(self, *, run_adapters: bool = True) -> None:
        """Start the pipeline. Live mode: orders_table → kill_server task → reconcile → agent_loops → data_pipeline."""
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

        # Common (paper + live): Phase 6 — start all agent loops (populated by _load_agent_loops)
        for loop in self._agent_loops:
            await loop.start()
        await self.data_pipeline.start(run_adapters=run_adapters)
        logger.info(
            "trading_pipeline_started",
            run_adapters=run_adapters,
            execution_mode=self._settings.execution_mode,
            kill_server_active=self._kill_server is not None,
            broker_count=2 if self._settings.execution_mode == "live" else 1,
            agent_count=len(self._agent_loops),
        )

    async def stop(self) -> None:
        """Stop in reverse construction order."""
        # Common: Phase 6 — stop agent loops in reverse construction order
        await self.data_pipeline.stop()
        for loop in reversed(self._agent_loops):
            await loop.stop()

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

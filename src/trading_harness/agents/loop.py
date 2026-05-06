"""AgentLoop — EventBus subscriber that drives the LangGraph decision cycle (AGENT-02).

On each IndicatorEvent (for non-halted symbols):
  1. Append to per-symbol indicator deque (maxlen=settings.agent.context_bars)
  2. build_snapshot() to serialize buffers
  3. graph.ainvoke() to run 4-node LangGraph cycle
  4. DecisionLogger.write() to persist decision row to SQLite

On each NewsEvent:
  Append to per-symbol news deque (maxlen=10)

Pitfall 5 mitigation: subscribers registered at __init__ time, BEFORE bus.start() is called.
Exception isolation: graph.ainvoke() errors caught in _decide(); bus consumer never crashes.

Security:
- T-03-18: graph.ainvoke exception isolated — logs error and continues
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import DefaultDict

import structlog

from trading_harness.agents.graph import AgentState, build_agent_graph
from trading_harness.agents.llm_provider import LLMProvider
from trading_harness.agents.logger import DecisionLogger, DecisionRow
from trading_harness.agents.snapshot import build_snapshot
from trading_harness.core.bus import EventBus
from trading_harness.core.clock import Clock
from trading_harness.core.events import IndicatorEvent, NewsEvent, PeerSignalEvent
from trading_harness.execution.paper_broker import PaperBroker
from trading_harness.risk.engine import RiskEngine

# WR-02: get_client is stable langfuse API; kept at module level for test-patchability.
# CallbackHandler (langfuse.langchain submodule) is lazy-imported inside the guard only.
# Phase 4: Langfuse v3 import path (Pitfall 1: NOT langfuse.callback — that's v2)
from langfuse import get_client

logger = structlog.get_logger(__name__)

NEWS_BUFFER_MAX = 10
PEER_BUFFER_MAX = 100  # CR-01: bounded peer signal buffer — prevents unbounded growth on halted agents
AGENT_ID_DEFAULT = "single-agent-v1"


class AgentLoop:
    """EventBus subscriber that drives the LangGraph 4-node decision cycle (AGENT-02).

    Subscribes to IndicatorEvent and NewsEvent at construction time (Pitfall 5 ordering).

    Lifecycle:
        loop = AgentLoop(...)     # subscribers registered here
        await loop.start()        # opens DecisionLogger SQLite connection
        await bus.start()         # AFTER construction — Pitfall 5 safe
        # ... events flow through bus ...
        await loop.stop()         # closes DecisionLogger connection
    """

    def __init__(
        self,
        *,
        bus: EventBus,
        clock: Clock,
        settings,
        llm_provider: LLMProvider,
        risk_engine: RiskEngine,
        paper_broker: PaperBroker,
        decision_logger: DecisionLogger,
        quality_monitor=None,
        agent_id: str = AGENT_ID_DEFAULT,
        symbols: set[str] | None = None,
        system_prompt: str | None = None,
    ) -> None:
        self._bus = bus
        self._clock = clock
        self._settings = settings
        self._logger_db = decision_logger
        self._quality_monitor = quality_monitor
        self._agent_id = agent_id
        # Phase 6: per-agent symbol filter (D-05). Empty set = accept all (D-11 backward compat).
        self._symbols: set[str] = symbols or set()
        # Phase 6: per-agent system prompt override (D-05). None = use module SYSTEM_PROMPT (Pitfall 3).
        self._system_prompt: str | None = system_prompt
        # Phase 6: rolling buffer of received peer signals from OTHER agents (D-02, Pitfall 6 bounded).
        # CR-01: use bounded deque so a halted or slow agent cannot accumulate signals indefinitely.
        self._peer_signal_buffer: deque = deque(maxlen=PEER_BUFFER_MAX)

        ctx = settings.agent.context_bars
        self._indicator_buffer: DefaultDict[str, deque] = defaultdict(
            lambda: deque(maxlen=ctx)
        )
        self._news_buffer: DefaultDict[str, deque] = defaultdict(
            lambda: deque(maxlen=NEWS_BUFFER_MAX)
        )

        # Build the 4-node LangGraph before subscribing
        self._graph = build_agent_graph(
            llm_provider=llm_provider,
            risk_engine=risk_engine,
            paper_broker=paper_broker,
            bus=bus,
            clock=clock,
            agent_id=agent_id,
            system_prompt=self._system_prompt,  # Phase 6: per-agent override (Pitfall 3)
        )

        # Phase 4: Initialize Langfuse singleton once (D-03). Tracking gates on:
        #   1. settings.observability.enabled (allow disabling for local dev)
        #   2. Both keys present (avoid SDK errors on first flush attempt)
        self._langfuse_active: bool = False
        if settings.observability.enabled and settings.observability.langfuse_public_key and settings.observability.langfuse_secret_key:
            # WR-02: lazy import — only loaded when observability is active.
            from langfuse import Langfuse
            Langfuse(
                public_key=settings.observability.langfuse_public_key,
                secret_key=settings.observability.langfuse_secret_key,
                host=settings.observability.langfuse_host,
            )
            self._langfuse_active = True
            logger.info("langfuse_initialized", host=settings.observability.langfuse_host)
        else:
            logger.warning(
                "langfuse_tracing_disabled",
                enabled=settings.observability.enabled,
                keys_present=bool(settings.observability.langfuse_public_key and settings.observability.langfuse_secret_key),
            )

        # Pitfall 5: subscribe BEFORE bus.start() — at construction time
        @bus.subscribe(IndicatorEvent)
        async def _on_indicator_subscriber(event: IndicatorEvent) -> None:
            await self._on_indicator(event)

        @bus.subscribe(NewsEvent)
        async def _on_news_subscriber(event: NewsEvent) -> None:
            self._news_buffer[event.symbol].append(event)

        # Phase 6: subscribe to peer signals (Pitfall 5: at __init__, before bus.start).
        # D-04 self-exclusion: ignore own broadcasts (Pitfall 4).
        @bus.subscribe(PeerSignalEvent)
        async def _on_peer_signal_subscriber(event: PeerSignalEvent) -> None:
            if event.agent_id != self._agent_id:
                self._peer_signal_buffer.append(event)

    async def start(self) -> None:
        """Open DecisionLogger SQLite connection (idempotent — safe to await before bus.start)."""
        await self._logger_db.start()

    async def stop(self) -> None:
        """Close DecisionLogger SQLite connection and flush Langfuse queue (Pitfall 2)."""
        await self._logger_db.stop()
        if self._langfuse_active:
            get_client().shutdown()

    async def _on_indicator(self, event: IndicatorEvent) -> None:
        """Handle IndicatorEvent: gate on symbol filter, halted symbols, buffer, then decide."""
        # Phase 6: symbol filter — skip symbols not configured for this agent (D-05).
        # Empty self._symbols means accept all (D-11 backward compat).
        if self._symbols and event.symbol not in self._symbols:
            return
        if self._quality_monitor and event.symbol in self._quality_monitor.halted_symbols:
            return
        self._indicator_buffer[event.symbol].append(event)
        await self._decide(event.symbol)

    async def _decide(self, symbol: str) -> None:
        """Run one full decision cycle for the given symbol.

        Builds snapshot → snapshots+clears peer buffer → invokes graph → publishes
        PeerSignalEvent (D-01, D-04) → writes DecisionRow.

        Phase 6 invariants:
        - Peer buffer snapshot+clear BEFORE graph.ainvoke (Pitfall 6 bounded buffer).
        - PeerSignalEvent publish in its own try/except so failure does NOT prevent
          DecisionRow logging.
        - Self-exclusion is enforced by the subscriber (Pitfall 4); buffer never contains own signals.

        Exception isolation: any graph.ainvoke error is caught here; bus consumer survives.
        """
        snapshot = build_snapshot(
            symbol=symbol,
            indicator_buffer=self._indicator_buffer[symbol],
            news_buffer=self._news_buffer[symbol],
            context_bars_target=self._settings.agent.context_bars,
        )

        # Phase 6 (Pitfall 6): atomic swap — replaces buffer in a single assignment so any
        # PeerSignalEvent appended between a two-step snapshot+clear cannot be silently dropped.
        # WR-04: snapshot-then-clear replaced with atomic swap.
        peer_signals_snapshot, self._peer_signal_buffer = (
            list(self._peer_signal_buffer),
            deque(maxlen=PEER_BUFFER_MAX),
        )

        initial_state: AgentState = {
            "symbol": symbol,
            "snapshot": snapshot,
            "peer_signals": peer_signals_snapshot,  # Phase 6 (D-02)
        }
        # Phase 4: Inject per-cycle Langfuse handler (D-03, Pattern 2)
        invoke_config: dict = {}
        if self._langfuse_active:
            from langfuse.langchain import CallbackHandler  # WR-02: lazy import — only when active
            invoke_config = {"callbacks": [CallbackHandler()]}
        try:
            final_state = await self._graph.ainvoke(initial_state, config=invoke_config)
        except Exception as exc:
            # T-03-18: exception isolation — never crash the bus consumer
            logger.error("agent_cycle_failed", symbol=symbol, exc_info=True)
            final_state = {
                "symbol": symbol,
                "snapshot": snapshot,
                "snapshot_json": "",
                "prompt": "",
                "llm_response": "",
                "trade_signal": None,
                "risk_outcome": f"error: {exc}",
                "fill_event": None,
                "error": str(exc),
            }

        # D-15: persist decision row
        # Skip if no signal was produced (e.g. LLM error before signal stamping)
        signal = final_state.get("trade_signal")
        if signal is None:
            return

        # Phase 6 (D-01, D-04): publish PeerSignalEvent so OTHER agents receive
        # this decision as context. Wrapped in its own try/except so a publish
        # failure does NOT prevent DecisionRow logging below.
        try:
            await self._bus.publish(PeerSignalEvent(
                agent_id=self._agent_id,
                symbol=symbol,
                direction=signal.direction,
                confidence=signal.confidence,
                rationale=signal.rationale,
            ))
        except Exception:
            logger.error("peer_signal_publish_failed", symbol=symbol, exc_info=True)

        row = DecisionRow(
            ts=self._clock.now(),
            symbol=symbol,
            agent_id=self._agent_id,
            snapshot=snapshot,
            prompt=final_state.get("prompt", ""),
            llm_response=final_state.get("llm_response", ""),
            signal=signal,
            risk_outcome=final_state.get("risk_outcome", "unknown"),
            fill_outcome=final_state.get("fill_event"),
        )
        try:
            await self._logger_db.write(row)
        except Exception:
            logger.error("decision_log_write_failed", symbol=symbol, exc_info=True)

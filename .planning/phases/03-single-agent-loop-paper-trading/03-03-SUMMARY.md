---
phase: 03-single-agent-loop-paper-trading
plan: "03"
subsystem: risk-engine-paper-broker
tags: [risk, paper_broker, execution, kill_switch, tdd, wave2]
dependency_graph:
  requires:
    - "TradeSignal, FillEvent from trading_harness.core.events (03-01)"
    - "RiskSettings.max_position_pct, max_trade_size, daily_loss_pct (03-01)"
    - "KillSwitch from trading_harness.core.kill_switch (Phase 1)"
    - "EventBus, Clock from trading_harness.core (Phase 1)"
  provides:
    - "RiskEngine, RiskViolationError, PortfolioState from trading_harness.risk"
    - "PaperBroker, Position, SLIPPAGE_BPS from trading_harness.execution"
    - "PortfolioStateImpl satisfying PortfolioState protocol"
  affects:
    - "03-05: wires RiskEngine + PaperBroker into LangGraph nodes"
    - "Any component needing pre-fill risk approval"
tech_stack:
  added: []
  patterns:
    - "Protocol class for PortfolioState (structural subtyping — RiskEngine decoupled from PaperBroker)"
    - "TDD RED/GREEN cycle: failing stubs replaced with full coverage"
    - "Pitfall 4 ordering: kill_switch.trigger() BEFORE raise in daily loss halt"
    - "Pitfall 5: @bus.subscribe(BarEvent) at PaperBroker.__init__ time"
    - "Weighted average entry price on consecutive BUY fills"
key_files:
  created:
    - "src/trading_harness/risk/engine.py"
    - "src/trading_harness/execution/paper_broker.py"
  modified:
    - "src/trading_harness/risk/__init__.py"
    - "src/trading_harness/execution/__init__.py"
    - "tests/risk/test_engine.py"
    - "tests/execution/test_paper_broker.py"
decisions:
  - "PortfolioState as Protocol (not ABC) decouples RiskEngine from PaperBroker — any snapshot satisfying the structural interface works"
  - "PortfolioStateImpl._portfolio_value is a property on PaperBroker itself; snapshot captures it at call time"
  - "daily_loss_pct in PortfolioStateImpl = max(0, -realized_pnl_today) / portfolio_value — loss is positive percentage"
  - "SELL fills track realized_pnl_today via (fill_price - avg_entry_price) * quantity"
metrics:
  duration: "~12 minutes"
  completed: "2026-05-04"
  tasks_completed: 2
  files_modified: 4
  files_created: 2
---

# Phase 03 Plan 03: RiskEngine + PaperBroker Summary

**One-liner:** Pure Python RiskEngine with 3 hard rules (per-trade cap, position cap, daily loss halt with KillSwitch) and PaperBroker with deterministic 5 bps slippage, position tracking, and FillEvent publishing.

## Tasks Completed

| Task | Name | Commit (RED) | Commit (GREEN) | Tests |
|------|------|-------------|----------------|-------|
| 1 | RiskEngine + RiskViolationError + PortfolioState | dcfeff9 | f4600b0 | 10 passing |
| 2 | PaperBroker + Position + PortfolioStateImpl | 8793a85 | b5b5352 | 10 passing |

## RiskEngine API (for plan 03-05)

```python
from trading_harness.risk import RiskEngine, RiskViolationError, PortfolioState

# Construct once at startup
engine = RiskEngine(settings=settings.risk, kill_switch=kill_switch)

# Call synchronously inside the LangGraph risk_node
try:
    engine.check(signal, broker.get_portfolio_state())
except RiskViolationError as e:
    # Signal rejected — publish SystemEvent(RISK_VIOLATION) then continue
    pass
```

### Hard rules (checked in order)

| Rule | Condition | Kill switch? | Error message |
|------|-----------|-------------|---------------|
| Daily loss halt | `portfolio.daily_loss_pct >= settings.daily_loss_pct` | YES (before raise) | `"daily loss halt triggered — kill switch engaged"` |
| Per-trade cap | `signal.size > settings.max_trade_size` | No | `"per-trade cap: size=X% > limit=25.00%"` |
| Position cap | `position_pct(symbol) + signal.size > settings.max_position_pct` | No | `"position cap: current=X% + new=Y% > limit=20.00%"` |

HOLD signals bypass all checks (D-05).

## PaperBroker API (for plan 03-05)

```python
from trading_harness.execution import PaperBroker, SLIPPAGE_BPS

# Construct BEFORE bus.start() — subscribes to BarEvent at init (Pitfall 5)
broker = PaperBroker(bus=bus, clock=clock)

# In LangGraph execution_node (after risk approval):
fill = await broker.fill(signal, mid_price=current_mid)
# Returns None for HOLD; FillEvent for BUY/SELL

# For RiskEngine.check():
portfolio_state = broker.get_portfolio_state()
engine.check(signal, portfolio_state)
```

### Slippage formula

```python
SLIPPAGE_BPS = 5  # module constant, not configurable
BUY fill_price  = mid_price * 1.0005
SELL fill_price = mid_price * 0.9995
```

### Position tracking

- `_positions: dict[str, Position]` keyed by symbol
- `Position.avg_entry_price` = quantity-weighted average of all BUY fill prices
- `Position.latest_price` updated on every BarEvent (subscriber at init)
- `Position.unrealized_pnl` = `(latest_price - avg_entry_price) * quantity`

## PortfolioState Protocol

Both `PortfolioStateImpl` (from `get_portfolio_state()`) and any `SimpleNamespace` satisfying the structural interface can be passed to `RiskEngine.check()`:

```python
class PortfolioState(Protocol):
    @property
    def daily_loss_pct(self) -> float: ...
    def position_pct(self, symbol: str) -> float: ...
```

## How plan 03-05 should compose these components

```python
# Wiring in TradingPipeline or main entrypoint (before bus.start()):
kill_switch = KillSwitch(bus)
risk_engine = RiskEngine(settings=settings.risk, kill_switch=kill_switch)
paper_broker = PaperBroker(bus=bus, clock=clock)  # subscribes to BarEvent here

# Inside LangGraph risk_node (synchronous):
def risk_node(state: AgentState) -> AgentState:
    signal = state["signal"]
    try:
        risk_engine.check(signal, paper_broker.get_portfolio_state())
        return {**state, "risk_approved": True}
    except RiskViolationError as e:
        # Publish SystemEvent(RISK_VIOLATION) — see plan 03-05
        return {**state, "risk_approved": False, "rejection_reason": str(e)}

# Inside LangGraph execution_node (async):
async def execution_node(state: AgentState) -> AgentState:
    if not state.get("risk_approved"):
        return state
    fill = await paper_broker.fill(state["signal"], mid_price=state["mid_price"])
    return {**state, "fill": fill}
```

## Deviations from Plan

None — plan executed exactly as written.

## Known Stubs

None. Both components are fully implemented.

## Threat Surface Scan

No new network endpoints, auth paths, or external I/O introduced. All components are pure in-process Python.

## TDD Gate Compliance

| Gate | Commit | Status |
|------|--------|--------|
| RED (Task 1) | dcfeff9 | test(03-03): add failing tests for RiskEngine RISK-01 |
| GREEN (Task 1) | f4600b0 | feat(03-03): implement RiskEngine... |
| RED (Task 2) | 8793a85 | test(03-03): add failing tests for PaperBroker RISK-02 |
| GREEN (Task 2) | b5b5352 | feat(03-03): implement PaperBroker... |

Both tasks followed strict RED → GREEN ordering. No REFACTOR needed.

## Self-Check: PASSED

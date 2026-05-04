---
phase: 03-single-agent-loop-paper-trading
reviewed: 2026-05-03T00:00:00Z
depth: standard
files_reviewed: 26
files_reviewed_list:
  - src/trading_harness/agents/__init__.py
  - src/trading_harness/agents/graph.py
  - src/trading_harness/agents/llm_provider.py
  - src/trading_harness/agents/logger.py
  - src/trading_harness/agents/loop.py
  - src/trading_harness/agents/pipeline.py
  - src/trading_harness/agents/snapshot.py
  - src/trading_harness/config/settings.py
  - src/trading_harness/core/events.py
  - src/trading_harness/execution/__init__.py
  - src/trading_harness/execution/paper_broker.py
  - src/trading_harness/risk/__init__.py
  - src/trading_harness/risk/engine.py
  - tests/agents/__init__.py
  - tests/agents/test_agent_loop.py
  - tests/agents/test_decision_logger.py
  - tests/agents/test_graph.py
  - tests/agents/test_provider_abstraction.py
  - tests/agents/test_snapshot.py
  - tests/agents/test_trading_pipeline_integration.py
  - tests/config/test_agent_settings.py
  - tests/conftest.py
  - tests/core/test_events_phase3.py
  - tests/execution/__init__.py
  - tests/execution/test_paper_broker.py
  - tests/risk/__init__.py
  - tests/risk/test_engine.py
findings:
  critical: 2
  warning: 4
  info: 2
  total: 8
status: issues_found
---

# Phase 3: Code Review Report

**Reviewed:** 2026-05-03
**Depth:** standard
**Files Reviewed:** 26
**Status:** issues_found

## Summary

Phase 3 implements the single-agent LangGraph decision loop, paper broker, risk engine, and decision logger. The overall structure is sound: Pitfall 5 (subscriber registration ordering), clock injection, and exception isolation are all correctly applied. The 4-node graph, AgentLoop, and TradingPipeline lifecycle are well-designed.

Two blockers were found. The first is a path traversal bypass in `_validate_db_path` that uses string prefix matching without a path separator, allowing a sibling directory to pass validation. The second is a data-loss bug in `PaperBroker.fill` where realized P&L is silently dropped for fully-closed positions, which undermines the daily-loss halt that guards against runaway losses.

Four warnings cover: the LLM being allowed to set an arbitrary `agent_id` on signals it produces (integrity gap), phantom cash creation when selling without a position, an `assert` guard that evaporates under Python `-O`, and a latent key-collision bug in snapshot construction. Two info items cover dead code and a missing test for the full-position-close P&L scenario.

---

## Critical Issues

### CR-01: Path Traversal Bypass in `_validate_db_path`

**File:** `src/trading_harness/agents/logger.py:88`

**Issue:** The path containment check uses `str(path).startswith(str(project_root))`. Because `str(Path('/home/user/myapp'))` is `/home/user/myapp` (no trailing separator), a path like `/home/user/myapp-evil/secrets.db` passes the check — it is a string-prefix match of the project root but is NOT a child directory. An attacker who controls `AGENT__REASONING_DB` (e.g., via a malicious `.env`) can write the SQLite file to an arbitrary sibling path outside the project root.

The fix is to use `Path.is_relative_to()`, which is available in Python 3.9+ (the project requires 3.11+).

```python
# Before (buggy):
if not str(path).startswith(str(project_root)):
    raise ValueError(...)

# After (correct):
if not path.is_relative_to(project_root):
    raise ValueError(
        f"reasoning_db path {db_path!r} resolves outside project root {project_root}"
    )
```

---

### CR-02: Realized P&L Silently Dropped on Full Position Close

**File:** `src/trading_harness/execution/paper_broker.py:165-171`

**Issue:** When a SELL fill fully closes a position, `_update_position_sell` deletes the position entry from `self._positions` (line 208-209). The realized P&L tracking code that immediately follows (lines 169-171) then checks `if signal.symbol in self._positions`, which is now `False` — so `self._realized_pnl_today` is never updated for any fully-closing SELL.

This silences the daily-loss accumulator for the most common trading outcome (entering and fully exiting a position). Since `PortfolioStateImpl.daily_loss_pct` is derived directly from `_realized_pnl_today`, the daily-loss halt in `RiskEngine` will never fire on accumulated losses from closed positions. This defeats a core safety mechanism.

```python
# Before (buggy — reads _positions AFTER _update_position_sell may have deleted it):
self._update_position_sell(signal.symbol, quantity, fill_price)
self._cash += notional
if signal.symbol in self._positions:   # False after full close
    realized = (fill_price - self._positions[signal.symbol].avg_entry_price) * quantity
    self._realized_pnl_today += realized

# After (correct — capture avg_entry_price BEFORE mutation):
if signal.symbol in self._positions:
    avg_entry = self._positions[signal.symbol].avg_entry_price
    realized = (fill_price - avg_entry) * quantity
    self._realized_pnl_today += realized
self._update_position_sell(signal.symbol, quantity, fill_price)
self._cash += notional
```

---

## Warnings

### WR-01: LLM-Controlled `agent_id` on TradeSignal — No Harness Override

**File:** `src/trading_harness/agents/graph.py:50,91`

**Issue:** `build_agent_graph` accepts `agent_id` as a parameter (line 50) and the docstring says it is used for logging, but the parameter is never referenced inside any of the four graph nodes. The `call_llm` node stamps only the `timestamp` via `model_copy` (line 91), leaving `agent_id` as whatever the structured LLM output returns. Since `TradeSignal.agent_id` is a required field that the LLM must populate, the LLM controls its own identity. A misconfigured or adversarially prompted model could write any string to `agent_id`, misattributing decisions in the SQLite log and any downstream audit trail.

```python
# In call_llm node, stamp both timestamp AND agent_id:
stamped = signal.model_copy(update={"timestamp": clock.now(), "agent_id": agent_id})
```

---

### WR-02: SELL Without Position Creates Phantom Cash

**File:** `src/trading_harness/execution/paper_broker.py:165-167`

**Issue:** When `_update_position_sell` is called for a symbol with no existing position, it logs a warning and returns early (lines 203-205). However, the `fill()` method still executes `self._cash += notional` (line 167) and publishes a `FillEvent`. This increases the portfolio's cash balance without any corresponding asset being sold, creating a "free money" scenario. This can occur when the LLM emits a SELL signal for a symbol it has never bought, and neither the risk engine nor the paper broker blocks it (the risk engine position-cap check passes because `position_pct` returns 0.0).

```python
# In fill(), before calling _update_position_sell, guard against selling without position:
if signal.direction == "SELL" and signal.symbol not in self._positions:
    logger.warning("sell_without_position_rejected", symbol=signal.symbol)
    return None  # or raise, depending on desired behavior
```

---

### WR-03: `assert` Guard in Production Code Stripped by `-O`

**File:** `src/trading_harness/agents/logger.py:140`

**Issue:** `DecisionLogger.write()` guards against premature calls with `assert self._conn is not None`. Python's `-O` (optimize) flag silently strips `assert` statements, so in an optimized deployment the check disappears entirely. If `write()` is called before `start()`, the subsequent `self._conn.execute(...)` will raise `AttributeError: 'NoneType' object has no attribute 'execute'` — a confusing error instead of the intended message.

```python
# Replace assert with an explicit runtime guard:
if self._conn is None:
    raise RuntimeError("DecisionLogger.start() must be called before write()")
```

---

### WR-04: Latent Key Collision in Snapshot Indicator Dict

**File:** `src/trading_harness/agents/snapshot.py:44-50`

**Issue:** The indicator dict is built with an explicit `"ts"` key followed by `**ev.values`:

```python
{
    "ts": ev.bar_start_time.isoformat(),
    **{k: v for k, v in ev.values.items()},
}
```

In Python, later dict entries overwrite earlier ones. If any indicator in `ev.values` ever uses `"ts"` as a key, the bar timestamp is silently replaced with the indicator's float value. The `IndicatorEngine` currently uses `sma_N`, `rsi_N`, and `vwap` — no collision today — but the `IndicatorEvent.values` field has no validation constraint preventing `"ts"` as a key. A future developer adding a new indicator named `ts` would produce silent, hard-to-debug data corruption in the LLM prompt.

```python
# Place explicit keys AFTER the spread so they always win:
{
    **{k: v for k, v in ev.values.items()},
    "ts": ev.bar_start_time.isoformat(),  # always overwrites any "ts" from values
}
```

Alternatively, add a `field_validator` on `IndicatorEvent.values` that rejects reserved keys.

---

## Info

### IN-01: Unused `_initial_capital` Attribute in `PaperBroker`

**File:** `src/trading_harness/execution/paper_broker.py:106`

**Issue:** `self._initial_capital = INITIAL_CAPITAL` is assigned in `__init__` but never read anywhere in the class or tests. This is dead code.

**Fix:** Remove the unused attribute, or use it in `daily_loss_pct` as the denominator (using initial capital rather than current portfolio value is a common convention for drawdown calculation).

---

### IN-02: No Test Coverage for Full-Position-Close Realized P&L (Related to CR-02)

**File:** `tests/execution/test_paper_broker.py`

**Issue:** The test suite has no test case that buys a position, sells it entirely, and then asserts that `daily_loss_pct > 0` (or `_realized_pnl_today != 0`). This gap allowed CR-02 to go undetected. The existing `test_get_portfolio_state_satisfies_protocol` only checks that `daily_loss_pct` is a float, not that it tracks losses correctly.

**Fix:** Add a test:
```python
async def test_full_close_records_realized_pnl(bus, sim_clock):
    broker = _make_broker(bus, sim_clock)
    await broker.fill(_make_signal("BUY", size=0.10), mid_price=100.0)
    await broker.fill(_make_signal("SELL", size=0.10), mid_price=90.0)
    # After selling at a loss, realized PnL should be negative
    assert broker._realized_pnl_today < 0
    state = broker.get_portfolio_state()
    assert state.daily_loss_pct > 0
```

---

_Reviewed: 2026-05-03_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_

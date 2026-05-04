"""Tests for RISK-01: RiskEngine hard-rule enforcement (D-09, D-10, D-11)."""
import pytest
from types import SimpleNamespace
from unittest.mock import MagicMock


# ---------------------------------------------------------------------------
# Factory helpers
# ---------------------------------------------------------------------------

def _make_signal(direction="BUY", size=0.10, symbol="BTC/USDT"):
    from trading_harness.core.events import TradeSignal
    return TradeSignal(
        symbol=symbol,
        direction=direction,
        size=size,
        rationale="test signal",
        agent_id="test-agent",
    )


def _make_portfolio(daily_loss_pct=0.0, position_pct=0.0):
    """Return a SimpleNamespace that satisfies the PortfolioState protocol."""
    return SimpleNamespace(
        daily_loss_pct=daily_loss_pct,
        position_pct=lambda symbol: position_pct,
    )


def _make_settings(
    max_position_pct=0.20,
    max_trade_size=0.25,
    daily_loss_pct=0.10,
):
    return SimpleNamespace(
        max_position_pct=max_position_pct,
        max_trade_size=max_trade_size,
        daily_loss_pct=daily_loss_pct,
    )


def _make_engine(settings=None, kill_switch=None):
    from trading_harness.risk.engine import RiskEngine
    if settings is None:
        settings = _make_settings()
    if kill_switch is None:
        kill_switch = MagicMock()
    return RiskEngine(settings=settings, kill_switch=kill_switch)


# ---------------------------------------------------------------------------
# RISK-01 tests
# ---------------------------------------------------------------------------

def test_hold_signal_passes_unchanged():
    """D-05: HOLD signal never raises even when portfolio is at limit."""
    engine = _make_engine()
    # Portfolio at full position cap — still passes for HOLD
    portfolio = _make_portfolio(daily_loss_pct=0.05, position_pct=0.20)
    signal = _make_signal(direction="HOLD", size=0.0)
    # Should not raise
    engine.check(signal, portfolio)


def test_per_trade_cap_rejects_oversized_trade():
    """D-09: BUY signal with size=0.30 > max_trade_size=0.25 raises RiskViolationError."""
    from trading_harness.risk.engine import RiskViolationError
    engine = _make_engine()
    portfolio = _make_portfolio()
    signal = _make_signal(direction="BUY", size=0.30)
    with pytest.raises(RiskViolationError, match="per-trade cap"):
        engine.check(signal, portfolio)


def test_per_trade_cap_error_contains_limit_as_percentage():
    """RiskViolationError message must contain limit formatted as percentage."""
    from trading_harness.risk.engine import RiskViolationError
    engine = _make_engine()
    portfolio = _make_portfolio()
    signal = _make_signal(direction="BUY", size=0.30)
    with pytest.raises(RiskViolationError, match="25.00%"):
        engine.check(signal, portfolio)


def test_position_cap_rejects_combined_overflow():
    """D-09: existing=0.15 + new=0.10 = 0.25 > max_position_pct=0.20 raises RiskViolationError."""
    from trading_harness.risk.engine import RiskViolationError
    engine = _make_engine()
    portfolio = _make_portfolio(position_pct=0.15)
    signal = _make_signal(direction="BUY", size=0.10)
    with pytest.raises(RiskViolationError, match="position cap"):
        engine.check(signal, portfolio)


def test_position_cap_passes_when_combined_within_limit():
    """D-09: existing=0.05 + new=0.10 = 0.15 <= max_position_pct=0.20 should pass."""
    engine = _make_engine()
    portfolio = _make_portfolio(position_pct=0.05)
    signal = _make_signal(direction="BUY", size=0.10)
    # Should not raise
    engine.check(signal, portfolio)


def test_daily_loss_halt_triggers_kill_switch():
    """D-10: daily loss >= threshold triggers kill_switch.trigger() exactly once."""
    kill_switch = MagicMock()
    engine = _make_engine(kill_switch=kill_switch)
    portfolio = _make_portfolio(daily_loss_pct=0.11)  # > 0.10 limit
    signal = _make_signal(direction="BUY", size=0.05)
    try:
        engine.check(signal, portfolio)
    except Exception:
        pass
    kill_switch.trigger.assert_called_once()


def test_daily_loss_halt_raises_after_trigger():
    """D-10: daily loss halt raises RiskViolationError after triggering kill switch."""
    from trading_harness.risk.engine import RiskViolationError
    kill_switch = MagicMock()
    engine = _make_engine(kill_switch=kill_switch)
    portfolio = _make_portfolio(daily_loss_pct=0.11)
    signal = _make_signal(direction="BUY", size=0.05)
    with pytest.raises(RiskViolationError):
        engine.check(signal, portfolio)


def test_per_trade_violation_does_not_trigger_kill_switch():
    """Per-trade cap violation must NOT call kill_switch.trigger() (only daily loss does)."""
    kill_switch = MagicMock()
    engine = _make_engine(kill_switch=kill_switch)
    portfolio = _make_portfolio()
    signal = _make_signal(direction="BUY", size=0.30)
    try:
        engine.check(signal, portfolio)
    except Exception:
        pass
    kill_switch.trigger.assert_not_called()


def test_daily_loss_exactly_at_threshold_halts():
    """D-10: daily_loss_pct == limit (boundary) should trigger halt."""
    from trading_harness.risk.engine import RiskViolationError
    kill_switch = MagicMock()
    engine = _make_engine(kill_switch=kill_switch)
    portfolio = _make_portfolio(daily_loss_pct=0.10)  # exactly at limit
    signal = _make_signal(direction="BUY", size=0.05)
    with pytest.raises(RiskViolationError):
        engine.check(signal, portfolio)
    kill_switch.trigger.assert_called_once()


def test_sell_signal_checks_position_cap():
    """SELL signals (not HOLD) are also checked against caps."""
    from trading_harness.risk.engine import RiskViolationError
    engine = _make_engine()
    portfolio = _make_portfolio()
    signal = _make_signal(direction="SELL", size=0.30)  # exceeds per-trade cap
    with pytest.raises(RiskViolationError, match="per-trade cap"):
        engine.check(signal, portfolio)

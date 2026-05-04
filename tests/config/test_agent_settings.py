"""Phase 3 tests for AgentSettings and extended RiskSettings.

TDD Wave 0: tests written first (RED), then settings.py extended (GREEN).
"""
import pytest
from pydantic import ValidationError


# ---------------------------------------------------------------------------
# AgentSettings tests
# ---------------------------------------------------------------------------

def test_agent_settings_default_provider(mock_env):
    """AgentSettings defaults llm_provider to 'anthropic'."""
    from trading_harness.config.settings import AgentSettings
    s = AgentSettings()
    assert s.llm_provider == "anthropic"


def test_agent_settings_default_model(mock_env):
    """AgentSettings defaults llm_model to 'claude-sonnet-4-6'."""
    from trading_harness.config.settings import AgentSettings
    s = AgentSettings()
    assert s.llm_model == "claude-sonnet-4-6"


def test_agent_settings_default_context_bars(mock_env):
    """AgentSettings defaults context_bars to 3."""
    from trading_harness.config.settings import AgentSettings
    s = AgentSettings()
    assert s.context_bars == 3


def test_agent_settings_default_reasoning_db(mock_env):
    """AgentSettings defaults reasoning_db to 'data/reasoning.db'."""
    from trading_harness.config.settings import AgentSettings
    s = AgentSettings()
    assert s.reasoning_db == "data/reasoning.db"


def test_agent_settings_context_bars_rejects_zero(mock_env):
    """AgentSettings rejects context_bars=0 (gt=0 constraint)."""
    from trading_harness.config.settings import AgentSettings
    with pytest.raises(ValidationError):
        AgentSettings(context_bars=0)


def test_agent_settings_context_bars_rejects_negative(mock_env):
    """AgentSettings rejects context_bars=-1 (gt=0 constraint)."""
    from trading_harness.config.settings import AgentSettings
    with pytest.raises(ValidationError):
        AgentSettings(context_bars=-1)


def test_agent_settings_no_api_key_fields(mock_env):
    """AgentSettings must NOT have api_key fields (INFRA-04 compliance)."""
    from trading_harness.config.settings import AgentSettings
    s = AgentSettings()
    assert not hasattr(s, "api_key"), "AgentSettings must not have api_key field (INFRA-04)"
    assert not hasattr(s, "anthropic_api_key"), "No anthropic_api_key in AgentSettings (INFRA-04)"
    assert not hasattr(s, "openai_api_key"), "No openai_api_key in AgentSettings (INFRA-04)"


# ---------------------------------------------------------------------------
# RiskSettings extended fields tests
# ---------------------------------------------------------------------------

def test_risk_settings_default_max_position_pct(mock_env):
    """RiskSettings defaults max_position_pct to 0.20."""
    from trading_harness.config.settings import RiskSettings
    s = RiskSettings()
    assert s.max_position_pct == pytest.approx(0.20)


def test_risk_settings_default_max_trade_size(mock_env):
    """RiskSettings defaults max_trade_size to 0.25."""
    from trading_harness.config.settings import RiskSettings
    s = RiskSettings()
    assert s.max_trade_size == pytest.approx(0.25)


def test_risk_settings_default_daily_loss_pct(mock_env):
    """RiskSettings defaults daily_loss_pct to 0.10."""
    from trading_harness.config.settings import RiskSettings
    s = RiskSettings()
    assert s.daily_loss_pct == pytest.approx(0.10)


def test_risk_settings_max_position_pct_rejects_zero(mock_env):
    """RiskSettings rejects max_position_pct=0 (gt=0.0 constraint)."""
    from trading_harness.config.settings import RiskSettings
    with pytest.raises(ValidationError):
        RiskSettings(max_position_pct=0.0)


def test_risk_settings_max_trade_size_rejects_gt_one(mock_env):
    """RiskSettings rejects max_trade_size > 1.0 (le=1.0 constraint)."""
    from trading_harness.config.settings import RiskSettings
    with pytest.raises(ValidationError):
        RiskSettings(max_trade_size=1.5)


def test_risk_settings_daily_loss_pct_rejects_zero(mock_env):
    """RiskSettings rejects daily_loss_pct=0.0 (gt=0.0 constraint)."""
    from trading_harness.config.settings import RiskSettings
    with pytest.raises(ValidationError):
        RiskSettings(daily_loss_pct=0.0)


# ---------------------------------------------------------------------------
# Settings root: agent nested field
# ---------------------------------------------------------------------------

def test_settings_has_agent_field(mock_env):
    """Settings root has an agent field with an AgentSettings instance."""
    from trading_harness.config.settings import Settings
    s = Settings()
    assert s.agent is not None
    assert s.agent.llm_provider == "anthropic"
    assert s.agent.context_bars == 3


# ---------------------------------------------------------------------------
# Env var override tests
# ---------------------------------------------------------------------------

def test_agent_context_bars_env_override(monkeypatch):
    """AGENT__CONTEXT_BARS=5 env var overrides context_bars via env_nested_delimiter."""
    from trading_harness.config.settings import Settings
    monkeypatch.setenv("BINANCE_API_KEY", "test-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "test-secret")
    monkeypatch.setenv("AGENT__CONTEXT_BARS", "5")
    s = Settings()
    assert s.agent.context_bars == 5


def test_risk_daily_loss_pct_env_override(monkeypatch):
    """RISK__DAILY_LOSS_PCT=0.05 env var overrides daily_loss_pct via env_nested_delimiter."""
    from trading_harness.config.settings import Settings
    monkeypatch.setenv("BINANCE_API_KEY", "test-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "test-secret")
    monkeypatch.setenv("RISK__DAILY_LOSS_PCT", "0.05")
    s = Settings()
    assert s.risk.daily_loss_pct == pytest.approx(0.05)


def test_agent_llm_provider_env_override(monkeypatch):
    """AGENT__LLM_PROVIDER=openai env var overrides llm_provider."""
    from trading_harness.config.settings import Settings
    monkeypatch.setenv("BINANCE_API_KEY", "test-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "test-secret")
    monkeypatch.setenv("AGENT__LLM_PROVIDER", "openai")
    s = Settings()
    assert s.agent.llm_provider == "openai"

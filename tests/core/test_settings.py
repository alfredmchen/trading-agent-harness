"""Tests for trading_harness.config.settings.

Covers INFRA-04: secrets from .env, fail-fast validation, nested risk settings.
Uses mock_env fixture from conftest.py — never loads real .env in tests.
"""
import sys
import pytest
from pydantic import ValidationError

from trading_harness.config.settings import RiskSettings, Settings, load_settings


# ---------------------------------------------------------------------------
# Settings construction
# ---------------------------------------------------------------------------

class TestSettings:
    def test_settings_loads_from_env(self, mock_env):
        """Settings() constructs successfully when required env vars are set."""
        s = Settings()
        assert s.binance_api_key == "test-api-key"
        assert s.binance_api_secret == "test-api-secret"

    def test_settings_has_risk_defaults(self, mock_env):
        """RiskSettings provides safe defaults when RISK__ vars are not set."""
        s = Settings()
        assert s.risk.max_drawdown_pct == 0.05
        assert s.risk.daily_loss_limit_usd == 1000.0

    def test_settings_fails_without_required_keys(self, monkeypatch):
        """Settings() raises ValidationError when required fields are missing."""
        monkeypatch.delenv("BINANCE_API_KEY", raising=False)
        monkeypatch.delenv("BINANCE_API_SECRET", raising=False)
        # Also prevent loading from .env file by pointing to a nonexistent file
        with pytest.raises((ValidationError, SystemExit)):
            Settings(_env_file="/nonexistent/.env")

    def test_nested_risk_max_drawdown_pct_from_env(self, mock_env, monkeypatch):
        """RISK__MAX_DRAWDOWN_PCT env var overrides the default (Pitfall 4)."""
        monkeypatch.setenv("RISK__MAX_DRAWDOWN_PCT", "0.03")
        s = Settings()
        assert s.risk.max_drawdown_pct == pytest.approx(0.03)

    def test_nested_risk_daily_loss_limit_from_env(self, mock_env, monkeypatch):
        """RISK__DAILY_LOSS_LIMIT_USD env var overrides the default."""
        monkeypatch.setenv("RISK__DAILY_LOSS_LIMIT_USD", "500.0")
        s = Settings()
        assert s.risk.daily_loss_limit_usd == pytest.approx(500.0)

    def test_settings_has_log_level_default(self, mock_env):
        s = Settings()
        assert s.log_level == "INFO"


# ---------------------------------------------------------------------------
# load_settings() fail-fast behavior
# ---------------------------------------------------------------------------

class TestLoadSettings:
    def test_load_settings_succeeds_with_required_env(self, mock_env):
        s = load_settings()
        assert s.binance_api_key == "test-api-key"

    def test_load_settings_exits_with_missing_keys(self, monkeypatch, capsys):
        """load_settings() prints missing key names to stderr and calls SystemExit(1)."""
        monkeypatch.delenv("BINANCE_API_KEY", raising=False)
        monkeypatch.delenv("BINANCE_API_SECRET", raising=False)
        with pytest.raises(SystemExit) as exc_info:
            load_settings(_env_file="/nonexistent/.env")
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "missing required settings" in captured.err.lower() or "missing" in captured.err.lower()

    def test_load_settings_message_names_missing_field(self, monkeypatch, capsys):
        """Error message must name the specific missing key — not a generic error."""
        monkeypatch.delenv("BINANCE_API_KEY", raising=False)
        monkeypatch.delenv("BINANCE_API_SECRET", raising=False)
        with pytest.raises(SystemExit):
            load_settings(_env_file="/nonexistent/.env")
        captured = capsys.readouterr()
        # At least one of the missing field names must appear in stderr
        assert "binance_api_key" in captured.err.lower() or "binance_api_secret" in captured.err.lower()


# ---------------------------------------------------------------------------
# No secrets in source code (INFRA-04 security check)
# ---------------------------------------------------------------------------

class TestNoSecretsInSource:
    def test_api_key_not_hardcoded_in_settings_module(self):
        """The string 'test-api-key' must not appear in settings.py source."""
        import inspect
        from trading_harness.config import settings as settings_module
        source = inspect.getsource(settings_module)
        assert "test-api-key" not in source
        assert "test-api-secret" not in source

    def test_no_real_key_pattern_in_settings_source(self):
        """settings.py must not contain any string that looks like a real API key
        (alphanumeric, 20+ chars). Hardcoded values are never acceptable."""
        import re
        import inspect
        from trading_harness.config import settings as settings_module
        source = inspect.getsource(settings_module)
        # Real API keys are typically 20-64 alphanumeric characters without spaces
        # This pattern catches obvious hardcoded secrets
        suspicious = re.findall(r'["\'][A-Za-z0-9]{20,}["\']', source)
        # Filter out legitimate long strings (like model names, doc strings)
        # A real API key pattern will not contain common English words
        assert len(suspicious) == 0, f"Suspicious hardcoded string(s) found in settings.py: {suspicious}"

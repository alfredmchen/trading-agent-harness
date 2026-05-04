"""Phase 4 tests for ObservabilitySettings — env override and defaults (OBS-01, OBS-03)."""
from __future__ import annotations

import pytest

from trading_harness.config.settings import (
    ObservabilitySettings,
    Settings,
    load_settings,
)


def test_defaults_when_no_env_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """ObservabilitySettings has documented default values when no env vars are set."""
    # Clear any OBSERVABILITY__ env vars from the host shell
    for var in ("OBSERVABILITY__LANGFUSE_PUBLIC_KEY",
                "OBSERVABILITY__LANGFUSE_SECRET_KEY",
                "OBSERVABILITY__LANGFUSE_HOST",
                "OBSERVABILITY__ENABLED",
                "LANGFUSE_PUBLIC_KEY",
                "LANGFUSE_SECRET_KEY",
                "LANGFUSE_HOST"):
        monkeypatch.delenv(var, raising=False)

    obs = ObservabilitySettings(_env_file=None)
    assert obs.langfuse_public_key is None
    assert obs.langfuse_secret_key is None
    assert obs.langfuse_host == "https://cloud.langfuse.com"
    assert obs.enabled is True


def test_settings_observability_default_factory(mock_env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings(...) wires ObservabilitySettings via default_factory."""
    monkeypatch.delenv("OBSERVABILITY__LANGFUSE_PUBLIC_KEY", raising=False)
    settings = load_settings(_env_file=None)
    assert isinstance(settings.observability, ObservabilitySettings)
    assert settings.observability.langfuse_host == "https://cloud.langfuse.com"


def test_env_override_public_key(mock_env, monkeypatch: pytest.MonkeyPatch) -> None:
    """OBSERVABILITY__LANGFUSE_PUBLIC_KEY env var overrides the default."""
    monkeypatch.setenv("OBSERVABILITY__LANGFUSE_PUBLIC_KEY", "pk-test-public")
    monkeypatch.setenv("OBSERVABILITY__LANGFUSE_SECRET_KEY", "sk-test-secret")
    settings = load_settings(_env_file=None)
    assert settings.observability.langfuse_public_key == "pk-test-public"
    assert settings.observability.langfuse_secret_key == "sk-test-secret"


def test_env_override_enabled_false(mock_env, monkeypatch: pytest.MonkeyPatch) -> None:
    """OBSERVABILITY__ENABLED=false parses to enabled=False."""
    monkeypatch.setenv("OBSERVABILITY__ENABLED", "false")
    settings = load_settings(_env_file=None)
    assert settings.observability.enabled is False


def test_env_override_host_only(mock_env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Host override works without setting keys."""
    monkeypatch.setenv("OBSERVABILITY__LANGFUSE_HOST", "https://us.cloud.langfuse.com")
    settings = load_settings(_env_file=None)
    assert settings.observability.langfuse_host == "https://us.cloud.langfuse.com"
    assert settings.observability.langfuse_public_key is None

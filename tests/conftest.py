"""Shared pytest fixtures for the trading harness test suite.

Fixtures here are available to ALL tests without importing.
Test-local fixtures should go in the test file itself.
"""
import pytest
from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# Clock fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sim_clock():
    """A SimulatedClock starting at 2024-01-01T00:00:00Z.
    Import is deferred until plan 03 creates clock.py.
    """
    from trading_harness.core.clock import SimulatedClock
    return SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))


# ---------------------------------------------------------------------------
# Event bus fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def bus():
    """A fresh EventBus for each test.
    Import is deferred until plan 02 creates bus.py.
    """
    from trading_harness.core.bus import EventBus
    return EventBus()


# ---------------------------------------------------------------------------
# Environment fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_env(monkeypatch):
    """Inject minimal required env vars so Settings() succeeds in tests.
    Tests that need settings should use this fixture.
    """
    monkeypatch.setenv("BINANCE_API_KEY", "test-api-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "test-api-secret")
    monkeypatch.setenv("ALPACA_API_KEY", "test-alpaca-key")
    monkeypatch.setenv("ALPACA_API_SECRET", "test-alpaca-secret")
    # Phase 3: LLM API keys (loaded by langchain-anthropic/langchain-openai from env)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    # Phase 3: Agent configuration
    monkeypatch.setenv("AGENT__LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("AGENT__LLM_MODEL", "claude-sonnet-4-6")
    monkeypatch.setenv("AGENT__CONTEXT_BARS", "3")
    # Phase 4: Disable Langfuse network calls in tests (Pitfall 3).
    # CR-02: use the correct Pydantic-Settings env var (OBSERVABILITY__ENABLED via env_nested_delimiter="__").
    # LANGFUSE_TRACING_ENABLED was ignored by Pydantic-Settings entirely.
    monkeypatch.setenv("OBSERVABILITY__ENABLED", "false")

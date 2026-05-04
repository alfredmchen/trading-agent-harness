"""Unit tests for LLMProvider — AGENT-01 provider abstraction (plan 03-02).

All tests use unittest.mock.patch on init_chat_model to avoid real LLM calls.
"""
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from trading_harness.core.events import TradeSignal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _agent_settings(provider: str = "anthropic", model: str = "claude-sonnet-4-6"):
    """Build an AgentSettings instance with the given provider + model."""
    from trading_harness.config.settings import AgentSettings
    return AgentSettings(llm_provider=provider, llm_model=model)


def _valid_trade_signal() -> TradeSignal:
    return TradeSignal(
        symbol="BTC/USDT",
        direction="BUY",
        size=0.1,
        rationale="RSI oversold, SMA uptrend",
        confidence=0.75,
        agent_id="test-agent",
        timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestLLMProviderConstruction:
    """Constructor tests — verify init_chat_model is called with correct args."""

    def test_anthropic_provider_constructs(self):
        """LLMProvider constructs with anthropic settings; calls init_chat_model
        with model='claude-sonnet-4-6', model_provider='anthropic', temperature=0."""
        from trading_harness.agents.llm_provider import LLMProvider

        settings = _agent_settings(provider="anthropic", model="claude-sonnet-4-6")
        mock_llm = MagicMock()
        mock_llm.with_structured_output.return_value = AsyncMock()

        with patch(
            "trading_harness.agents.llm_provider.init_chat_model",
            return_value=mock_llm,
        ) as mock_init:
            provider = LLMProvider(settings)

        mock_init.assert_called_once_with(
            model="claude-sonnet-4-6",
            model_provider="anthropic",
            temperature=0,
        )
        mock_llm.with_structured_output.assert_called_once_with(TradeSignal)

    def test_openai_provider_constructs(self):
        """LLMProvider constructs with openai settings; calls init_chat_model
        with model='gpt-4o', model_provider='openai', temperature=0."""
        from trading_harness.agents.llm_provider import LLMProvider

        settings = _agent_settings(provider="openai", model="gpt-4o")
        mock_llm = MagicMock()
        mock_llm.with_structured_output.return_value = AsyncMock()

        with patch(
            "trading_harness.agents.llm_provider.init_chat_model",
            return_value=mock_llm,
        ) as mock_init:
            provider = LLMProvider(settings)

        mock_init.assert_called_once_with(
            model="gpt-4o",
            model_provider="openai",
            temperature=0,
        )

    def test_swap_requires_no_code_change(self):
        """Same LLMProvider code path constructs for anthropic AND openai.
        No conditional logic on provider — provider swap is config-only (D-06)."""
        from trading_harness.agents.llm_provider import LLMProvider

        call_args_list = []

        def capturing_init(model, model_provider, temperature):
            call_args_list.append({"model": model, "model_provider": model_provider})
            mock_llm = MagicMock()
            mock_llm.with_structured_output.return_value = AsyncMock()
            return mock_llm

        with patch(
            "trading_harness.agents.llm_provider.init_chat_model",
            side_effect=capturing_init,
        ):
            anthropic_provider = LLMProvider(_agent_settings("anthropic", "claude-sonnet-4-6"))
            openai_provider = LLMProvider(_agent_settings("openai", "gpt-4o"))

        # Both providers constructed via the same code path — no special-casing
        assert len(call_args_list) == 2
        assert call_args_list[0] == {"model": "claude-sonnet-4-6", "model_provider": "anthropic"}
        assert call_args_list[1] == {"model": "gpt-4o", "model_provider": "openai"}


class TestLLMProviderInvoke:
    """Invoke tests — async LLM call and return value handling."""

    @pytest.mark.asyncio
    async def test_invoke_returns_trade_signal(self):
        """invoke(messages) calls structured_llm.ainvoke and returns the TradeSignal."""
        from trading_harness.agents.llm_provider import LLMProvider

        expected_signal = _valid_trade_signal()
        mock_structured_llm = AsyncMock()
        mock_structured_llm.ainvoke.return_value = expected_signal

        mock_llm = MagicMock()
        mock_llm.with_structured_output.return_value = mock_structured_llm

        with patch(
            "trading_harness.agents.llm_provider.init_chat_model",
            return_value=mock_llm,
        ):
            provider = LLMProvider(_agent_settings())

        messages = [
            {"role": "system", "content": "You are a trading agent."},
            {"role": "user", "content": '{"bars": [], "news": []}'},
        ]
        result = await provider.invoke(messages)

        assert result is expected_signal
        assert isinstance(result, TradeSignal)
        mock_structured_llm.ainvoke.assert_awaited_once_with(messages)

    @pytest.mark.asyncio
    async def test_invoke_wraps_validation_error_in_llm_output_error(self):
        """If structured_llm.ainvoke raises ValidationError, invoke raises LLMOutputError."""
        from trading_harness.agents.llm_provider import LLMOutputError, LLMProvider

        # Build a real ValidationError by attempting to construct an invalid TradeSignal
        try:
            TradeSignal(
                symbol="",  # min_length=1 violation
                direction="INVALID",
                size=1.5,  # le=1.0 violation
                rationale="",
                agent_id="",
            )
        except ValidationError as real_error:
            validation_error = real_error

        mock_structured_llm = AsyncMock()
        mock_structured_llm.ainvoke.side_effect = validation_error

        mock_llm = MagicMock()
        mock_llm.with_structured_output.return_value = mock_structured_llm

        with patch(
            "trading_harness.agents.llm_provider.init_chat_model",
            return_value=mock_llm,
        ):
            provider = LLMProvider(_agent_settings())

        with pytest.raises(LLMOutputError, match="Failed to parse TradeSignal"):
            await provider.invoke([{"role": "user", "content": "test"}])

    @pytest.mark.asyncio
    async def test_invoke_raises_llm_output_error_on_wrong_return_type(self):
        """If structured_llm.ainvoke returns a non-TradeSignal, invoke raises LLMOutputError."""
        from trading_harness.agents.llm_provider import LLMOutputError, LLMProvider

        mock_structured_llm = AsyncMock()
        mock_structured_llm.ainvoke.return_value = {"direction": "BUY"}  # dict, not TradeSignal

        mock_llm = MagicMock()
        mock_llm.with_structured_output.return_value = mock_structured_llm

        with patch(
            "trading_harness.agents.llm_provider.init_chat_model",
            return_value=mock_llm,
        ):
            provider = LLMProvider(_agent_settings())

        with pytest.raises(LLMOutputError):
            await provider.invoke([{"role": "user", "content": "test"}])


class TestLLMProviderSecurity:
    """Security checks — API keys must not appear in source or be in settings."""

    def test_no_api_key_fields_in_agent_settings(self):
        """AgentSettings has NO api_key fields (INFRA-04 compliance)."""
        from trading_harness.config.settings import AgentSettings
        settings = AgentSettings()
        assert not hasattr(settings, "anthropic_api_key"), (
            "AgentSettings must not have anthropic_api_key — INFRA-04"
        )
        assert not hasattr(settings, "openai_api_key"), (
            "AgentSettings must not have openai_api_key — INFRA-04"
        )
        assert not hasattr(settings, "api_key"), (
            "AgentSettings must not have api_key — INFRA-04"
        )


class TestLLMProviderExport:
    """Package-level export tests."""

    def test_llm_provider_importable_from_agents_package(self):
        """LLMProvider and LLMOutputError are importable from trading_harness.agents."""
        from trading_harness.agents import LLMOutputError, LLMProvider
        assert LLMProvider is not None
        assert LLMOutputError is not None

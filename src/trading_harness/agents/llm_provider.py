"""LLM provider abstraction (AGENT-01, D-06, D-07, D-08).

Wraps LangChain init_chat_model + with_structured_output(TradeSignal) so that
AGENT__LLM_PROVIDER=anthropic|openai swaps the provider with NO code changes.
"""
from typing import Any

import structlog
from pydantic import ValidationError
from langchain.chat_models import init_chat_model

from trading_harness.config.settings import AgentSettings
from trading_harness.core.events import TradeSignal

logger = structlog.get_logger(__name__)


class LLMOutputError(Exception):
    """Raised when LLM output cannot be parsed into TradeSignal (Pitfall 2)."""


class LLMProvider:
    """Provider-agnostic LLM wrapper (D-06, D-07).

    ANTHROPIC_API_KEY / OPENAI_API_KEY are read from env by the underlying
    langchain-anthropic / langchain-openai packages — NOT from settings (INFRA-04).
    """

    def __init__(self, settings: AgentSettings) -> None:
        self._settings = settings
        llm = init_chat_model(
            model=settings.llm_model,
            model_provider=settings.llm_provider,
            temperature=0,
        )
        self._structured_llm = llm.with_structured_output(TradeSignal)

    async def invoke(self, messages: list[dict[str, str]]) -> TradeSignal:
        """Call the LLM and return a parsed TradeSignal (D-08)."""
        try:
            result = await self._structured_llm.ainvoke(messages)
        except ValidationError as exc:
            logger.warning("structured_output_validation_failed", error=str(exc))
            raise LLMOutputError(f"Failed to parse TradeSignal: {exc}") from exc
        if not isinstance(result, TradeSignal):
            # Defensive: with_structured_output should return TradeSignal instance
            raise LLMOutputError(
                f"LLM returned {type(result).__name__}, expected TradeSignal"
            )
        return result

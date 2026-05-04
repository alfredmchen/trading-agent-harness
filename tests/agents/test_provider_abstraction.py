"""Wave 0 stub for AGENT-01. Failing until plan 03-02 ships."""


def test_llm_provider_constructs():
    from trading_harness.agents.llm_provider import LLMProvider
    assert LLMProvider is not None

"""Wave 0 stub for AGENT-02. Failing until plan 03-03 ships."""


def test_agent_loop_constructs():
    from trading_harness.agents.loop import AgentLoop
    assert AgentLoop is not None

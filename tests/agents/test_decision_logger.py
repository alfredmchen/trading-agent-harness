"""Wave 0 stub for AGENT-04. Failing until plan 03-05 ships."""


def test_decision_logger_constructs():
    from trading_harness.agents.logger import DecisionLogger
    assert DecisionLogger is not None

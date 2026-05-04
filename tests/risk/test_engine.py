"""Wave 0 stub for RISK-01. Failing until plan 03-04 ships."""


def test_risk_engine_constructs():
    from trading_harness.risk.engine import RiskEngine, RiskViolationError
    assert RiskEngine is not None and RiskViolationError is not None

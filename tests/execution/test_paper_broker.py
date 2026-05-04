"""Wave 0 stub for RISK-02. Failing until plan 03-06 ships."""


def test_paper_broker_constructs():
    from trading_harness.execution.paper_broker import PaperBroker
    assert PaperBroker is not None

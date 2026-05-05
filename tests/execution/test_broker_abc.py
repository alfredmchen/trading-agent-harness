"""Wave 0 RED stubs for BrokerABC (Phase 5: RISK-03, D-02)."""
import pytest


def test_broker_abc_is_abstract():
    """Cannot instantiate BrokerABC directly."""
    from trading_harness.execution.broker_abc import BrokerABC
    with pytest.raises(TypeError):
        BrokerABC()  # type: ignore[abstract]


def test_paper_broker_implements_broker_abc(bus, sim_clock):
    """PaperBroker is a concrete BrokerABC subclass and instantiates successfully."""
    from trading_harness.execution.broker_abc import BrokerABC
    from trading_harness.execution.paper_broker import PaperBroker
    broker = PaperBroker(bus=bus, clock=sim_clock)
    assert isinstance(broker, BrokerABC)
    assert broker.get_positions() == {}


def test_subclass_missing_fill_cannot_instantiate():
    """Concrete subclasses must implement fill, get_positions, get_portfolio_state."""
    from trading_harness.execution.broker_abc import BrokerABC

    class Incomplete(BrokerABC):
        pass

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]

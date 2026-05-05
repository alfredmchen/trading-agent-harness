"""Wave 0 RED stubs for KillServer (Phase 5: RISK-03, D-06, D-07, D-08). Wave 1 turns these GREEN."""
import pytest


@pytest.mark.skip(reason="Wave 1: implemented in 05-04")
async def test_kill_with_valid_token_triggers_kill_switch(bus):
    """POST /kill with X-Kill-Token header calls KillSwitch.trigger('remote_http')."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-04")
async def test_kill_wrong_token_returns_401(bus):
    """T-5-02: hmac.compare_digest rejects mismatched tokens with 401, no trigger."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-04")
async def test_status_unauthenticated_returns_alive_and_triggered(bus):
    """GET /status returns {alive: true, kill_switch_triggered: bool} without auth."""


@pytest.mark.skip(reason="Wave 1: implemented in 05-04")
async def test_kill_request_size_capped(bus):
    """RESEARCH Pitfall 7: client_max_size=1024 — large bodies rejected."""

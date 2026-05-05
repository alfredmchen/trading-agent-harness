"""Tests for KillServer (Phase 5: RISK-03, D-06, D-07, D-08, T-5-02, T-5-16)."""
import pytest

pytest.importorskip("aiohttp")


@pytest.fixture
def kill_switch_stub(bus):
    from trading_harness.core.kill_switch import KillSwitch
    return KillSwitch(bus=bus)


@pytest.fixture
async def kill_server(kill_switch_stub):
    from trading_harness.execution.kill_server import KillServer
    server = KillServer(
        kill_switch=kill_switch_stub,
        token="test-token-secret",
        host="127.0.0.1",
        port=0,  # let the OS assign an ephemeral port
    )
    await server.start()
    yield server
    await server.stop()


async def test_kill_with_valid_token(kill_server, kill_switch_stub):
    """POST /kill with correct X-Kill-Token returns 200 and triggers KillSwitch."""
    import aiohttp
    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"http://127.0.0.1:{kill_server.port}/kill",
            headers={"X-Kill-Token": "test-token-secret"},
        ) as resp:
            assert resp.status == 200
            data = await resp.json()
            assert data == {"status": "triggered"}
    assert kill_switch_stub.is_triggered is True


async def test_kill_wrong_token_returns_401(kill_server, kill_switch_stub):
    """T-5-02: hmac.compare_digest rejects mismatched tokens with 401, no trigger."""
    import aiohttp
    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"http://127.0.0.1:{kill_server.port}/kill",
            headers={"X-Kill-Token": "wrong-token"},
        ) as resp:
            assert resp.status == 401
    assert kill_switch_stub.is_triggered is False


async def test_kill_missing_token_returns_401(kill_server, kill_switch_stub):
    """No X-Kill-Token header → 401, no trigger."""
    import aiohttp
    async with aiohttp.ClientSession() as session:
        async with session.post(f"http://127.0.0.1:{kill_server.port}/kill") as resp:
            assert resp.status == 401
    assert kill_switch_stub.is_triggered is False


async def test_status_unauthenticated_returns_alive_and_not_triggered(kill_server, kill_switch_stub):
    """GET /status returns alive + kill_switch_triggered without auth (D-06)."""
    import aiohttp
    async with aiohttp.ClientSession() as session:
        async with session.get(f"http://127.0.0.1:{kill_server.port}/status") as resp:
            assert resp.status == 200
            data = await resp.json()
            assert data == {"alive": True, "kill_switch_triggered": False}


async def test_status_reflects_triggered_state(kill_server, kill_switch_stub):
    """GET /status returns kill_switch_triggered=True after a successful trigger."""
    import aiohttp
    kill_switch_stub.trigger("test")
    async with aiohttp.ClientSession() as session:
        async with session.get(f"http://127.0.0.1:{kill_server.port}/status") as resp:
            data = await resp.json()
            assert data["kill_switch_triggered"] is True


async def test_kill_request_body_size_capped(kill_server):
    """T-5-16 / Pitfall 7: client_max_size=1024 — large bodies rejected before token check."""
    import aiohttp
    big_body = b"x" * 5000  # 5 KB > 1 KB cap
    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"http://127.0.0.1:{kill_server.port}/kill",
            headers={"X-Kill-Token": "test-token-secret"},
            data=big_body,
        ) as resp:
            # aiohttp returns 413 Request Entity Too Large
            assert resp.status == 413

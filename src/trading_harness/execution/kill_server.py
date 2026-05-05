"""KillServer — aiohttp HTTP server for external kill switch triggering (Phase 5: RISK-03, D-06, D-07, D-08).

Two endpoints:
    POST /kill   — requires X-Kill-Token header (constant-time compared via hmac.compare_digest)
    GET  /status — unauthenticated; returns alive + kill_switch_triggered

SC4 (RISK-03): trigger path is synchronous — no queue, no async delay between
the POST and KillSwitch.trigger(). 30-second budget is structurally satisfied.

Threat mitigations:
    - T-5-02: hmac.compare_digest — constant-time, prevents timing attacks (Pitfall 2)
    - T-5-16: client_max_size=1024 — caps body to 1 KB to prevent DoS (Pitfall 7)
    - T-5-17: token never logged
"""
from __future__ import annotations

import hmac
import socket
from typing import Optional

import structlog
from aiohttp import web

from trading_harness.core.kill_switch import KillSwitch

logger = structlog.get_logger(__name__)


class KillServer:
    """HTTP kill switch server (D-06, D-07, D-08).

    Lifecycle:
        server = KillServer(kill_switch=ks, token="secret", host="0.0.0.0", port=8765)
        await server.start()
        # ... runs as background task ...
        await server.stop()
    """

    def __init__(
        self,
        kill_switch: KillSwitch,
        token: str,
        host: str = "0.0.0.0",
        port: int = 8765,
    ) -> None:
        self._kill_switch = kill_switch
        self._token = token
        self._host = host
        self._port = port
        self._runner: Optional[web.AppRunner] = None

    # ------------------------------------------------------------------
    # Routes
    # ------------------------------------------------------------------

    def _build_app(self) -> web.Application:
        # Pitfall 7 / T-5-16: cap body at 1 KB
        app = web.Application(client_max_size=1024)
        app.router.add_post("/kill", self._handle_kill)
        app.router.add_get("/status", self._handle_status)
        return app

    async def _handle_kill(self, request: web.Request) -> web.Response:
        # T-5-16: Reading the body triggers aiohttp's client_max_size enforcement.
        # If body exceeds 1 KB, aiohttp raises HTTPRequestEntityTooLarge (413) here.
        # Body content is intentionally discarded — /kill is a signal endpoint.
        await request.read()
        provided = request.headers.get("X-Kill-Token", "")
        # T-5-02 / D-07: constant-time comparison; never use ==
        if not hmac.compare_digest(provided, self._token):
            # T-5-17: do NOT log the provided token value
            logger.warning("kill_server_unauthorized")
            return web.json_response({"error": "unauthorized"}, status=401)
        self._kill_switch.trigger("remote_http")
        logger.info("kill_server_triggered", source="remote_http")
        return web.json_response({"status": "triggered"}, status=200)

    async def _handle_status(self, request: web.Request) -> web.Response:
        # NOTE: is_triggered is a @property (kill_switch.py line 44) — no parentheses
        return web.json_response({
            "alive": True,
            "kill_switch_triggered": self._kill_switch.is_triggered,
        }, status=200)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the aiohttp server via AppRunner + TCPSite (RESEARCH Pattern 4).

        Do NOT use web.run_app — it creates its own event loop and conflicts with
        our existing asyncio loop.

        WR-06: When port=0 is requested, pre-bind a socket to discover the OS-assigned
        port BEFORE constructing TCPSite, avoiding access to the private aiohttp
        attribute `_server` (no stability guarantee across aiohttp versions).
        """
        # WR-06: resolve OS-assigned port via a temporary pre-bound socket before
        # constructing TCPSite; avoids the private `site._server.sockets` pattern.
        if self._port == 0:
            with socket.socket() as sock:
                sock.bind((self._host, 0))
                self._port = sock.getsockname()[1]

        app = self._build_app()
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self._host, self._port)
        await site.start()
        # T-5-17: never log the token
        logger.info("kill_server_started", host=self._host, port=self._port)

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            logger.info("kill_server_stopped")

    @property
    def port(self) -> int:
        """Expose configured port (used by tests with port=0 to discover the bound port)."""
        return self._port

"""Streamable HTTP app: API-key auth and a per-key rate limit on /mcp, plus an open /health."""

import logging
import math
import time
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

import anyio.to_thread
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from storeops.auth import Principal, parse_bearer, verify_api_key
from storeops.config import Settings
from storeops.db import Engines
from storeops.server import build_server

logger = logging.getLogger("storeops.http")

WINDOW_SECONDS = 60.0
HEALTH_PATH = "/health"

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


class RateLimiter:
    """Fixed 60 s window per key; state is per process, which matches a single replica."""

    def __init__(self, limit_per_minute: int) -> None:
        self._limit = limit_per_minute
        self._windows: dict[str, tuple[float, int]] = {}

    def allow(self, key: str, now: float) -> bool:
        start, count = self._windows.get(key, (now, 0))
        if now - start >= WINDOW_SECONDS:
            start, count = now, 0
        if count >= self._limit:
            self._windows[key] = (start, count)
            return False
        self._windows[key] = (start, count + 1)
        return True

    def retry_after(self, key: str, now: float) -> int:
        """Whole seconds until the key's window ends (at least 1)."""
        start, _ = self._windows.get(key, (now, 0))
        return max(1, math.ceil(start + WINDOW_SECONDS - now))


class ApiKeyMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so streamed MCP responses are not buffered.

    Everything except /health needs a key, so a route added later is protected by default.
    """

    def __init__(self, app: ASGIApp, engines: Engines, limiter: RateLimiter) -> None:
        self.app = app
        self.engines = engines
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == HEALTH_PATH:
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        principal = await self._authenticate(headers.get("authorization"))
        if principal is None:
            response = JSONResponse(
                {"error": "invalid or missing API key"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        now = time.monotonic()
        if not self.limiter.allow(principal.actor, now):
            response = JSONResponse(
                {"error": "rate limit exceeded"},
                status_code=429,
                headers={"Retry-After": str(self.limiter.retry_after(principal.actor, now))},
            )
            await response(scope, receive, send)
            return
        scope.setdefault("state", {})["principal"] = principal
        await self.app(scope, receive, send)

    async def _authenticate(self, header: str | None) -> Principal | None:
        presented = parse_bearer(header)
        if presented is None:
            return None

        def verify() -> Principal | None:
            with Session(self.engines.read) as session:
                return verify_api_key(session, presented)

        return await anyio.to_thread.run_sync(verify)


def _health(settings: Settings, engines: Engines) -> Callable[[Request], Awaitable[Response]]:
    def ping() -> None:
        with engines.read.connect() as conn:
            conn.execute(text("SELECT 1"))

    async def health(_: Request) -> Response:
        try:
            await anyio.to_thread.run_sync(ping)
        except (
            Exception
        ) as exc:  # any failure means "not ready"; log the class only, the URL is secret
            logger.warning("health check failed", extra={"fields": {"error": type(exc).__name__}})
            return JSONResponse({"status": "unavailable"}, status_code=503)
        automation = "paused" if settings.automation_paused else "on"
        return JSONResponse({"status": "ok", "automation": automation})

    return health


def build_app(settings: Settings, engines: Engines) -> Starlette:
    """The MCP endpoint at /mcp behind API-key auth, and GET /health without auth."""
    app = build_server(settings, engines).streamable_http_app(host=settings.host)
    app.add_route(HEALTH_PATH, _health(settings, engines), methods=["GET"])
    app.add_middleware(
        ApiKeyMiddleware, engines=engines, limiter=RateLimiter(settings.rate_limit_per_minute)
    )
    return app

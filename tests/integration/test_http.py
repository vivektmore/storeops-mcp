import asyncio
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from storeops.auth import create_api_key
from storeops.config import Settings
from storeops.db import ApiKey, AuditLog, Engines, make_engines
from storeops.http import build_app
from storeops.models import Scope
from storeops.seed import seed


class LiveServer:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    @property
    def mcp_url(self) -> str:
        return f"{self.base_url}/mcp"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def _serve(app: object) -> Iterator[LiveServer]:
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None)  # type: ignore[arg-type]
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.05)
    try:
        yield LiveServer(f"http://127.0.0.1:{port}")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        assert not thread.is_alive()


@pytest.fixture(scope="module")
def live(settings: Settings, engines: Engines) -> Iterator[LiveServer]:
    with _serve(build_app(settings, engines)) as server:
        yield server


@pytest.fixture
def keys(clean_db: None, admin_engine: Engine) -> dict[str, str]:
    now = datetime.now(UTC)
    with Session(admin_engine) as session, session.begin():
        seed(session, now)
        made = {
            "reader": create_api_key(session, "http-reader", frozenset({Scope.READ}), now),
            "writer": create_api_key(
                session, "http-writer", frozenset({Scope.READ, Scope.WRITE}), now
            ),
            "revoked": create_api_key(session, "http-revoked", frozenset({Scope.READ}), now),
        }
        revoked = session.scalars(select(ApiKey).where(ApiKey.name == "http-revoked")).one()
        revoked.revoked_at = now
    return made


def test_health_ok_without_auth(live: LiveServer) -> None:
    response = httpx2.get(f"{live.base_url}/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "automation": "on"}


def test_health_503_when_db_down(settings: Settings) -> None:
    # A non-routable address makes connecting hang, so this proves the configured timeout works.
    dead = SecretStr("postgresql+psycopg://u:p@10.255.255.1:5432/x")
    broken = settings.model_copy(
        update={
            "database_url_read": dead,
            "database_url_write": dead,
            "db_connect_timeout_seconds": 1,
        }
    )
    broken_engines = make_engines(broken)
    try:
        with _serve(build_app(broken, broken_engines)) as server:
            started = time.monotonic()
            response = httpx2.get(f"{server.base_url}/health", timeout=10)
            assert time.monotonic() - started < 5
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}
        assert "10.255.255.1" not in response.text
    finally:
        broken_engines.read.dispose()
        broken_engines.write.dispose()


def test_unknown_path_without_key_returns_401(live: LiveServer) -> None:
    assert httpx2.get(f"{live.base_url}/not-a-route").status_code == 401


@pytest.mark.parametrize(
    "header",
    [None, "Bearer", "Basic x", "Token abc", "Bearer a b", "Bearer sok_unknown", "REVOKED"],
)
def test_malformed_auth_headers_return_401(
    live: LiveServer, keys: dict[str, str], header: str | None
) -> None:
    if header == "REVOKED":
        header = f"Bearer {keys['revoked']}"
    headers = {"Authorization": header} if header is not None else {}
    response = httpx2.post(live.mcp_url, headers=headers, json={})
    assert response.status_code == 401
    assert response.json() == {"error": "invalid or missing API key"}
    assert response.headers["www-authenticate"] == "Bearer"


def test_rate_limit_returns_429(settings: Settings, engines: Engines, keys: dict[str, str]) -> None:
    limited = settings.model_copy(update={"rate_limit_per_minute": 2})
    with _serve(build_app(limited, engines)) as server:
        headers = {"Authorization": f"Bearer {keys['reader']}"}
        statuses = [
            httpx2.post(server.mcp_url, headers=headers, json={}).status_code for _ in range(3)
        ]
        assert statuses[2] == 429
        assert 429 not in statuses[:2]
        last = httpx2.post(server.mcp_url, headers=headers, json={})
        assert last.json() == {"error": "rate limit exceeded"}
        assert 1 <= int(last.headers["retry-after"]) <= 60
        # Another actor is unaffected.
        other = {"Authorization": f"Bearer {keys['writer']}"}
        assert httpx2.post(server.mcp_url, headers=other, json={}).status_code != 429


def _client(live: LiveServer, key: str) -> Client:
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"})
    return Client(streamable_http_client(live.mcp_url, http_client=http))


def test_http_ticket_flow_with_valid_key(live: LiveServer, keys: dict[str, str]) -> None:
    async def main() -> tuple[int, bool, object]:
        async with _client(live, keys["reader"]) as client:
            tools = await client.list_tools()
            order = await client.call_tool("get_order", {"order_number": "SHK-1042"})
            return len(tools.tools), order.is_error, order.structured_content

    count, is_error, content = asyncio.run(main())
    assert count == 8
    assert not is_error
    assert content is not None
    assert "SHK-1042" in str(content)


def test_read_only_key_cannot_call_write_tool_over_http(
    live: LiveServer, keys: dict[str, str], admin_engine: Engine
) -> None:
    async def main() -> bool:
        async with _client(live, keys["reader"]) as client:
            result = await client.call_tool(
                "add_order_note",
                {"order_number": "SHK-1042", "body": "hello", "idempotency_key": "k-http-0001"},
            )
            return result.is_error

    assert asyncio.run(main())
    with Session(admin_engine) as session:
        rows = list(session.scalars(select(AuditLog).where(AuditLog.tool == "add_order_note")))
    assert len(rows) == 1
    assert rows[0].actor == "http-reader"
    assert rows[0].transport == "http"
    assert rows[0].outcome == "denied"

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from mcp import Client
from mcp_types import CallToolResult
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from storeops import customers, server
from storeops.config import Settings
from storeops.db import AuditLog, Engines
from storeops.models import AuditOutcome, Scope
from storeops.seed import seed
from storeops.server import build_server

EXPECTED_TOOLS = {
    "find_customer",
    "get_customer",
    "get_order",
    "check_stock",
    "add_order_note",
    "create_return",
    "cancel_order",
    "confirm_action",
}


@pytest.fixture
def seeded(clean_db: None, admin_engine: Engine) -> None:
    with Session(admin_engine) as session, session.begin():
        seed(session, datetime.now(UTC))


def run_session[T](
    settings: Settings, engines: Engines, body: Callable[[Client], Awaitable[T]]
) -> T:
    async def main() -> T:
        async with Client(build_server(settings, engines)) as client:
            return await body(client)

    return asyncio.run(main())


def audit_rows(admin_engine: Engine) -> list[AuditLog]:
    with Session(admin_engine) as session:
        return list(session.scalars(select(AuditLog).order_by(AuditLog.id)))


def error_text(result: CallToolResult) -> str:
    return " ".join(getattr(block, "text", "") for block in result.content)


@pytest.mark.usefixtures("seeded")
def test_lists_exactly_eight_tools(settings: Settings, engines: Engines) -> None:
    async def body(client: Client) -> set[str]:
        return {tool.name for tool in (await client.list_tools()).tools}

    assert run_session(settings, engines, body) == EXPECTED_TOOLS


@pytest.mark.usefixtures("seeded")
def test_every_tool_declares_all_four_hints(settings: Settings, engines: Engines) -> None:
    async def body(client: Client) -> dict[str, dict[str, bool | None]]:
        hints = {}
        for tool in (await client.list_tools()).tools:
            a = tool.annotations
            assert a is not None, tool.name
            hints[tool.name] = {
                "read_only": a.read_only_hint,
                "destructive": a.destructive_hint,
                "idempotent": a.idempotent_hint,
                "open_world": a.open_world_hint,
            }
        return hints

    hints = run_session(settings, engines, body)
    assert all(isinstance(v, bool) for h in hints.values() for v in h.values())
    read_only = {name for name, h in hints.items() if h["read_only"]}
    assert read_only == {"find_customer", "get_customer", "get_order", "check_stock"}
    assert {name for name, h in hints.items() if h["destructive"]} == {"confirm_action"}


@pytest.mark.usefixtures("seeded")
def test_find_customer_happy_path(settings: Settings, engines: Engines) -> None:
    async def body(client: Client) -> CallToolResult:
        return await client.call_tool("find_customer", {"query": "SHK-1042"})

    result = run_session(settings, engines, body)
    assert not result.is_error
    assert result.structured_content is not None
    assert len(result.structured_content["items"]) == 1


@pytest.mark.usefixtures("seeded")
def test_get_order_not_found_is_tool_error(settings: Settings, engines: Engines) -> None:
    async def body(client: Client) -> CallToolResult:
        return await client.call_tool("get_order", {"order_number": "SHK-9999"})

    result = run_session(settings, engines, body)
    assert result.is_error
    assert "SHK-9999" in error_text(result)


@pytest.mark.usefixtures("seeded")
def test_invalid_input_is_tool_error(settings: Settings, engines: Engines) -> None:
    async def body(client: Client) -> CallToolResult:
        return await client.call_tool(
            "create_return",
            {
                "order_number": "SHK-1042",
                "items": [{"sku": "AP-001", "quantity": 0}],
                "reason": "damaged",
            },
        )

    assert run_session(settings, engines, body).is_error


@pytest.mark.usefixtures("seeded")
def test_malformed_order_number_is_rejected(settings: Settings, engines: Engines) -> None:
    async def body(client: Client) -> CallToolResult:
        return await client.call_tool("get_order", {"order_number": "1042; DROP TABLE orders"})

    assert run_session(settings, engines, body).is_error


@pytest.mark.usefixtures("seeded")
def test_write_tool_denied_with_read_only_scope(
    settings: Settings, engines: Engines, admin_engine: Engine
) -> None:
    read_only = settings.model_copy(update={"stdio_scopes": frozenset({Scope.READ})})

    async def body(client: Client) -> CallToolResult:
        return await client.call_tool(
            "add_order_note",
            {"order_number": "SHK-1042", "body": "hello", "idempotency_key": "key-12345678"},
        )

    result = run_session(read_only, engines, body)
    assert result.is_error
    assert "write" in error_text(result)
    assert [r.outcome for r in audit_rows(admin_engine)] == [AuditOutcome.DENIED]


@pytest.mark.usefixtures("seeded")
def test_kill_switch_refuses_writes_but_keeps_reads(
    settings: Settings, engines: Engines, admin_engine: Engine
) -> None:
    paused = settings.model_copy(update={"automation_paused": True})

    async def body(client: Client) -> tuple[CallToolResult, CallToolResult]:
        read = await client.call_tool("get_order", {"order_number": "SHK-1042"})
        write = await client.call_tool(
            "add_order_note",
            {"order_number": "SHK-1042", "body": "hello", "idempotency_key": "key-12345678"},
        )
        return read, write

    read, write = run_session(paused, engines, body)
    assert not read.is_error
    assert write.is_error
    assert "paused" in error_text(write)
    assert [r.outcome for r in audit_rows(admin_engine)] == [
        AuditOutcome.OK,
        AuditOutcome.DENIED,
    ]


@pytest.mark.usefixtures("seeded")
def test_full_ticket_flow(settings: Settings, engines: Engines, admin_engine: Engine) -> None:
    async def body(client: Client) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        found = await client.call_tool("find_customer", {"query": "SHK-1042"})
        assert found.structured_content is not None
        order = await client.call_tool("get_order", {"order_number": "SHK-1042"})
        assert order.structured_content is not None
        sku = order.structured_content["lines"][0]["sku"]
        preview = await client.call_tool(
            "create_return",
            {
                "order_number": "SHK-1042",
                "items": [{"sku": sku, "quantity": 1}],
                "reason": "damaged",
            },
        )
        assert preview.structured_content is not None
        token = preview.structured_content["confirmation_token"]
        confirmed = await client.call_tool("confirm_action", {"confirmation_token": token})
        assert confirmed.structured_content is not None
        after = await client.call_tool("get_order", {"order_number": "SHK-1042"})
        assert after.structured_content is not None
        return preview.structured_content, confirmed.structured_content, after.structured_content

    preview, confirmed, after = run_session(settings, engines, body)
    assert preview["action"] == "return"
    assert confirmed["record_id"] == after["returns"][0]["id"]
    outcomes = [(r.tool, r.outcome) for r in audit_rows(admin_engine)]
    assert outcomes == [
        ("find_customer", AuditOutcome.OK),
        ("get_order", AuditOutcome.OK),
        ("create_return", AuditOutcome.PREVIEW),
        ("confirm_action", AuditOutcome.OK),
        ("get_order", AuditOutcome.OK),
    ]


@pytest.mark.usefixtures("seeded")
def test_internal_error_hides_details(
    settings: Settings,
    engines: Engines,
    admin_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(customers, "find_customers", boom)

    async def body(client: Client) -> CallToolResult:
        return await client.call_tool("find_customer", {"query": "SHK-1042"})

    result = run_session(settings, engines, body)
    assert result.is_error
    assert "internal error" in error_text(result)
    assert "boom" not in error_text(result)
    row = audit_rows(admin_engine)[-1]
    assert row.outcome is AuditOutcome.ERROR
    assert row.detail == "internal error"


@pytest.mark.usefixtures("seeded")
def test_overlong_sku_in_return_is_rejected(settings: Settings, engines: Engines) -> None:
    async def body(client: Client) -> CallToolResult:
        return await client.call_tool(
            "create_return",
            {
                "order_number": "SHK-1042",
                "items": [{"sku": "A" * 33, "quantity": 1}],
                "reason": "damaged",
            },
        )

    assert run_session(settings, engines, body).is_error


@pytest.mark.usefixtures("seeded")
def test_domain_error_still_reaches_client_when_audit_write_fails(
    settings: Settings, engines: Engines, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_audit(*args: object, **kwargs: object) -> None:
        raise RuntimeError("audit down")

    monkeypatch.setattr(server, "_audit_failure", broken_audit)

    async def body(client: Client) -> CallToolResult:
        return await client.call_tool("get_order", {"order_number": "SHK-9999"})

    result = run_session(settings, engines, body)
    assert result.is_error
    assert "audit down" not in error_text(result)

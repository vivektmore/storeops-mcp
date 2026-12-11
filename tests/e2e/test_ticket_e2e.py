"""A support ticket end to end against a running stack (docker compose up)."""

import asyncio
import os
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

URL = os.environ.get("STOREOPS_URL")
KEY = os.environ.get("STOREOPS_API_KEY")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not (URL and KEY), reason="set STOREOPS_URL and STOREOPS_API_KEY to run against a stack"
    ),
]


def _run(scenario: Callable[[Client], Awaitable[Any]]) -> Any:
    async def main() -> Any:
        http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {KEY}"})
        async with Client(streamable_http_client(f"{URL}/mcp", http_client=http)) as client:
            return await scenario(client)

    return asyncio.run(main())


def test_happy_ticket() -> None:
    async def scenario(client: Client) -> tuple[Any, ...] | None:
        found = await client.call_tool("find_customer", {"query": "SHK-1042"})
        order = await client.call_tool("get_order", {"order_number": "SHK-1042"})
        line = order.structured_content["lines"][0]
        if line["returnable_qty"] < 1:
            return None
        sku = line["sku"]
        preview = await client.call_tool(
            "create_return",
            {
                "order_number": "SHK-1042",
                "items": [{"sku": sku, "quantity": 1}],
                "reason": "damaged",
            },
        )
        token = preview.structured_content["confirmation_token"]
        done = await client.call_tool("confirm_action", {"confirmation_token": token})
        return found, order, preview, done

    outcome = _run(scenario)
    if outcome is None:
        pytest.skip("reference order already returned; run docker compose down -v")
    found, order, preview, done = outcome
    assert not found.is_error
    assert found.structured_content["items"]
    assert not order.is_error
    assert not preview.is_error
    assert preview.structured_content["refund_cents"] > 0
    assert not done.is_error
    assert done.structured_content["order_number"] == "SHK-1042"
    assert done.structured_content["action"] == "return"


def test_return_outside_window_rejected() -> None:
    async def scenario(client: Client) -> Any:
        order = await client.call_tool("get_order", {"order_number": "SHK-1043"})
        sku = order.structured_content["lines"][0]["sku"]
        return await client.call_tool(
            "create_return",
            {
                "order_number": "SHK-1043",
                "items": [{"sku": sku, "quantity": 1}],
                "reason": "damaged",
            },
        )

    result = _run(scenario)
    assert result.is_error
    text = " ".join(block.text for block in result.content if hasattr(block, "text"))
    assert "30 days" in text

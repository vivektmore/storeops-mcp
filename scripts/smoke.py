"""Post-deploy check: /health answers, then the MCP endpoint lists tools and reads an order.

Usage: uv run python scripts/smoke.py --url URL --key KEY [--timeout 120]
Exits 0 on success, 1 with a one-line reason otherwise. The key is never printed.
"""

import argparse
import asyncio
import sys
import time

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

EXPECTED_TOOLS = 8


def wait_for_health(url: str, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            if httpx2.get(f"{url}/health", timeout=5).status_code == 200:
                return
        except httpx2.HTTPError:
            pass
        if time.monotonic() >= deadline:
            raise RuntimeError(f"/health did not return 200 within {timeout_s:.0f} s")
        time.sleep(2)


async def check_mcp(url: str, key: str) -> None:
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"})
    async with Client(streamable_http_client(f"{url}/mcp", http_client=http)) as client:
        tools = await client.list_tools()
        if len(tools.tools) != EXPECTED_TOOLS:
            raise RuntimeError(f"expected {EXPECTED_TOOLS} tools, got {len(tools.tools)}")
        order = await client.call_tool("get_order", {"order_number": "SHK-1042"})
        if order.is_error:
            raise RuntimeError("get_order SHK-1042 returned an error")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    url = args.url.rstrip("/")
    try:
        wait_for_health(url, args.timeout)
        asyncio.run(check_mcp(url, args.key))
    except Exception as exc:  # any failure becomes a one-line reason; the key is never in it
        print(f"smoke failed: {type(exc).__name__}: {exc}")
        return 1
    print(f"smoke ok: /health 200, {EXPECTED_TOOLS} tools, get_order SHK-1042 succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())

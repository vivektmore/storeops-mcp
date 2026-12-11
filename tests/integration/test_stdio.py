import asyncio
import sys

from mcp import StdioServerParameters
from mcp.client.client import Client

from storeops.config import Settings


def test_stdio_server_lists_tools(settings: Settings) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "storeops.cli", "serve", "--transport", "stdio"],
        env={
            "DATABASE_URL_READ": settings.database_url_read.get_secret_value(),
            "DATABASE_URL_WRITE": settings.database_url_write.get_secret_value(),
        },
    )

    async def main() -> int:
        async with Client(params) as client:
            return len((await client.list_tools()).tools)

    assert asyncio.run(main()) == 8

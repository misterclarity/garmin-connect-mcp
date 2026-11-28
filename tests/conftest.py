"""Shared fixtures: a fake Garmin API at the HTTP boundary and an MCP client for the server."""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastmcp import Client, FastMCP

from garmin_connect_mcp.api import PersonalApiClient
from garmin_connect_mcp.server import create_server
from tests.fake_garmin import VALID_KEY, FakeGarmin


@pytest.fixture
def garmin() -> FakeGarmin:
    return FakeGarmin()


@pytest.fixture
async def api(garmin: FakeGarmin) -> AsyncIterator[PersonalApiClient]:
    client = PersonalApiClient(VALID_KEY, transport=garmin.transport())
    yield client
    await client.aclose()


@pytest.fixture
def server(api: PersonalApiClient) -> FastMCP:
    return create_server(api, timezone="Europe/Berlin")


class ToolCaller:
    def __init__(self, server: FastMCP) -> None:
        self.server = server

    async def __call__(self, name: str, **arguments: Any) -> dict[str, Any]:
        """Call a tool through a real MCP client and return its decoded JSON result."""
        async with Client(self.server) as client:
            result = await client.call_tool(name, arguments)
        return json.loads(result.content[0].text)  # type: ignore[union-attr]

    async def error(self, name: str, **arguments: Any) -> str:
        """Call a tool that is expected to fail and return the error text."""
        async with Client(self.server) as client:
            result = await client.call_tool(name, arguments, raise_on_error=False)
        assert result.is_error, "expected the tool call to fail"
        return result.content[0].text  # type: ignore[union-attr]


@pytest.fixture
def call_tool(server: FastMCP) -> ToolCaller:
    return ToolCaller(server)

"""In-memory MCP client tests: a real MCP client talks to the server object, the API answers from fixtures."""

import asyncio
import json
import os
import sys

import pytest

pytest.importorskip("mcp", reason="needs Python 3.11+ and: pip install 'asense[mcp]'")

from mcp import Client  # noqa: E402

from asense import Client as AsenseClient  # noqa: E402
from asense.mcp_core import Tools  # noqa: E402
from asense.mcp_server import build_server  # noqa: E402

from conftest import FAKE_KEY, add_fixture, load  # noqa: E402

T0 = 1761822000000
NOW = T0 + 3 * 3600000 + 60000
DEV = "ASENSE00000005"
TOOLS = {"list_devices", "query_table", "latest_summary", "describe_table"}


def server_for(client, devices=(), **kw):
    return build_server(client, devices, tools=Tools(client, devices, now=lambda: NOW, **kw))


def run(server, fn):
    async def go():
        async with Client(server) as c:
            return await fn(c)

    return asyncio.run(go())


def call(server, name, args=None):
    return run(server, lambda c: c.call_tool(name, args or {}))


def payload(result):
    assert not result.is_error, result.content
    return result.structured_content


def error_text(result):
    assert result.is_error
    return result.content[0].text


def test_lists_the_four_read_only_tools(client):
    result = run(server_for(client), lambda c: c.list_tools())
    assert {t.name for t in result.tools} == TOOLS
    for tool in result.tools:
        a = tool.annotations
        assert (a.read_only_hint, a.idempotent_hint, a.open_world_hint) == (True, True, True), tool.name
        assert tool.description


def test_server_instructions(client):
    async def go(c):
        return c.instructions

    text = run(server_for(client), go)
    assert "list_devices" in text and "latest_summary" in text and "describe_table" in text and "UTC" in text


def test_list_devices_configured(client):
    out = payload(call(server_for(client, [DEV]), "list_devices"))
    assert out["source"] == "configuration" and out["devices"][0]["id"] == DEV


def test_list_devices_v2_without_config_is_a_tool_error(client):
    assert "--device" in error_text(call(server_for(client), "list_devices"))


def test_query_table_data(client, rsps):
    add_fixture(rsps, "data")
    out = payload(call(server_for(client, [DEV]), "query_table",
                       {"table": "data", "device_id": DEV, "start": str(T0), "end": str(T0 + 4 * 3600000)}))
    assert out["rows_fetched"] == 3 and out["complete"] is True
    assert out["summary"]["tamb"]["max"] == 21 and out["units"]["tamb"] == "°C"
    assert out["constant"]["id"] == DEV


def test_query_table_guard_is_a_tool_error_and_sends_nothing(client, rsps):
    msg = error_text(call(server_for(client, [DEV]), "query_table",
                          {"table": "data", "device_id": "ASENSE00000099", "start": "-1d", "end": "now"}))
    assert "not enabled" in msg and DEV in msg
    assert len(rsps.calls) == 0


def test_query_table_bad_time_is_a_tool_error(client):
    msg = error_text(call(server_for(client), "query_table",
                          {"table": "data", "device_id": DEV, "start": "tomorrow-ish", "end": "now"}))
    assert "not a time" in msg


def test_query_table_api_error_hides_the_key(client, rsps):
    import responses
    from asense.client import DEFAULT_BASE_URL

    rsps.add(responses.GET, DEFAULT_BASE_URL, status=403, json={"error": f"no access ({FAKE_KEY})"})
    msg = error_text(call(server_for(client), "query_table",
                          {"table": "env", "device_id": DEV, "start": "-1d", "end": "now"}))
    assert "403" in msg and FAKE_KEY not in msg


def test_latest_summary(client, rsps):
    add_fixture(rsps, "data_latest")
    out = payload(call(server_for(client), "latest_summary", {"device_id": DEV}))
    assert out["table"] == "data" and out["age_seconds"] == 3660.0
    assert out["record"]["time"] == "2025-10-30T13:00:00.000Z"


def test_latest_summary_not_found_is_not_an_error(client, rsps):
    add_fixture(rsps, "data_latest_empty")
    out = payload(call(server_for(client), "latest_summary", {"device_id": DEV, "table": "data"}))
    assert out["record"] is None and "message" in out


def test_describe_table(client):
    out = payload(call(server_for(client), "describe_table", {"table": "env"}))
    assert out["table"] == "env" and any(f["name"] == "is_ob_ov" for f in out["fields"])
    assert "unknown table" in error_text(call(server_for(client), "describe_table", {"table": "health"}))


def test_schema_rejects_missing_arguments(client):
    result = call(server_for(client), "query_table", {"table": "data"})
    assert result.is_error


def test_stdio_subprocess_speaks_only_protocol_on_stdout(tmp_path):
    """Start the real command and talk to it over stdio. No network is needed for these calls."""
    from mcp import StdioServerParameters

    env = dict(os.environ, ASENSE_API_KEY=FAKE_KEY, ASENSE_DEVICES=f"{DEV}")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", "import sys; from asense.cli import main; sys.exit(main(['mcp']))"],
        env=env,
    )

    async def go():
        async with Client(params) as c:
            tools = await c.list_tools()
            devices = await c.call_tool("list_devices", {})
            described = await c.call_tool("describe_table", {"table": "data"})
            return tools, devices, described

    tools, devices, described = asyncio.run(go())
    assert {t.name for t in tools.tools} == TOOLS
    assert devices.structured_content["devices"][0]["id"] == DEV
    assert described.structured_content["table"] == "data"

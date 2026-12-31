"""MCP server for Asense data (``asense mcp``). Stdio only; needs Python 3.11+ and ``pip install 'asense[mcp]'``.

stdout carries the protocol. Anything else must go to stderr.
"""

from typing import Any, Dict, Optional, Sequence

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import __version__
from .client import Client
from .mcp_core import (
    DEFAULT_MAX_PAGES,
    DEFAULT_MAX_ROWS,
    TOOL_DEFAULT_ROWS,
    ToolInputError,
    Tools,
)

INSTRUCTIONS = """\
Asense sensors measure structures (tilt, vibration) and the environment (dust, noise, power). \
Call list_devices first to see which devices you may query. \
Use latest_summary for "now" and "latest" questions. \
Use query_table for a time window; keep raw windows (acc, gyr, ain) short, minutes not days, and prefer \
data (hourly) or env (10-minute) for long periods. \
Use describe_table for what a field means and its unit. \
All times are UTC. A field a device does not measure is 0, not missing."""

_ANNOTATIONS = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=True)


def build_server(client: Client, devices: Sequence[str] = (), *, max_rows: int = DEFAULT_MAX_ROWS,
                 max_pages: int = DEFAULT_MAX_PAGES, tools: Optional[Tools] = None) -> MCPServer:
    """Build the MCP server. ``tools`` lets tests inject a fixed clock."""
    impl = tools or Tools(client, devices, max_rows=max_rows, max_pages=max_pages)
    server = MCPServer("asense", instructions=INSTRUCTIONS, version=__version__)

    def guarded(fn, *args, **kwargs) -> Dict[str, Any]:
        try:
            return fn(*args, **kwargs)
        except ToolInputError as exc:
            raise ToolError(str(exc)) from None

    @server.tool(annotations=_ANNOTATIONS)
    def list_devices() -> Dict[str, Any]:
        """List the Asense devices this server may answer for (configured ids, or the v3 device list)."""
        return guarded(impl.list_devices)

    @server.tool(annotations=_ANNOTATIONS)
    def query_table(table: str, device_id: str, start: str, end: str,
                    newest_first: bool = False, max_rows: int = TOOL_DEFAULT_ROWS) -> Dict[str, Any]:
        """Read records of one table (acc, ain, gyr, fft, data, connected, env) for one device and time window.

        start and end: ISO 8601 (UTC if no zone), epoch milliseconds, 'now', or relative like -30m, -24h, -7d, -2w.
        newest_first works for data, env and connected only. Returns a per-column summary over all fetched rows
        and the first max_rows rows in columnar form. If complete is false, continue from resume_from.
        """
        return guarded(impl.query_table, table, device_id, start, end, newest_first, max_rows)

    @server.tool(annotations=_ANNOTATIONS)
    def latest_summary(device_id: str, table: str = "auto", within_days: int = 30) -> Dict[str, Any]:
        """Newest summary record of a device: 'data' (structural devices) or 'env' (environmental devices).

        table 'auto' tries data, then env. Looks back within_days days (1 to 365).
        """
        return guarded(impl.latest_summary, device_id, table, within_days)

    @server.tool(annotations=_ANNOTATIONS)
    def describe_table(table: str) -> Dict[str, Any]:
        """Describe a table: what it holds and each field's type, unit and meaning (from the Asense data-model docs)."""
        return guarded(impl.describe_table, table)

    return server


def run(client: Client, devices: Sequence[str] = (), *, max_rows: int = DEFAULT_MAX_ROWS,
        max_pages: int = DEFAULT_MAX_PAGES) -> None:
    """Serve MCP over stdio until the client disconnects."""
    build_server(client, devices, max_rows=max_rows, max_pages=max_pages).run("stdio")

"""Real stdio smoke test of ``asense mcp`` (needs Python 3.11+ and ``asense[mcp]`` installed).

Starts a throwaway local HTTP server that answers like the v2 API (with the body of
tests/fixtures/data.json), runs the installed ``asense mcp`` command, and talks JSON-RPC
to it over stdin/stdout. No network, no real key.

Usage::

    python scripts/smoke_mcp.py
"""

from __future__ import annotations

import http.server
import json
import shutil
import subprocess
import threading
from pathlib import Path

KEY = "smoke-key"
DEVICE = "ASENSE00000005"
FIXTURE = json.loads((Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "data.json").read_text())


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        ok = self.headers.get("x-api-key") == KEY
        body = json.dumps(FIXTURE["body"] if ok else {"error": "forbidden"}).encode()
        self.send_response(200 if ok else 403)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main() -> None:
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cmd = [shutil.which("asense") or "asense", "--api-key", KEY, "--base-url",
           f"http://127.0.0.1:{server.server_port}/", "mcp", "--device", DEVICE]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def send(msg):
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    def recv():
        # Every line on stdout must be a JSON-RPC message; json.loads fails on anything else.
        return json.loads(proc.stdout.readline())

    def call(id_, name, arguments):
        send({"jsonrpc": "2.0", "id": id_, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        return recv()["result"]

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "0"}}})
    info = recv()["result"]["serverInfo"]
    assert info["name"] == "asense", info
    print("initialize ok:", info)
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in recv()["result"]["tools"]]
    assert names == ["list_devices", "query_table", "latest_summary", "describe_table"], names
    print("tools ok:", names)

    res = call(3, "list_devices", {})
    assert res["structuredContent"]["devices"][0]["id"] == DEVICE, res
    res = call(4, "query_table", {"table": "data", "device_id": DEVICE,
                                  "start": "2025-10-30T11:00:00Z", "end": "2025-10-30T15:00:00Z"})
    assert not res.get("isError") and res["structuredContent"]["rows_fetched"] == 3, res
    print("query_table ok:", res["structuredContent"]["summary"]["tamb"])
    res = call(5, "query_table", {"table": "data", "device_id": "OTHER", "start": "-1d", "end": "now"})
    assert res.get("isError") and "not enabled" in res["content"][0]["text"], res
    print("device guard ok")

    proc.stdin.close()
    proc.wait(timeout=10)
    err = proc.stderr.read()
    assert proc.returncode == 0 and KEY not in err, (proc.returncode, err)
    print("clean exit; key not in stderr")


if __name__ == "__main__":
    main()

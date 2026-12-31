"""``asense`` command-line tool.

Examples::

    export ASENSE_API_KEY=...
    asense get data ASENSE00000005 --start 2025-10-01 --end 2025-10-02
    asense get acc ASENSE00000005 --start 2025-10-01T10:00Z --end 2025-10-01T10:05Z -o acc.csv
    asense get env ASENSE00000005 --start 2025-10-01 --end 2025-10-02 --raw
    asense timestamps data ASENSE00000005 --start 2025-10-01 --end 2025-11-01
    asense tables
    asense --api-key ... mcp --device ASENSE00000005      # MCP server on stdio
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

from . import __version__
from .client import API_KEY_ENV, OUTPUT_FORMATS, TABLES, Client
from .errors import AsenseError
from .mcp_core import DEFAULT_MAX_PAGES, DEFAULT_MAX_ROWS, MAX_ROWS_LIMIT, parse_devices

DEVICES_ENV = "ASENSE_DEVICES"


def _bool(text: str) -> bool:
    value = text.strip().lower()
    if value in ("true", "1", "yes"):
        return True
    if value in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError(f"expected true or false, got {text!r}")


def _add_common(p: argparse.ArgumentParser, tables) -> None:
    p.add_argument("table", choices=tables, help="table name")
    p.add_argument("device_id", help="device id, e.g. ASENSE00000005")
    p.add_argument("--start", required=True, help="start time: epoch ms or ISO 8601 (UTC if no zone)")
    p.add_argument("--end", required=True, help="end time: epoch ms or ISO 8601 (UTC if no zone)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asense", description="Query the Asense v2 data API.")
    parser.add_argument("--version", action="version", version=f"asense {__version__}")
    parser.add_argument("--api-key", help=f"API key (default: ${API_KEY_ENV})")
    parser.add_argument("--base-url", help="API base URL (default: production v2)")
    parser.add_argument("--timeout", type=float, default=30.0, help="seconds per request")
    sub = parser.add_subparsers(dest="command", required=True)

    g = sub.add_parser("get", help="fetch a table, following pagination")
    _add_common(g, TABLES)
    g.add_argument("--limit", type=int, help="stored records per page (API default 256)")
    g.add_argument("--max-pages", type=int, help="stop after this many pages")
    g.add_argument("--descending", action="store_true", help="newest first (data, env, connected)")
    g.add_argument("--merge", type=_bool, metavar="BOOL", help="merge packets (API default true)")
    g.add_argument("--enable-correction", type=_bool, metavar="BOOL")
    g.add_argument("--sync-acc-gyr", type=_bool, metavar="BOOL")
    g.add_argument("--auto-odr", type=_bool, metavar="BOOL")
    g.add_argument("--load-prior-elements", type=_bool, metavar="BOOL")
    g.add_argument("--raw", action="store_true", help="print the raw JSON pages instead of a table")
    g.add_argument("--output-format", choices=OUTPUT_FORMATS, help="with --raw: API output_format")
    g.add_argument("-o", "--output", help="write to a file: .csv, .json or .parquet (needs pyarrow)")
    g.add_argument("--format", choices=("csv", "json"), default="csv", help="stdout format")

    t = sub.add_parser("timestamps", help="list record timestamps (data, env)")
    _add_common(t, ("data", "env"))
    t.add_argument("--descending", action="store_true")

    h = sub.add_parser("health", help="list connection timestamps")
    h.add_argument("device_id")
    h.add_argument("--start", required=True)
    h.add_argument("--end", required=True)
    h.add_argument("--limit", type=int)

    sub.add_parser("tables", help="list the tables")

    m = sub.add_parser("mcp", help="run an MCP server over stdio (needs: pip install 'asense[mcp]')")
    m.add_argument("--device", action="append", metavar="ID",
                   help=f"only answer for this device; repeatable (default: ${DEVICES_ENV}, comma or space separated)")
    m.add_argument("--max-rows", type=int, default=DEFAULT_MAX_ROWS,
                   help=f"most rows one query_table call returns (default {DEFAULT_MAX_ROWS})")
    m.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES,
                   help=f"most API pages one query_table call fetches (default {DEFAULT_MAX_PAGES})")
    return parser


def _options(args) -> dict:
    opts = {
        "limit": args.limit,
        "merge": args.merge,
        "enable_correction": args.enable_correction,
        "sync_acc_gyr": args.sync_acc_gyr,
        "auto_odr": args.auto_odr,
        "load_prior_elements": args.load_prior_elements,
    }
    if args.descending:
        opts["ascending"] = False
    return {k: v for k, v in opts.items() if v is not None}


def _write_frame(df, args, out) -> None:
    if args.output:
        path = args.output
        if path.endswith(".parquet"):
            df.to_parquet(path, index=False)
        elif path.endswith(".json"):
            df.to_json(path, orient="records", date_format="iso")
        else:
            df.to_csv(path, index=False)
        print(f"wrote {len(df)} rows to {path}", file=sys.stderr)
    elif args.format == "json":
        out.write(df.to_json(orient="records", date_format="iso") + "\n")
    else:
        df.to_csv(out, index=False)


def _run_mcp(args, client: Client) -> int:
    """Serve MCP on stdio. stdout is the protocol, so every message here goes to stderr."""
    if sys.version_info < (3, 11):
        print("asense: error: 'asense mcp' needs Python 3.11 or newer and the extra: "
              "pip install 'asense[mcp]'", file=sys.stderr)
        return 1
    try:
        from . import mcp_server
    except ImportError as exc:
        print(f"asense: error: the MCP package is not installed ({exc}); run: pip install 'asense[mcp]'",
              file=sys.stderr)
        return 1
    if not client.api_key:
        print(f"asense: error: no API key: pass --api-key or set {API_KEY_ENV}", file=sys.stderr)
        return 1
    if not 1 <= args.max_rows <= MAX_ROWS_LIMIT or args.max_pages < 1:
        print(f"asense: error: --max-rows must be 1 to {MAX_ROWS_LIMIT} and --max-pages at least 1",
              file=sys.stderr)
        return 1
    devices = parse_devices(args.device, os.environ.get(DEVICES_ENV))
    mcp_server.run(client, devices, max_rows=args.max_rows, max_pages=args.max_pages)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    out = sys.stdout

    if args.command == "tables":
        out.write("\n".join(TABLES) + "\n")
        return 0

    client = Client(args.api_key, base_url=args.base_url, timeout=args.timeout)
    if args.command == "mcp":
        return _run_mcp(args, client)
    try:
        if args.command == "get":
            opts = _options(args)
            if args.raw:
                if args.output_format:
                    opts["output_format"] = args.output_format
                pages = list(client.pages(args.table, args.device_id, args.start, args.end,
                                          max_pages=args.max_pages, **opts))
                text = json.dumps(pages[0] if len(pages) == 1 else pages, indent=1)
                if args.output:
                    with open(args.output, "w") as fh:
                        fh.write(text + "\n")
                else:
                    out.write(text + "\n")
            else:
                df = client.get(args.table, args.device_id, args.start, args.end,
                                max_pages=args.max_pages, **opts)
                _write_frame(df, args, out)
        elif args.command == "timestamps":
            ts = client.timestamps(args.table, args.device_id, args.start, args.end,
                                   ascending=False if args.descending else None)
            out.write("\n".join(str(t) for t in ts) + ("\n" if ts else ""))
        elif args.command == "health":
            ts = client.health(args.device_id, args.start, args.end, limit=args.limit)
            out.write("\n".join(str(t) for t in ts) + ("\n" if ts else ""))
    except AsenseError as exc:
        print(f"asense: error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

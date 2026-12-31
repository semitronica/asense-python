"""Logic behind the ``asense mcp`` tools, without any dependency on the ``mcp`` package.

Time parsing, row flattening, summaries, device guards and the four tool
bodies live here so they can be tested on every supported Python. The MCP
wiring is in :mod:`asense.mcp_server`.
"""

from __future__ import annotations

import datetime as _dt
import math
import re
import statistics
import time as _time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .client import DESCENDING_TABLES, TABLES, Client, is_v2_production_url, to_epoch_ms
from .errors import AsenseError, ValidationError
from .frames import to_records
from .mcp_docs import describe, field_units

DEFAULT_MAX_ROWS = 500
DEFAULT_MAX_PAGES = 20
TOOL_DEFAULT_ROWS = 100
#: Hard ceiling for the ``--max-rows`` option.
MAX_ROWS_LIMIT = 5000
SIG_DIGITS = 7

_RELATIVE = re.compile(r"^-(\d+)([mhdw])$")
_UNIT_MS = {"m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 7 * 86_400_000}
_DEVICE_SPLIT = re.compile(r"[,\s]+")


class ToolInputError(ValueError):
    """The tool arguments are wrong. The message is safe to show to the model."""


# -- configuration ---------------------------------------------------------


def parse_devices(values: Optional[Iterable[str]] = None, env: Optional[str] = None) -> List[str]:
    """Return the allowed devices: the ``--device`` values if any, else the ``ASENSE_DEVICES`` text.

    De-duplicated. Each value may itself be comma- or space-separated.
    """
    out: List[str] = []
    for chunk in (list(values) if values else ([env] if env else [])):
        for dev in _DEVICE_SPLIT.split(chunk.strip()):
            if dev and dev not in out:
                out.append(dev)
    return out


# -- time ------------------------------------------------------------------


def now_ms() -> int:
    return int(_time.time() * 1000)


def parse_time(text: Any, now: int) -> int:
    """Parse a tool time argument to epoch milliseconds.

    Accepts ISO 8601 (UTC if it has no zone), epoch milliseconds, ``now`` and
    relative ``-30m``, ``-24h``, ``-7d``, ``-2w`` (counted back from ``now``).
    """
    if isinstance(text, bool) or not isinstance(text, (str, int, float)):
        raise ToolInputError(f"not a time: {text!r}")
    if isinstance(text, (int, float)):
        value = int(text)
    else:
        s = text.strip()
        if s.lower() == "now":
            return now
        rel = _RELATIVE.match(s)
        if rel:
            return now - int(rel.group(1)) * _UNIT_MS[rel.group(2)]
        if s.startswith("-") and s.lstrip("-").isdigit():
            raise ToolInputError(f"negative epoch time {text!r}; relative times need a unit: -30m, -24h, -7d, -2w")
        try:
            value = to_epoch_ms(s)
        except ValidationError:
            raise ToolInputError(
                f"not a time: {text!r}. Use ISO 8601 (UTC if no zone), epoch milliseconds, 'now', "
                "or relative -30m, -24h, -7d, -2w"
            ) from None
    if value < 0:
        raise ToolInputError(f"time before 1970: {text!r}")
    return value


def iso(ms: Any) -> str:
    """Epoch milliseconds to ISO 8601 UTC with a ``Z``, in whole milliseconds."""
    ms = float(ms)
    dt = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc) + _dt.timedelta(milliseconds=round(ms))
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


# -- values ----------------------------------------------------------------


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def round_sig(v: Any) -> Any:
    """Round floats to 7 significant digits; leave everything else as it is."""
    if isinstance(v, float) and math.isfinite(v):
        return float(f"{v:.{SIG_DIGITS}g}")
    return v


def _json_safe(v: Any) -> Any:
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return round_sig(v)


def split_constant(rows: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[str]]:
    """Split columns into (constant values, varying column names).

    A column is constant when every row has it with one value. With fewer than
    two rows only ``id`` is treated as constant. ``time`` and ``freq`` never are.
    """
    columns: List[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    constant: Dict[str, Any] = {}
    varying: List[str] = []
    for col in columns:
        if col in ("time", "freq"):
            varying.append(col)
            continue
        if len(rows) < 2:
            is_const = col == "id"
        else:
            first = rows[0].get(col, _MISSING)
            is_const = first is not _MISSING and all(r.get(col, _MISSING) == first for r in rows)
        if is_const:
            constant[col] = _json_safe(rows[0][col])
        else:
            varying.append(col)
    for lead in ("freq", "time"):  # time first, then freq
        if lead in varying:
            varying.remove(lead)
            varying.insert(0, lead)
    return constant, varying


_MISSING = object()


def summarize(rows: List[Dict[str, Any]], columns: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """Per numeric column: min, max, mean, population std, and the times of the min and max.

    Computed over every row given. ``min_at`` and ``max_at`` are the ISO times
    of the first row that holds the extreme, when rows have a ``time``.
    """
    out: Dict[str, Dict[str, Any]] = {}
    for col in columns:
        if col in ("time", "freq"):
            continue
        pairs = [(r[col], r.get("time")) for r in rows if _is_number(r.get(col))]
        if not pairs:
            continue
        values = [float(v) for v, _ in pairs]
        lo, hi = min(values), max(values)
        entry: Dict[str, Any] = {
            "min": round_sig(lo),
            "max": round_sig(hi),
            "mean": round_sig(statistics.fmean(values)),
            "std": round_sig(statistics.pstdev(values)),
            "n": len(values),
        }
        for name, target in (("min_at", lo), ("max_at", hi)):
            t = next((t for v, t in pairs if float(v) == target), None)
            if t is not None and _is_number(t):
                entry[name] = iso(t)
        if all(isinstance(v, int) and not isinstance(v, bool) for v, _ in pairs):
            entry["min"], entry["max"] = int(lo), int(hi)
        out[col] = entry
    return out


def units_for(table: str, columns: Iterable[str]) -> Dict[str, str]:
    """Units, from the data-model docs, for the given columns that have one."""
    known = field_units(table)
    known.pop("time", None)  # results show time as ISO 8601, not milliseconds
    known.setdefault("freq", "Hz")
    out = {c: known[c] for c in columns if c in known}
    for c in columns:
        if c.startswith("w_s_avg_") and table == "data":
            out[c] = "m/s"
    return out


def _display_row(row: Dict[str, Any], columns: Sequence[str]) -> List[Any]:
    out = []
    for c in columns:
        v = row.get(c)
        out.append(iso(v) if c == "time" and _is_number(v) else _json_safe(v))
    return out


# -- guards ----------------------------------------------------------------


class Guard:
    """Which devices the server may answer for. Empty means unrestricted."""

    def __init__(self, devices: Sequence[str]):
        self.devices = list(devices)

    def check(self, device_id: Any) -> str:
        if not isinstance(device_id, str) or not device_id.strip():
            raise ToolInputError("device_id is required, e.g. ASENSE00000005")
        dev = device_id.strip()
        if self.devices and dev not in self.devices:
            raise ToolInputError(
                f"device {dev!r} is not enabled on this server. Enabled devices: {', '.join(self.devices)}"
            )
        return dev


def check_table(table: Any, allowed: Sequence[str] = TABLES) -> str:
    if table not in allowed:
        raise ToolInputError(f"unknown table {table!r}; expected one of {', '.join(allowed)}")
    return table


# -- tools -----------------------------------------------------------------


class Tools:
    """The four tool bodies. Every method returns a JSON-ready dict or raises :class:`ToolInputError`."""

    def __init__(self, client: Client, devices: Sequence[str] = (), *, max_rows: int = DEFAULT_MAX_ROWS,
                 max_pages: int = DEFAULT_MAX_PAGES, now: Callable[[], int] = now_ms):
        if max_rows < 1 or max_rows > MAX_ROWS_LIMIT:
            raise ValueError(f"max_rows must be between 1 and {MAX_ROWS_LIMIT}")
        if max_pages < 1:
            raise ValueError("max_pages must be at least 1")
        self.client = client
        self.guard = Guard(devices)
        self.max_rows = max_rows
        self.max_pages = max_pages
        self.now = now

    def _call(self, fn: Callable[[], Any]) -> Any:
        """Run an SDK call and turn SDK errors into tool errors that never contain the key."""
        try:
            return fn()
        except AsenseError as exc:
            msg = str(exc)
            key = self.client.api_key
            if key:
                msg = msg.replace(key, "***")
            raise ToolInputError(f"Asense API error: {msg}") from None

    # -- list_devices ------------------------------------------------------

    def list_devices(self) -> Dict[str, Any]:
        if self.guard.devices:
            return {"source": "configuration",
                    "devices": [{"id": d, "source": "configuration"} for d in self.guard.devices]}
        if is_v2_production_url(self.client.base_url):
            raise ToolInputError(
                "No devices configured, and the v2 API has no device list. "
                "Start the server with --device ID (repeatable) or set ASENSE_DEVICES=ID1,ID2."
            )
        found = self._call(self.client.devices)
        return {"source": "api",
                "devices": [{"id": d.get("id"), "type": d.get("type"), "source": "api"} for d in found]}

    # -- query_table -------------------------------------------------------

    def query_table(self, table: str, device_id: str, start: Any, end: Any,
                    newest_first: bool = False, max_rows: int = TOOL_DEFAULT_ROWS) -> Dict[str, Any]:
        table = check_table(table)
        device = self.guard.check(device_id)
        now = self.now()
        start_ms, end_ms = parse_time(start, now), parse_time(end, now)
        if start_ms > end_ms:
            raise ToolInputError(f"start ({iso(start_ms)}) is after end ({iso(end_ms)})")
        if newest_first and table not in DESCENDING_TABLES:
            raise ToolInputError(f"newest_first works for {', '.join(DESCENDING_TABLES)} only, not {table}")
        if isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1:
            raise ToolInputError("max_rows must be a positive integer")
        max_rows = min(max_rows, self.max_rows)

        options: Dict[str, Any] = {"output_format": "dict_array", "max_pages": self.max_pages}
        if newest_first:
            options["ascending"] = False

        def fetch():
            pages = 0
            items: List[Dict[str, Any]] = []
            last: Dict[str, Any] = {}
            for body in self.client.pages(table, device, start_ms, end_ms, **options):
                pages += 1
                last = body
                items.extend(body.get("data") or [])
            return pages, items, last

        pages, items, last = self._call(fetch)
        complete, resume = True, None
        nxt = last.get("next_timestamp")
        if nxt is not None:
            nxt = int(nxt)
            beyond = nxt > end_ms if not newest_first else nxt < start_ms
            if not beyond:
                complete, resume = False, nxt

        rows = to_records(table, items)
        constant, varying = split_constant(rows)
        shown = rows[:max_rows]
        result: Dict[str, Any] = {
            "table": table,
            "device_id": device,
            "start": iso(start_ms),
            "end": iso(end_ms),
            "now": iso(now),
            "newest_first": bool(newest_first),
            "pages_fetched": pages,
            "complete": complete,
        }
        if resume is not None:
            result["resume_from"] = iso(resume)
            result["resume_hint"] = (
                "Not all records were fetched (page limit). "
                + ("Query again with end=resume_from." if newest_first else "Query again with start=resume_from.")
            )
        result.update({
            "rows_fetched": len(rows),
            "rows_returned": len(shown),
            "constant": constant,
            "columns": varying,
            "rows": [_display_row(r, varying) for r in shown],
            "summary": summarize(rows, varying),
            "units": units_for(table, list(constant) + varying),
        })
        if len(rows) > len(shown):
            result["truncated_rows"] = (
                f"{len(rows) - len(shown)} fetched rows are not listed (max_rows={max_rows}); "
                "summary covers all fetched rows."
            )
        return result

    # -- latest_summary ----------------------------------------------------

    def latest_summary(self, device_id: str, table: str = "auto", within_days: int = 30) -> Dict[str, Any]:
        device = self.guard.check(device_id)
        check_table(table, ("auto", "data", "env"))
        if isinstance(within_days, bool) or not isinstance(within_days, int) or not 1 <= within_days <= 365:
            raise ToolInputError("within_days must be an integer from 1 to 365")
        now = self.now()
        start = now - within_days * _UNIT_MS["d"]
        tried = ["data", "env"] if table == "auto" else [table]
        for t in tried:
            body = self._call(lambda t=t: self.client.query(
                t, device, start, now, ascending=False, limit=1, output_format="dict_array"))
            rows = to_records(t, body.get("data") or [])
            if not rows:
                continue
            row = rows[0]
            t_ms = row.get("time")
            record = {k: _json_safe(v) for k, v in row.items()}
            if _is_number(t_ms):
                record["time"] = iso(t_ms)
            result: Dict[str, Any] = {"table": t, "device_id": device, "now": iso(now), "record": record,
                                      "age_seconds": round((now - float(t_ms)) / 1000, 1) if _is_number(t_ms) else None,
                                      "units": units_for(t, list(row))}
            if t == "env" and row.get("is_ob_ov") == 1:
                result["warnings"] = ["is_ob_ov is 1: the dust sensor reports an obstruction, so the PM values are not valid readings."]
            return result
        return {"table": table if table != "auto" else None, "device_id": device, "now": iso(now),
                "record": None, "age_seconds": None,
                "message": (f"No {' or '.join(tried)} record for {device} in the last {within_days} days "
                            f"({iso(start)} to {iso(now)}). The device may be offline, may not fill "
                            "these tables, or may need a longer within_days.")}

    # -- describe_table ----------------------------------------------------

    def describe_table(self, table: str) -> Dict[str, Any]:
        return describe(check_table(table))

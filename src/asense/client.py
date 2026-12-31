"""HTTP client for the Asense v2 data API.

The API has one route, ``GET /``, configured by query parameters. Every
request needs ``table_name`` and ``id`` (the device id, e.g.
``ASENSE00000005``); every table except the ``health`` pseudo-table also
needs ``start_time`` and ``end_time`` as Unix epoch milliseconds.
"""

from __future__ import annotations

import datetime as _dt
import os
from typing import Any, Dict, Iterator, List, Optional, Union

import requests

from .errors import TransportError, ValidationError, error_for_status

DEFAULT_BASE_URL = "https://api.semitronica.pt/asense/v2/"
API_KEY_ENV = "ASENSE_API_KEY"
BASE_URL_ENV = "ASENSE_BASE_URL"

#: The seven data tables served by the v2 API.
TABLES = ("acc", "ain", "gyr", "fft", "data", "connected", "env")
#: High-rate sample tables, whose packets the API can merge and correct.
SAMPLE_TABLES = ("acc", "ain", "gyr")
#: Tables that accept ``ascending=false``.
DESCENDING_TABLES = ("data", "env", "connected")
#: Tables that accept ``timestamps_only=true``.
TIMESTAMP_TABLES = ("data", "env")
#: Values accepted by ``output_format``.
OUTPUT_FORMATS = ("map", "tuple_array", "dict_array", "combined_tuple", "combined_dict")

TimeLike = Union[int, float, str, _dt.datetime, _dt.date]


def to_epoch_ms(value: TimeLike) -> int:
    """Convert a time to Unix epoch milliseconds.

    Accepts epoch milliseconds (int/float, or a string of digits), an
    ISO 8601 string, a ``datetime`` (naive means UTC) or a ``date``
    (midnight UTC).
    """
    if isinstance(value, bool):
        raise ValidationError(f"not a time: {value!r}")
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, _dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=_dt.timezone.utc)
        return int(round(value.timestamp() * 1000))
    if isinstance(value, _dt.date):
        return to_epoch_ms(_dt.datetime(value.year, value.month, value.day))
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("-").isdigit():
            return int(text)
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = _dt.datetime.fromisoformat(text)
        except ValueError:
            raise ValidationError(f"not an epoch-ms or ISO 8601 time: {value!r}") from None
        return to_epoch_ms(parsed)
    raise ValidationError(f"not a time: {value!r}")


def is_v2_production_url(url: str) -> bool:
    """True when ``url`` is the v2 production URL (ignoring a trailing slash)."""
    return url.rstrip("/") == DEFAULT_BASE_URL.rstrip("/")


def _flag(value: Optional[bool]) -> Optional[str]:
    if value is None:
        return None
    return "true" if value else "false"


class Client:
    """Client for the Asense v2 API.

    :param api_key: the ``x-api-key`` value. Defaults to the
        ``ASENSE_API_KEY`` environment variable.
    :param base_url: defaults to ``ASENSE_BASE_URL`` or the production URL.
    :param timeout: seconds per request.
    :param session: an optional ``requests.Session`` to reuse.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
        session: Optional[requests.Session] = None,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get(API_KEY_ENV)
        self.base_url = base_url or os.environ.get(BASE_URL_ENV) or DEFAULT_BASE_URL
        self.timeout = timeout
        self.session = session or requests.Session()

    # -- low level ---------------------------------------------------------

    def request(self, params: Dict[str, Any], url: Optional[str] = None) -> Dict[str, Any]:
        """Send one ``GET`` with the given query parameters and return the JSON body.

        ``url`` defaults to the client's base URL.
        """
        if not self.api_key:
            raise ValidationError(
                f"no API key: pass api_key=... or set the {API_KEY_ENV} environment variable"
            )
        query = {k: v for k, v in params.items() if v is not None}
        try:
            resp = self.session.get(
                url or self.base_url,
                params=query,
                headers={"x-api-key": self.api_key, "Accept": "application/json"},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise TransportError(str(exc), exc) from exc

        try:
            body: Any = resp.json()
        except ValueError:
            body = resp.text

        if not 200 <= resp.status_code < 300:
            message = resp.reason or "request failed"
            if isinstance(body, dict):
                message = str(body.get("error") or body.get("message") or message)
            raise error_for_status(resp.status_code, message, body)
        if not isinstance(body, dict):
            raise error_for_status(resp.status_code, "response is not a JSON object", body)
        return body

    def build_params(
        self,
        table: str,
        device_id: str,
        start: Optional[TimeLike] = None,
        end: Optional[TimeLike] = None,
        *,
        limit: Optional[int] = None,
        ascending: Optional[bool] = None,
        merge: Optional[bool] = None,
        output_format: Optional[str] = None,
        timestamps_only: Optional[bool] = None,
        enable_correction: Optional[bool] = None,
        sync_acc_gyr: Optional[bool] = None,
        auto_odr: Optional[bool] = None,
        load_prior_elements: Optional[bool] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Validate arguments and build the query string for one request.

        Options left as ``None`` are not sent, so the API's own defaults apply.
        """
        if table not in TABLES and table != "health":
            raise ValidationError(f"unknown table {table!r}; expected one of {', '.join(TABLES)}")
        if not device_id:
            raise ValidationError("device_id is required")
        # The source makes them optional for 'health', but then queries
        # DynamoDB with BETWEEN None AND None, which fails; so require them.
        if start is None or end is None:
            raise ValidationError(f"start and end are required for table {table!r}")
        if ascending is False and table not in DESCENDING_TABLES:
            raise ValidationError(
                f"ascending=False is supported for {', '.join(DESCENDING_TABLES)} only"
            )
        if timestamps_only and table not in TIMESTAMP_TABLES:
            raise ValidationError(
                f"timestamps_only is supported for {', '.join(TIMESTAMP_TABLES)} only"
            )
        if output_format is not None and output_format not in OUTPUT_FORMATS:
            raise ValidationError(
                f"unknown output_format {output_format!r}; expected one of {', '.join(OUTPUT_FORMATS)}"
            )
        if limit is not None and (not isinstance(limit, int) or limit < 1):
            raise ValidationError("limit must be a positive integer")

        params: Dict[str, Any] = {
            "table_name": table,
            "id": device_id,
            "start_time": to_epoch_ms(start) if start is not None else None,
            "end_time": to_epoch_ms(end) if end is not None else None,
            "limit": limit,
            "ascending": _flag(ascending),
            "merge": _flag(merge),
            "output_format": output_format,
            "timestamps_only": _flag(timestamps_only),
            "enable_correction": _flag(enable_correction),
            "sync_acc_gyr": _flag(sync_acc_gyr),
            "auto_odr": _flag(auto_odr),
            "load_prior_elements": _flag(load_prior_elements),
        }
        if extra:
            params.update(extra)
        return params

    def devices(self) -> List[Dict[str, Any]]:
        """List the devices the key can read: ``GET {base_url}/devices`` (API v3 only).

        Returns ``[{"id": ..., "type": "structural" | "environmental" | "unknown"}, ...]``.
        The v2 API has no device list, so a client that points at the v2
        production URL raises :class:`ValidationError` without sending a request.
        """
        base = self.base_url.rstrip("/")
        if is_v2_production_url(base):
            raise ValidationError(
                "the v2 API has no device list; Client.devices() needs an API v3 base_url "
                "(base_url=... or ASENSE_BASE_URL)"
            )
        body = self.request({}, url=f"{base}/devices")
        devices = body.get("devices")
        if not isinstance(devices, list):
            raise error_for_status(200, "response has no 'devices' list", body)
        return devices

    # -- one page and many pages ------------------------------------------

    def query(self, table: str, device_id: str, start: Optional[TimeLike] = None,
              end: Optional[TimeLike] = None, **options: Any) -> Dict[str, Any]:
        """Fetch ONE page and return the raw JSON body (``data``, ``next_timestamp``...).

        ``options`` are the keyword arguments of :meth:`build_params`.
        """
        return self.request(self.build_params(table, device_id, start, end, **options))

    def pages(self, table: str, device_id: str, start: Optional[TimeLike] = None,
              end: Optional[TimeLike] = None, *, max_pages: Optional[int] = None,
              **options: Any) -> Iterator[Dict[str, Any]]:
        """Yield every page of a query, following ``next_timestamp``.

        In ascending order ``next_timestamp`` becomes the next ``start_time``;
        with ``ascending=False`` it becomes the next ``end_time``. Stops when a
        page has no ``next_timestamp``, after ``max_pages`` pages, or if the
        cursor stops moving.
        """
        params = self.build_params(table, device_id, start, end, **options)
        descending = params.get("ascending") == "false"
        count = 0
        while True:
            body = self.request(params)
            yield body
            count += 1
            if max_pages is not None and count >= max_pages:
                return
            nxt = body.get("next_timestamp")
            if nxt is None:
                return
            key = "end_time" if descending else "start_time"
            nxt = int(nxt)
            if params.get(key) == nxt:
                return
            if params.get("start_time") is not None and params.get("end_time") is not None:
                lo = nxt if not descending else params["start_time"]
                hi = params["end_time"] if not descending else nxt
                if lo > hi:
                    return
            params = dict(params, **{key: nxt})

    def items(self, table: str, device_id: str, start: Optional[TimeLike] = None,
              end: Optional[TimeLike] = None, **options: Any) -> List[Dict[str, Any]]:
        """Return the ``data`` items of every page, concatenated."""
        out: List[Dict[str, Any]] = []
        for body in self.pages(table, device_id, start, end, **options):
            out.extend(body.get("data") or [])
        return out

    # -- convenience -------------------------------------------------------

    def get(self, table: str, device_id: str, start: TimeLike, end: TimeLike, *,
            engine: str = "pandas", max_pages: Optional[int] = None, **options: Any):
        """Fetch a table into a DataFrame, following pagination.

        ``engine`` is ``"pandas"`` (default) or ``"polars"``. The request is
        sent with ``output_format=dict_array`` so the frame can be built;
        other options are passed through. See :mod:`asense.frames` for the
        frame layout of each table.
        """
        from .frames import to_frame

        if table not in TABLES:
            raise ValidationError(f"unknown table {table!r}; expected one of {', '.join(TABLES)}")
        if options.get("timestamps_only"):
            raise ValidationError("use Client.timestamps() for timestamps_only queries")
        options["output_format"] = "dict_array"
        items = self.items(table, device_id, start, end, max_pages=max_pages, **options)
        return to_frame(table, items, engine=engine)

    def timestamps(self, table: str, device_id: str, start: TimeLike, end: TimeLike, *,
                   ascending: Optional[bool] = None) -> List[int]:
        """Return only the record timestamps (epoch ms) of ``data`` or ``env``."""
        body = self.query(table, device_id, start, end, timestamps_only=True, ascending=ascending)
        return [int(t) for t in body.get("timestamps") or []]

    def health(self, device_id: str, start: TimeLike, end: TimeLike, *,
               limit: Optional[int] = None,
               max_pages: Optional[int] = None) -> List[int]:
        """Return connection timestamps (epoch ms) from the ``health`` route."""
        out: List[int] = []
        for body in self.pages("health", device_id, start, end, limit=limit, max_pages=max_pages):
            out.extend(int(t) for t in body.get("timestamps") or [])
        return out

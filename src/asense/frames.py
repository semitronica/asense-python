"""Turn v2 API items (``output_format=dict_array``) into DataFrames.

Frame layout per table:

* ``data``, ``env``, ``connected``: one row per record. ``data``'s
  ``w_s_avg`` list (six 10-minute wind-speed averages) becomes columns
  ``w_s_avg_0`` ... ``w_s_avg_5``, oldest first.
* ``acc``, ``gyr``, ``ain``: one row per sample, with columns ``time``
  (sample time, epoch ms, may be fractional) and ``acc_x``/``acc_y``/``acc_z``,
  ``gyr_x``/``gyr_y``/``gyr_z`` or ``ain_a``/``ain_b``. ``acc``'s per-packet
  ``tamb``, ``w_s`` and ``w_d`` are sparse columns, set on the packet's last
  sample. Unmerged queries (``merge=False``) also carry ``seq``, ``odr`` and
  ``scale`` on every row.
* ``fft``: one row per (record ``time``, ``freq``), with columns
  ``fft_x``/``fft_y``/``fft_z`` (merged) or ``axis`` and ``fft`` (unmerged).

Every frame has ``id``, ``time`` (epoch ms) and ``timestamp`` (UTC
datetime); the API's string ``datetime`` field is dropped in favour of
``timestamp``.
"""

from __future__ import annotations

from typing import Any, Dict, List

FLAT_TABLES = ("data", "env", "connected")


def _is_series(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) > 0
        and all(isinstance(p, dict) and "val" in p for p in value)
    )


def _flat_records(table: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    records = []
    for item in items:
        row = {k: v for k, v in item.items() if k != "datetime"}
        wsa = row.pop("w_s_avg", None) if table == "data" else None
        if isinstance(wsa, list):
            for i, point in enumerate(wsa):
                row[f"w_s_avg_{i}"] = point.get("val") if isinstance(point, dict) else point
        elif isinstance(wsa, dict):  # 'map' layout: {'w_s_avg_0': v, ...}
            row.update(wsa)
        records.append(row)
    return records


def _series_records(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for item in items:
        meta: Dict[str, Any] = {}
        series: Dict[str, List[Dict[str, Any]]] = {}
        for key, value in item.items():
            if key == "datetime":
                continue
            if _is_series(value):
                series[key] = value
            elif isinstance(value, list) and not value:
                continue
            else:
                meta[key] = value

        # Domain: 'freq' for FFT bins, otherwise 'time'.
        rows: Dict[Any, Dict[str, Any]] = {}
        for key, points in series.items():
            for point in points:
                domain = "freq" if "freq" in point else "time"
                index = point.get(domain)
                if index is None:
                    continue
                row = rows.get((domain, index))
                if row is None:
                    row = dict(meta)
                    row[domain] = index
                    rows[(domain, index)] = row
                row[key] = point.get("val")
        records.extend(sorted(rows.values(), key=lambda r: (r.get("time", 0), r.get("freq", 0))))
    return records


def to_records(table: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Flatten API items into a list of row dicts (no DataFrame library needed)."""
    if table in FLAT_TABLES:
        return _flat_records(table, items)
    return _series_records(items)


def to_frame(table: str, items: List[Dict[str, Any]], engine: str = "pandas"):
    """Build a pandas (default) or Polars DataFrame from API items."""
    records = to_records(table, items)
    if engine == "pandas":
        import pandas as pd

        df = pd.DataFrame.from_records(records)
        if "time" in df.columns:
            df["timestamp"] = pd.to_datetime(df["time"], unit="ms", utc=True)
        return df
    if engine == "polars":
        try:
            import polars as pl
        except ImportError as exc:  # pragma: no cover - depends on install
            raise ImportError("engine='polars' needs: pip install 'asense[polars]'") from exc

        df = pl.DataFrame(records, infer_schema_length=None)
        if "time" in df.columns:
            df = df.with_columns(
                pl.from_epoch((pl.col("time").cast(pl.Float64) * 1000).cast(pl.Int64), time_unit="us")
                .dt.replace_time_zone("UTC")
                .alias("timestamp")
            )
        return df
    raise ValueError(f"unknown engine {engine!r}; expected 'pandas' or 'polars'")

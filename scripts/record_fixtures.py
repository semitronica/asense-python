"""Record test fixtures by running the real v2 API code offline.

Usage::

    PYTHONDONTWRITEBYTECODE=1 python scripts/record_fixtures.py /path/to/asense_api_local

It imports the API's ``lambda_function`` from that folder (read-only; no
bytecode is written there), replaces DynamoDB with an in-memory table of
synthetic packets, calls ``lambda_handler`` for each case below and writes
``tests/fixtures/<case>.json`` as ``{"params", "status", "body"}``. No
network, no AWS credentials. The packets are synthetic, not real device data.
"""

from __future__ import annotations

import json
import sys
import types
from decimal import Decimal
from pathlib import Path

sys.dont_write_bytecode = True

DEVICE = "ASENSE00000005"
T0 = 1761822000000  # 2025-10-30T11:00:00Z


def _stub_boto3() -> None:
    boto3 = types.ModuleType("boto3")
    boto3.resource = lambda *a, **k: None
    dyn = types.ModuleType("boto3.dynamodb")
    cond = types.ModuleType("boto3.dynamodb.conditions")

    class _Key:
        def __init__(self, *a, **k):
            pass

        def __getattr__(self, name):
            return lambda *a, **k: self

        def __and__(self, other):
            return self

    cond.Key = cond.Attr = _Key
    sys.modules.update({"boto3": boto3, "boto3.dynamodb": dyn, "boto3.dynamodb.conditions": cond})


def _packets() -> dict:
    d = Decimal
    acc, gyr, ain, fft = [], [], [], []
    for p in range(3):  # three 4-sample packets at 50 Hz, 80 ms apart
        t = T0 + 80 * (p + 1)
        acc.append({"id": DEVICE, "time": d(t), "seq": d(p + 1), "scale": d(2), "odr": d(50),
                    "axyz": [d(100 * p + i) for i in range(12)],
                    "tamb": d(21), "w_s": d(150), "w_d": d(4)})
        gyr.append({"id": DEVICE, "time": d(t), "seq": d(p + 1), "scale": d(3), "odr": d(50),
                    "gxyz": [d(10 * p + i) for i in range(12)]})
        ain.append({"id": DEVICE, "time": d(t), "seq": d(p + 1), "scale": d(1), "odr": d(50),
                    "ain": [d(1000 + 10 * p + i) for i in range(8)]})
    for axis in range(3):
        fft.append({"id": DEVICE, "time": d(T0 + 60000 + axis), "scale": d(2), "odr": d(50),
                    "axis": d(axis), "fft": [d(5 * axis + i) for i in range(4)]})
    data = []
    for h in range(3):
        rec = {"id": DEVICE, "time": d(T0 + 3600000 * h), "scale": d(2), "odr": d(50),
               "w_s_avg": [d(100 + i) for i in range(6)], "tamb": d(19 + h), "lat": d("38.7"),
               "long": d("-9.1")}
        for k in ("aavgx", "aavgy", "aavgz", "theta", "phi", "nx1", "mx1"):
            rec[k] = d(1000 * (h + 1))
        data.append(rec)
    env = [{"id": DEVICE, "time": d(T0 + 3600000 * h), "temp_c": d("18.5"), "bat_mv": d(3700),
            "soc": d(87), "spl_avg_dba": d("54.2")} for h in range(3)]
    connected = [{"id": DEVICE, "time": d(T0 + 600000 * h), "isConnected": h != 1,
                  "ttl": d(1800000000)} for h in range(3)]
    return {"asense_table_acc": acc, "asense_table_gyr": gyr, "asense_table_ain": ain,
            "asense_table_fft": fft, "asense_table_data": data, "asense_table_env": env,
            "asense_table_connected": connected}


def _install_fake_db(access, tables: dict) -> None:
    def query_paginated(table_name, id_value, start_time, end_time, limit, ascending=True):
        rows = [dict(r) for r in tables.get(table_name, [])
                if r["id"] == id_value and start_time <= int(r["time"]) <= end_time]
        rows.sort(key=lambda r: int(r["time"]), reverse=not ascending)
        page = rows[:limit]
        # DynamoDB returns LastEvaluatedKey whenever the page is full.
        nxt = None
        if page and len(page) >= limit:
            nxt = int(page[-1]["time"]) + (1 if ascending else -1)
        return page, nxt

    def query_timestamps_only(table_name, id_value, start_time, end_time, ascending=True):
        rows, _ = query_paginated(table_name, id_value, start_time, end_time, 10**9, ascending)
        return [int(r["time"]) for r in rows]

    access.query_paginated = query_paginated
    access.query_timestamps_only = query_timestamps_only


def _q(table, start=T0, end=T0 + 4 * 3600000, **extra):
    params = {"table_name": table, "id": DEVICE}
    if start is not None:
        params["start_time"] = str(start)
    if end is not None:
        params["end_time"] = str(end)
    params.update({k: str(v) for k, v in extra.items()})
    return params


CASES = {
    "acc": _q("acc", output_format="dict_array"),
    "acc_unmerged": _q("acc", output_format="dict_array", merge="false"),
    "acc_page1": _q("acc", output_format="dict_array", limit=2, load_prior_elements="false"),
    "gyr": _q("gyr", output_format="dict_array"),
    "ain": _q("ain", output_format="dict_array"),
    "fft": _q("fft", output_format="dict_array"),
    "fft_unmerged": _q("fft", output_format="dict_array", merge="false"),
    "data": _q("data", output_format="dict_array"),
    "data_desc_page1": _q("data", output_format="dict_array", ascending="false", limit=2),
    "env": _q("env"),
    "connected": _q("connected"),
    "data_timestamps": _q("data", timestamps_only="true"),
    "health": _q("health", end=T0 + 3600000),
    "error_ascending_acc": _q("acc", ascending="false"),
    "error_missing_id": {"table_name": "acc"},
    "error_bad_time": _q("acc", start="abc"),
}


def main() -> None:
    src = Path(sys.argv[1]).resolve()
    _stub_boto3()
    sys.path.insert(0, str(src))
    import lambda_function  # noqa: E402
    from db import access  # noqa: E402

    _install_fake_db(access, _packets())
    lambda_function.print = lambda *a, **k: None  # silence the handler's debug logs

    out_dir = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = dict(CASES)
    for name, params in cases.items():
        resp = lambda_function.lambda_handler({"queryStringParameters": params}, None)
        record = {"params": params, "status": resp["statusCode"], "body": json.loads(resp["body"])}
        (out_dir / f"{name}.json").write_text(json.dumps(record, indent=1) + "\n")
        print(f"{name}: {resp['statusCode']}")

    # Follow-up pages, recorded from each first page's next_timestamp.
    follow = {"acc_page2": ("acc_page1", "start_time"), "data_desc_page2": ("data_desc_page1", "end_time")}
    for name, (first, key) in follow.items():
        prev = json.loads((out_dir / f"{first}.json").read_text())
        params = dict(prev["params"], **{key: str(prev["body"]["next_timestamp"])})
        resp = lambda_function.lambda_handler({"queryStringParameters": params}, None)
        record = {"params": params, "status": resp["statusCode"], "body": json.loads(resp["body"])}
        (out_dir / f"{name}.json").write_text(json.dumps(record, indent=1) + "\n")
        print(f"{name}: {resp['statusCode']}")


if __name__ == "__main__":
    main()

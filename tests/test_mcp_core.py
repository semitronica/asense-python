"""Tests of the logic behind ``asense mcp`` that need no ``mcp`` package (run on every Python)."""

import pytest

from asense import Client
from asense.client import DEFAULT_BASE_URL
from asense.mcp_core import (
    Guard,
    ToolInputError,
    Tools,
    iso,
    parse_devices,
    parse_time,
    round_sig,
    split_constant,
    summarize,
    units_for,
)
from asense.mcp_docs import TABLE_DOCS

from conftest import FAKE_KEY, add_fixture, load

T0 = 1761822000000  # 2025-10-30T11:00:00Z, the time the fixtures start at
NOW = T0 + 3 * 3600000 + 60000  # fixed clock of the hand-built latest_* fixtures
START, END = str(T0), str(T0 + 4 * 3600000)
DEV = "ASENSE00000005"


def with_format(name):
    """Recorded params plus the output_format=dict_array that the tools always send."""
    return dict(load(name)["params"], output_format="dict_array")


def tools(client, devices=(), **kw):
    return Tools(client, devices, now=lambda: NOW, **kw)


# -- time parsing -----------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("now", NOW),
    ("NOW", NOW),
    ("-30m", NOW - 30 * 60000),
    ("-24h", NOW - 24 * 3600000),
    ("-7d", NOW - 7 * 86400000),
    ("-2w", NOW - 14 * 86400000),
    ("2025-10-30T11:00:00Z", T0),
    ("2025-10-30T11:00:00", T0),  # no zone means UTC
    ("2025-10-30T12:00:00+01:00", T0),
    ("2025-10-30", 1761782400000),
    ("1761822000000", T0),
    (1761822000000, T0),
    (" now ", NOW),
])
def test_parse_time_accepts(text, expected):
    assert parse_time(text, NOW) == expected


@pytest.mark.parametrize("text", ["yesterday", "", "-5x", "-m", "+5m", "5m", "-1.5h", "-100000", None, True, [], "2025-13-45"])
def test_parse_time_rejects(text):
    with pytest.raises(ToolInputError):
        parse_time(text, NOW)


def test_iso():
    assert iso(T0) == "2025-10-30T11:00:00.000Z"
    assert iso(T0 + 161.4) == "2025-10-30T11:00:00.161Z"
    assert iso(0) == "1970-01-01T00:00:00.000Z"


# -- values, summaries ------------------------------------------------------


def test_round_sig():
    assert round_sig(0.123456789) == 0.1234568
    assert round_sig(1234567.891) == 1234568.0
    assert round_sig(3) == 3 and round_sig("x") == "x" and round_sig(True) is True


def test_split_constant():
    rows = [{"id": "A", "time": 1, "x": 5, "y": 1}, {"id": "A", "time": 2, "x": 5, "y": 2}]
    constant, varying = split_constant(rows)
    assert constant == {"id": "A", "x": 5}
    assert varying == ["time", "y"]


def test_split_constant_sparse_column_is_varying():
    rows = [{"id": "A", "time": 1, "t": 20}, {"id": "A", "time": 2}]
    constant, varying = split_constant(rows)
    assert constant == {"id": "A"} and varying == ["time", "t"]


def test_split_constant_single_row_keeps_values():
    constant, varying = split_constant([{"id": "A", "time": 1, "x": 5}])
    assert constant == {"id": "A"} and varying == ["time", "x"]
    assert split_constant([]) == ({}, [])


def test_summarize():
    rows = [{"time": T0, "v": 1.0}, {"time": T0 + 1000, "v": 4.0}, {"time": T0 + 2000, "v": 4.0},
            {"time": T0 + 3000, "v": None}, {"time": T0 + 4000, "ok": True}]
    s = summarize(rows, ["time", "v", "ok", "missing"])
    assert list(s) == ["v"]  # time, booleans and absent columns are skipped
    v = s["v"]
    assert (v["min"], v["max"], v["n"]) == (1.0, 4.0, 3)
    assert v["mean"] == 3.0 and v["std"] == 1.414214
    assert v["min_at"] == iso(T0) and v["max_at"] == iso(T0 + 1000)  # first row holding the extreme


def test_summarize_ints_stay_ints_and_no_time():
    s = summarize([{"n": 3}, {"n": 5}], ["n"])
    assert s["n"]["min"] == 3 and isinstance(s["n"]["min"], int)
    assert "min_at" not in s["n"]


def test_units_for_uses_the_docs():
    assert units_for("data", ["theta", "aavgx", "w_s_avg_3", "id", "nope"]) == {
        "theta": "degrees", "aavgx": "g", "w_s_avg_3": "m/s"}
    assert units_for("env", ["pm2_5_ug/m3", "bat_mv", "spl_avg_dba", "soc"]) == {
        "pm2_5_ug/m3": "µg/m³", "bat_mv": "mV", "spl_avg_dba": "dB(A)"}
    assert units_for("acc", ["acc_x", "scale"]) == {"acc_x": "g", "scale": "g"}
    assert units_for("gyr", ["scale"]) == {"scale": "°/s"}
    assert units_for("data", ["time"]) == {}  # time is shown as ISO 8601
    assert units_for("fft", ["freq", "fft_x"]) == {"freq": "Hz", "fft_x": "g"}


# -- guards and configuration ----------------------------------------------


def test_parse_devices():
    assert parse_devices(["A", "B,C"], "Z") == ["A", "B", "C"]  # --device wins over the env var
    assert parse_devices(None, "A, B  C,,A") == ["A", "B", "C"]
    assert parse_devices(None, None) == [] and parse_devices([], "") == []


def test_guard():
    g = Guard(["A"])
    assert g.check(" A ") == "A"
    with pytest.raises(ToolInputError, match="not enabled.*A"):
        g.check("B")
    for bad in ("", "  ", None, 5):
        with pytest.raises(ToolInputError):
            g.check(bad)
    assert Guard([]).check("anything") == "anything"


def test_guard_blocks_before_any_request(client, rsps):
    t = tools(client, [DEV])
    with pytest.raises(ToolInputError, match="not enabled"):
        t.query_table("data", "ASENSE00000099", START, END)
    with pytest.raises(ToolInputError, match="not enabled"):
        t.latest_summary("ASENSE00000099")
    assert len(rsps.calls) == 0


def test_tools_reject_bad_limits(client):
    with pytest.raises(ValueError):
        Tools(client, max_rows=0)
    with pytest.raises(ValueError):
        Tools(client, max_pages=0)


# -- list_devices ------------------------------------------------------------


def test_list_devices_configured(client, rsps):
    out = tools(client, ["A", "B"]).list_devices()
    assert out["source"] == "configuration"
    assert out["devices"] == [{"id": "A", "source": "configuration"}, {"id": "B", "source": "configuration"}]
    assert len(rsps.calls) == 0


def test_list_devices_v2_unconfigured_is_error(client, rsps):
    with pytest.raises(ToolInputError, match="--device.*ASENSE_DEVICES"):
        tools(client).list_devices()
    assert len(rsps.calls) == 0


def test_list_devices_v3(rsps):
    import responses

    rsps.add(responses.GET, "https://v3.example.invalid/asense/v3/devices", json=load("devices_v3")["body"])
    out = tools(Client(FAKE_KEY, base_url="https://v3.example.invalid/asense/v3/")).list_devices()
    assert out["source"] == "api"
    assert out["devices"][1] == {"id": "ASENSE00000007", "type": "environmental", "source": "api"}


# -- query_table -------------------------------------------------------------


def test_query_table_data(client, rsps):
    add_fixture(rsps, "data")
    out = tools(client).query_table("data", DEV, START, END)
    assert out["complete"] is True and "resume_from" not in out
    assert out["rows_fetched"] == out["rows_returned"] == 3
    assert out["start"] == "2025-10-30T11:00:00.000Z" and out["end"] == "2025-10-30T15:00:00.000Z"
    assert out["now"] == iso(NOW)
    assert out["constant"]["id"] == DEV and out["constant"]["lat"] == 38.7
    assert out["columns"][0] == "time" and "tamb" in out["columns"]
    row = dict(zip(out["columns"], out["rows"][0]))
    assert row["time"] == "2025-10-30T11:00:00.000Z" and row["tamb"] == 19
    assert out["summary"]["tamb"]["min"] == 19 and out["summary"]["tamb"]["max"] == 21
    assert out["summary"]["tamb"]["max_at"] == "2025-10-30T13:00:00.000Z"
    assert out["units"]["tamb"] == "°C" and out["units"]["lat"] == "degrees"
    assert "id" not in out["units"]


def test_query_table_relative_times_use_the_clock(client, rsps):
    rec = load("data")
    params = dict(rec["params"], start_time=str(NOW - 6 * 3600000), end_time=str(NOW))
    add_fixture(rsps, "data", params=params)
    out = tools(client).query_table("data", DEV, "-6h", "now")
    assert out["rows_fetched"] == 3 and out["start"] == iso(NOW - 6 * 3600000)


def test_query_table_max_rows_truncates_listing_not_summary(client, rsps):
    add_fixture(rsps, "env", params=with_format("env"))
    out = tools(client).query_table("env", DEV, START, END, max_rows=2)
    assert out["rows_fetched"] == 3 and out["rows_returned"] == 2 and len(out["rows"]) == 2
    assert "1 fetched rows are not listed" in out["truncated_rows"]
    assert "time" not in out["summary"]
    assert out["units"]["bat_mv"] == "mV" and out["units"]["spl_avg_dba"] == "dB(A)"


def test_query_table_server_max_rows_caps_the_tool_argument(client, rsps):
    add_fixture(rsps, "env", params=with_format("env"))
    out = tools(client, max_rows=1).query_table("env", DEV, START, END, max_rows=100)
    assert out["rows_returned"] == 1


def test_query_table_pagination_complete(client, rsps):
    params = {k: v for k, v in load("data_desc_page1")["params"].items() if k != "limit"}
    add_fixture(rsps, "data_desc_page1", params=params)
    nxt = load("data_desc_page2")["params"]
    add_fixture(rsps, "data_desc_page2", params={k: v for k, v in nxt.items() if k != "limit"})
    out = tools(client).query_table("data", DEV, START, END, newest_first=True)
    assert out["pages_fetched"] == 2 and out["complete"] is True
    assert out["rows_fetched"] == 3
    times = [r[out["columns"].index("time")] for r in out["rows"]]
    assert times == sorted(times, reverse=True)


def test_query_table_max_pages_reports_resume_point(client, rsps):
    params = {k: v for k, v in load("data_desc_page1")["params"].items() if k != "limit"}
    rec = add_fixture(rsps, "data_desc_page1", params=params)
    out = tools(client, max_pages=1).query_table("data", DEV, START, END, newest_first=True)
    assert out["complete"] is False and out["pages_fetched"] == 1
    assert out["resume_from"] == iso(rec["body"]["next_timestamp"])
    assert "end=resume_from" in out["resume_hint"]


def test_query_table_ascending_resume_hint(client, rsps):
    params = {k: v for k, v in load("acc_page1")["params"].items() if k not in ("limit", "load_prior_elements")}
    rec = add_fixture(rsps, "acc_page1", params=params)
    out = tools(client, max_pages=1).query_table("acc", DEV, START, END)
    assert out["complete"] is False and "start=resume_from" in out["resume_hint"]
    assert out["resume_from"] == iso(rec["body"]["next_timestamp"])


def test_query_table_acc_samples_and_sparse_columns(client, rsps):
    add_fixture(rsps, "acc")
    out = tools(client).query_table("acc", DEV, START, END)
    assert out["rows_fetched"] == 12 and {"time", "acc_x", "acc_y", "acc_z"} <= set(out["columns"])
    assert out["units"]["acc_x"] == "g"
    assert out["summary"]["acc_x"]["n"] == 12
    assert out["summary"]["tamb"]["n"] == 3  # tamb is set on one sample per packet


def test_query_table_fft_has_freq(client, rsps):
    add_fixture(rsps, "fft")
    out = tools(client).query_table("fft", DEV, START, END)
    assert "freq" in out["columns"] and out["units"]["freq"] == "Hz"


def test_query_table_connected(client, rsps):
    add_fixture(rsps, "connected", params=with_format("connected"))
    out = tools(client).query_table("connected", DEV, START, END)
    row = dict(zip(out["columns"], out["rows"][1]))
    assert row["isConnected"] is False and "isConnected" not in out["summary"]


@pytest.mark.parametrize("kwargs, message", [
    (dict(table="health"), "unknown table"),
    (dict(table="acc", newest_first=True), "newest_first works for"),
    (dict(start="2025-10-31", end="2025-10-30"), "is after end"),
    (dict(start="soon"), "not a time"),
    (dict(max_rows=0), "max_rows"),
    (dict(device_id=""), "device_id is required"),
])
def test_query_table_bad_arguments_send_no_request(client, rsps, kwargs, message):
    args = dict(table="data", device_id=DEV, start=START, end=END)
    args.update(kwargs)
    with pytest.raises(ToolInputError, match=message):
        tools(client).query_table(**args)
    assert len(rsps.calls) == 0


def test_api_errors_become_tool_errors_without_the_key(client, rsps):
    import responses

    rsps.add(responses.GET, DEFAULT_BASE_URL, status=403, json={"error": f"denied for {FAKE_KEY}"})
    with pytest.raises(ToolInputError) as info:
        tools(client).query_table("data", DEV, START, END)
    assert "403" in str(info.value) and FAKE_KEY not in str(info.value)


# -- latest_summary ----------------------------------------------------------


def test_latest_summary_data(client, rsps):
    add_fixture(rsps, "data_latest")
    out = tools(client).latest_summary(DEV, "data")
    assert out["table"] == "data" and out["record"]["time"] == "2025-10-30T13:00:00.000Z"
    assert out["age_seconds"] == 3660.0
    assert out["units"]["theta"] == "degrees" and "warnings" not in out


def test_latest_summary_auto_falls_back_to_env(client, rsps):
    add_fixture(rsps, "data_latest_empty")
    add_fixture(rsps, "env_latest")
    out = tools(client).latest_summary(DEV)
    assert out["table"] == "env" and out["record"]["bat_mv"] == 3700
    assert out["units"]["bat_mv"] == "mV"


def test_latest_summary_auto_prefers_data(client, rsps):
    add_fixture(rsps, "data_latest")
    assert tools(client).latest_summary(DEV, "auto")["table"] == "data"  # env is never requested


def test_latest_summary_nothing_found(client, rsps):
    add_fixture(rsps, "data_latest_empty")
    out = tools(client).latest_summary(DEV, "data")
    assert out["record"] is None and "No data record" in out["message"] and "30 days" in out["message"]


def test_latest_summary_obstruction_warning(client, rsps):
    import responses

    rec = load("env_latest")
    rec["body"]["data"][0]["is_ob_ov"] = 1
    rsps.add(responses.GET, DEFAULT_BASE_URL, json=rec["body"])
    out = tools(client).latest_summary(DEV, "env")
    assert "not valid" in out["warnings"][0]


@pytest.mark.parametrize("kwargs", [dict(table="acc"), dict(within_days=0), dict(within_days=366), dict(within_days="7")])
def test_latest_summary_bad_arguments(client, rsps, kwargs):
    with pytest.raises(ToolInputError):
        tools(client).latest_summary(DEV, **kwargs)
    assert len(rsps.calls) == 0


# -- describe_table ----------------------------------------------------------


def test_describe_table_has_every_table(client):
    t = tools(client)
    assert set(TABLE_DOCS) == {"acc", "ain", "gyr", "fft", "data", "connected", "env"}
    for name in TABLE_DOCS:
        d = t.describe_table(name)
        assert d["table"] == name and d["fields"] and d["notes"]
    with pytest.raises(ToolInputError):
        t.describe_table("health")


def test_describe_table_carries_the_documented_caveats(client):
    t = tools(client)
    env = t.describe_table("env")
    text = " ".join(env["notes"]) + " ".join(f["description"] for f in env["fields"])
    assert "estimated" in text and "dB(A) x 100" in text and "not valid" in text
    assert any("returned as 0" in n for n in env["notes"])
    fields = {f["name"]: f for f in env["fields"]}
    assert fields["pm2_5_ug/m3"]["unit"] == "µg/m³" and fields["spl_avg_uv"]["unit"] is None


def test_every_data_model_field_is_documented_or_flattened():
    """Field names come from the docs only: names here must exist in the data-model pages."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "asense-landing" / "content" / "docs" / "data-model"
    if not root.is_dir():
        pytest.skip("asense-landing checkout not next to this repo")
    for table, doc in TABLE_DOCS.items():
        text = (root / f"{table}.mdx").read_text()
        for name, *_ in doc["fields"]:
            base = "w_s_avg" if name.startswith("w_s_avg_") else name
            assert re.search(rf"`[^`]*\b{re.escape(base)}\b[^`]*`", text) or base in text, (table, name)

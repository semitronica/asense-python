import pandas as pd
import pytest

from asense.frames import to_frame, to_records

from conftest import add_fixture, load


def items(name):
    return load(name)["body"]["data"]


def test_acc_one_row_per_sample():
    df = to_frame("acc", items("acc"))
    assert len(df) == 12  # 3 packets x 4 samples
    assert {"id", "time", "timestamp", "acc_x", "acc_y", "acc_z", "tamb", "w_s", "w_d"} <= set(df.columns)
    assert df["time"].is_monotonic_increasing
    assert df["tamb"].notna().sum() == 3  # one per packet
    assert str(df["timestamp"].dt.tz) == "UTC"
    assert "datetime" not in df.columns


def test_acc_unmerged_keeps_packet_metadata():
    df = to_frame("acc", items("acc_unmerged"))
    assert len(df) == 12
    assert {"seq", "odr", "scale"} <= set(df.columns)
    assert sorted(df["seq"].unique()) == [1, 2, 3]


@pytest.mark.parametrize("table,cols", [("gyr", ["gyr_x", "gyr_y", "gyr_z"]), ("ain", ["ain_a", "ain_b"])])
def test_gyr_ain(table, cols):
    df = to_frame(table, items(table))
    assert len(df) == 12
    assert set(cols) <= set(df.columns)


def test_fft_rows_per_bin():
    df = to_frame("fft", items("fft"))
    assert len(df) == 4
    assert {"time", "freq", "fft_x", "fft_y", "fft_z"} <= set(df.columns)
    unmerged = to_frame("fft", items("fft_unmerged"))
    assert len(unmerged) == 12 and {"axis", "fft"} <= set(unmerged.columns)


def test_data_expands_w_s_avg():
    df = to_frame("data", items("data"))
    assert len(df) == 3
    assert [f"w_s_avg_{i}" for i in range(6)] == [c for c in df.columns if c.startswith("w_s_avg")]
    assert "w_s_avg" not in df.columns


def test_data_map_layout_w_s_avg():
    rows = to_records("data", [{"id": "A", "time": 1, "w_s_avg": {"w_s_avg_0": 1.0, "w_s_avg_1": 2.0}}])
    assert rows == [{"id": "A", "time": 1, "w_s_avg_0": 1.0, "w_s_avg_1": 2.0}]


@pytest.mark.parametrize("table", ["env", "connected"])
def test_flat_tables(table):
    df = to_frame(table, items(table))
    assert len(df) == 3 and "timestamp" in df.columns


def test_empty():
    assert to_frame("acc", []).empty


def test_polars_engine():
    pl = pytest.importorskip("polars")
    df = to_frame("acc", items("acc"), engine="polars")
    assert isinstance(df, pl.DataFrame)
    assert df.height == 12
    assert df.schema["timestamp"] == pl.Datetime("us", "UTC")
    pdf = to_frame("acc", items("acc"))
    assert df["timestamp"].to_list()[0] == pdf["timestamp"].iloc[0].to_pydatetime()


def test_unknown_engine():
    with pytest.raises(ValueError):
        to_frame("env", [], engine="spark")


def test_client_get_follows_pages(rsps, client):
    first = add_fixture(rsps, "acc_page1")
    add_fixture(rsps, "acc_page2")
    p = first["params"]
    df = client.get("acc", p["id"], p["start_time"], p["end_time"], limit=2, load_prior_elements=False)
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 12
    assert df["time"].is_unique

import json

import pytest

from asense.cli import main

from conftest import FAKE_KEY, add_fixture


def test_help(capsys):
    with pytest.raises(SystemExit) as info:
        main(["--help"])
    assert info.value.code == 0
    assert "get" in capsys.readouterr().out


def test_tables(capsys):
    assert main(["tables"]) == 0
    assert capsys.readouterr().out.split() == ["acc", "ain", "gyr", "fft", "data", "connected", "env"]


def test_get_csv(rsps, capsys, monkeypatch):
    monkeypatch.setenv("ASENSE_API_KEY", FAKE_KEY)
    rec = add_fixture(rsps, "data", params=None)
    p = rec["params"]
    assert main(["get", "data", p["id"], "--start", p["start_time"], "--end", p["end_time"]]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 4 and "w_s_avg_0" in lines[0]


def test_get_raw_and_descending(rsps, capsys, monkeypatch):
    monkeypatch.setenv("ASENSE_API_KEY", FAKE_KEY)
    first = add_fixture(rsps, "data_desc_page1")
    add_fixture(rsps, "data_desc_page2")
    p = first["params"]
    code = main(["get", "data", p["id"], "--start", p["start_time"], "--end", p["end_time"],
                 "--limit", "2", "--descending", "--raw", "--output-format", "dict_array"])
    assert code == 0
    pages = json.loads(capsys.readouterr().out)
    assert len(pages) == 2


def test_get_to_file(rsps, tmp_path, monkeypatch):
    monkeypatch.setenv("ASENSE_API_KEY", FAKE_KEY)
    rec = add_fixture(rsps, "acc")
    p = rec["params"]
    out = tmp_path / "acc.csv"
    assert main(["--api-key", FAKE_KEY, "get", "acc", p["id"], "--start", p["start_time"],
                 "--end", p["end_time"], "-o", str(out)]) == 0
    assert len(out.read_text().strip().splitlines()) == 13


def test_api_error_exit_code(rsps, capsys, monkeypatch):
    import responses as r
    from asense.client import DEFAULT_BASE_URL

    monkeypatch.setenv("ASENSE_API_KEY", FAKE_KEY)
    rsps.add(r.GET, DEFAULT_BASE_URL, json={"message": "Forbidden"}, status=403)
    assert main(["get", "env", "ASENSE00000005", "--start", "0", "--end", "1"]) == 1
    assert "403" in capsys.readouterr().err


def test_missing_key(capsys, monkeypatch):
    monkeypatch.delenv("ASENSE_API_KEY", raising=False)
    assert main(["get", "env", "ASENSE00000005", "--start", "0", "--end", "1"]) == 1
    assert "API key" in capsys.readouterr().err

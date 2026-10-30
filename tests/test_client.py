import datetime as dt

import pytest
import requests
import responses

from asense import (
    AuthenticationError,
    BadRequestError,
    Client,
    RateLimitError,
    ServerError,
    TransportError,
    ValidationError,
    to_epoch_ms,
)
from asense.client import DEFAULT_BASE_URL

from conftest import FAKE_KEY, add_fixture, load


def test_to_epoch_ms_forms():
    assert to_epoch_ms(1761822000000) == 1761822000000
    assert to_epoch_ms("1761822000000") == 1761822000000
    assert to_epoch_ms("2025-10-30T11:00:00Z") == 1761822000000
    assert to_epoch_ms("2025-10-30T12:00:00+01:00") == 1761822000000
    assert to_epoch_ms(dt.datetime(2025, 10, 30, 11)) == 1761822000000
    assert to_epoch_ms(dt.date(2025, 10, 30)) == 1761782400000
    with pytest.raises(ValidationError):
        to_epoch_ms("yesterday")
    with pytest.raises(ValidationError):
        to_epoch_ms(True)


def test_query_sends_key_and_params(rsps, client):
    rec = add_fixture(rsps, "env")
    p = rec["params"]
    body = client.query("env", p["id"], int(p["start_time"]), int(p["end_time"]))
    assert body == rec["body"]
    assert rsps.calls[0].request.headers["x-api-key"] == FAKE_KEY


def test_options_are_sent_as_lowercase_flags(rsps, client):
    rec = add_fixture(rsps, "acc_unmerged")
    p = rec["params"]
    client.query("acc", p["id"], p["start_time"], p["end_time"], merge=False, output_format="dict_array")
    assert rsps.calls[0].request.params["merge"] == "false"


def test_ascending_pagination_follows_next_timestamp(rsps, client):
    first = add_fixture(rsps, "acc_page1")
    second = add_fixture(rsps, "acc_page2")
    assert "next_timestamp" in first["body"]
    p = first["params"]
    pages = list(client.pages("acc", p["id"], p["start_time"], p["end_time"], limit=2,
                              output_format="dict_array", load_prior_elements=False))
    assert [pg for pg in pages] == [first["body"], second["body"]]
    assert rsps.calls[1].request.params["start_time"] == str(first["body"]["next_timestamp"])


def test_descending_pagination_moves_end_time(rsps, client):
    first = add_fixture(rsps, "data_desc_page1")
    add_fixture(rsps, "data_desc_page2")
    p = first["params"]
    items = client.items("data", p["id"], p["start_time"], p["end_time"], limit=2,
                         ascending=False, output_format="dict_array")
    times = [i["time"] for i in items]
    assert times == sorted(times, reverse=True) and len(times) == 3
    assert rsps.calls[1].request.params["end_time"] == str(first["body"]["next_timestamp"])


def test_max_pages_stops_early(rsps, client):
    first = add_fixture(rsps, "acc_page1")
    p = first["params"]
    pages = list(client.pages("acc", p["id"], p["start_time"], p["end_time"], limit=2,
                              output_format="dict_array", load_prior_elements=False, max_pages=1))
    assert len(pages) == 1


def test_timestamps_and_health(rsps, client):
    ts = add_fixture(rsps, "data_timestamps")
    hl = add_fixture(rsps, "health")
    p = ts["params"]
    assert client.timestamps("data", p["id"], p["start_time"], p["end_time"]) == ts["body"]["timestamps"]
    h = hl["params"]
    assert client.health(h["id"], h["start_time"], h["end_time"]) == hl["body"]["timestamps"]


@pytest.mark.parametrize("name", ["error_ascending_acc", "error_missing_id", "error_bad_time"])
def test_recorded_400s_raise_bad_request(rsps, client, name):
    rec = load(name)
    rsps.add(responses.GET, DEFAULT_BASE_URL, json=rec["body"], status=400)
    with pytest.raises(BadRequestError) as info:
        client.request(rec["params"])
    assert info.value.message == rec["body"]["error"]
    assert info.value.status_code == 400


@pytest.mark.parametrize(
    "status,body,exc",
    [
        (403, {"message": "Forbidden"}, AuthenticationError),
        (429, {"message": "Too Many Requests"}, RateLimitError),
        (500, {"error": "Internal Server Error: boom"}, ServerError),
        (502, "Bad Gateway", ServerError),
    ],
)
def test_status_codes_map_to_errors(rsps, client, status, body, exc):
    kwargs = {"json": body} if isinstance(body, dict) else {"body": body}
    rsps.add(responses.GET, DEFAULT_BASE_URL, status=status, **kwargs)
    with pytest.raises(exc):
        client.query("env", "ASENSE00000005", 0, 1)


def test_transport_error(rsps, client):
    rsps.add(responses.GET, DEFAULT_BASE_URL, body=requests.ConnectionError("down"))
    with pytest.raises(TransportError):
        client.query("env", "ASENSE00000005", 0, 1)


def test_local_validation(client, monkeypatch):
    with pytest.raises(ValidationError):
        client.query("nope", "ASENSE00000005", 0, 1)
    with pytest.raises(ValidationError):
        client.query("acc", "ASENSE00000005", 0, 1, ascending=False)
    with pytest.raises(ValidationError):
        client.query("acc", "ASENSE00000005", 0, 1, timestamps_only=True)
    with pytest.raises(ValidationError):
        client.query("acc", "ASENSE00000005", 0, 1, output_format="xml")
    with pytest.raises(ValidationError):
        client.query("acc", "ASENSE00000005", 0, 1, limit=0)
    with pytest.raises(ValidationError):
        client.query("acc", "ASENSE00000005", None, 1)
    with pytest.raises(ValidationError):
        client.health("ASENSE00000005", None, None)
    monkeypatch.delenv("ASENSE_API_KEY", raising=False)
    with pytest.raises(ValidationError):
        Client().query("env", "ASENSE00000005", 0, 1)


def test_env_vars(monkeypatch):
    monkeypatch.setenv("ASENSE_API_KEY", "k")
    monkeypatch.setenv("ASENSE_BASE_URL", "https://example.test/")
    c = Client()
    assert c.api_key == "k" and c.base_url == "https://example.test/"

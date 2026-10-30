"""Shared test helpers. No test touches the network: ``responses`` intercepts
every request and answers from ``tests/fixtures/*.json``, which were recorded
by running the real API code offline (``scripts/record_fixtures.py``)."""

import json
from pathlib import Path

import pytest
import responses
from responses import matchers

from asense import Client
from asense.client import DEFAULT_BASE_URL

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_KEY = "test-key-not-real"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def add_fixture(rsps, name, params=None):
    """Register a fixture's response for exactly its recorded query string."""
    rec = load(name)
    rsps.add(
        responses.GET,
        DEFAULT_BASE_URL,
        json=rec["body"],
        status=rec["status"],
        match=[
            matchers.query_param_matcher(params or rec["params"]),
            matchers.header_matcher({"x-api-key": FAKE_KEY}),
        ],
    )
    return rec


@pytest.fixture
def rsps():
    with responses.RequestsMock() as mock:
        yield mock


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("ASENSE_BASE_URL", raising=False)
    return Client(FAKE_KEY)

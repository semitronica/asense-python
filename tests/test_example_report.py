"""Tests for examples/automation/asense_report.py (no network, no real SMTP)."""

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from asense.frames import to_frame

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "asense_report", ROOT / "examples" / "automation" / "asense_report.py")
report = importlib.util.module_from_spec(spec)
sys.modules["asense_report"] = report
spec.loader.exec_module(report)

ITEMS = json.loads((ROOT / "tests" / "fixtures" / "data.json").read_text())["body"]["data"]
LAST = max(i["time"] for i in ITEMS)
LAST_DT = datetime.fromtimestamp(LAST / 1000, tz=timezone.utc)


class FakeClient:
    def __init__(self, items=None, error=None):
        self.items, self.error, self.calls = items if items is not None else ITEMS, error, []

    def get(self, table, device, start, end, **kw):
        self.calls.append((table, device, start, end))
        if self.error:
            raise self.error
        return to_frame(table, self.items)


ENV = {"ASENSE_DEVICES": "ASENSE00000005, ASENSE00000006", "REPORT_HOURS": "24"}


def test_summary_numbers_from_fixture():
    now = LAST_DT + timedelta(hours=1)
    s = report.summarise_device(FakeClient(), "ASENSE00000005", now - timedelta(hours=24), now,
                                timedelta(hours=3))
    assert s.records == len(ITEMS)
    assert s.last_record == LAST_DT
    assert not s.silent
    assert s.temp_min == min(i["tamb"] for i in ITEMS)
    assert s.temp_max == max(i["tamb"] for i in ITEMS)
    assert s.tilt_change_deg == pytest.approx(
        max(abs(ITEMS[-1][k] - ITEMS[0][k]) for k in ("theta", "phi")))


def test_silent_when_last_record_is_old():
    now = LAST_DT + timedelta(hours=5)
    s = report.summarise_device(FakeClient(), "D", now - timedelta(hours=24), now, timedelta(hours=3))
    assert s.silent


def test_silent_when_no_records():
    now = LAST_DT
    s = report.summarise_device(FakeClient(items=[]), "D", now - timedelta(hours=24), now,
                                timedelta(hours=3))
    assert s.silent and s.records == 0 and s.last_record is None
    _, text, _ = report.build_report([s], now - timedelta(hours=24), now)
    assert "never in this period" in text and "n/a" in text


def test_api_error_is_reported_not_raised():
    from asense import ServerError
    client = FakeClient(error=ServerError(503, "down"))
    s = report.summarise_device(client, "D", LAST_DT - timedelta(hours=24), LAST_DT, timedelta(hours=3))
    assert s.silent and "ServerError" in s.error


def test_report_text_and_html_escape():
    s = report.DeviceSummary(device="<b>x</b>", records=1, last_record=LAST_DT)
    subject, text, page = report.build_report([s], LAST_DT - timedelta(hours=24), LAST_DT)
    assert subject.endswith("1 device") and "silent" not in subject
    assert "<b>x</b>" not in page and "&lt;b&gt;" in page


def test_run_dry_run_prints_and_does_not_send(capsys, monkeypatch):
    monkeypatch.setattr(report, "send_email", lambda *a, **k: pytest.fail("must not send"))
    code = report.run(ENV, dry_run=True, now=LAST_DT + timedelta(hours=1), client=FakeClient())
    assert code == 0
    assert "ASENSE00000006" in capsys.readouterr().out


def test_run_sends_and_fail_on_silent(monkeypatch):
    sent = []
    monkeypatch.setattr(report, "send_email", lambda *a: sent.append(a))
    now = LAST_DT + timedelta(hours=10)
    assert report.run(ENV, now=now, client=FakeClient()) == 0
    assert report.run(ENV, fail_on_silent=True, now=now, client=FakeClient()) == 3
    assert len(sent) == 2


@pytest.mark.parametrize("env", [
    {}, {"ASENSE_DEVICES": "A", "REPORT_HOURS": "x"}, {"ASENSE_DEVICES": "A", "REPORT_HOURS": "0"}])
def test_run_rejects_bad_settings(env):
    assert report.run(env, dry_run=True, client=FakeClient()) == 1


def test_window_uses_report_hours():
    c = FakeClient()
    now = LAST_DT
    report.run({"ASENSE_DEVICES": "A", "REPORT_HOURS": "6"}, dry_run=True, now=now, client=c)
    _, _, start, end = c.calls[0]
    assert end - start == timedelta(hours=6)


def test_send_email_starttls(monkeypatch):
    log = []

    class SMTP:
        def __init__(self, host, port, timeout=None): log.append(("connect", host, port))
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, context=None): log.append("starttls")
        def login(self, u, p): log.append(("login", u))
        def send_message(self, m): log.append(("msg", m["To"], m["Subject"]))

    monkeypatch.setattr(report.smtplib, "SMTP", SMTP)
    env = {"SMTP_HOST": "smtp.example.org", "SMTP_USER": "u", "SMTP_PASSWORD": "p",
           "MAIL_FROM": "a@example.org", "MAIL_TO": "b@example.org"}
    report.send_email("S", "t", "<p>t</p>", env)
    assert log == [("connect", "smtp.example.org", 587), "starttls", ("login", "u"),
                   ("msg", "b@example.org", "S")]


def test_send_email_needs_settings():
    with pytest.raises(SystemExit):
        report.send_email("S", "t", "<p>t</p>", {})


def _handler():
    p = ROOT / "examples" / "automation" / "lambda-sam" / "handler.py"
    sp = importlib.util.spec_from_file_location("lambda_handler_mod", p)
    mod = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(mod)
    return mod


def test_lambda_handler_reads_secret_and_fails_on_silent(monkeypatch):
    mod = _handler()
    seen = {}

    class Secrets:
        def get_secret_value(self, SecretId):
            seen["arn"] = SecretId
            return {"SecretString": json.dumps({"ASENSE_API_KEY": "k", "SMTP_PASSWORD": "p"})}

    def fake_run(env, **kw):
        seen["env"], seen["kw"] = env, kw
        return 3

    monkeypatch.setattr(mod.asense_report, "run", fake_run)
    monkeypatch.setenv("SECRET_ARN", "arn:aws:secretsmanager:eu-west-1:1:secret:x")
    with pytest.raises(RuntimeError):
        mod.lambda_handler({}, None, secrets_client=Secrets())
    assert seen["env"]["ASENSE_API_KEY"] == "k" and seen["kw"] == {"fail_on_silent": True}
    assert seen["arn"].endswith(":x")

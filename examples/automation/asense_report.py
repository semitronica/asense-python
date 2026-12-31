#!/usr/bin/env python3
"""Daily Asense report by email: the job behind every "run it yourself" template.

It reads the last N hours of hourly summaries (the ``data`` table) for your
devices with the ``asense`` SDK, writes a short text and HTML report, and sends
it over SMTP. It runs in your own account (GitHub Actions, cron, AWS Lambda or
Docker); Asense runs nothing for you.

Settings come from environment variables, so no secret is in the code:

    ASENSE_API_KEY    your API key (required)
    ASENSE_DEVICES    comma-separated device ids, e.g. ASENSE00000005,ASENSE00000006
    REPORT_HOURS      hours to look back (default 24)
    SILENT_HOURS      a device with no record for this many hours is flagged (default 3)
    SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, MAIL_FROM, MAIL_TO
    SMTP_SECURITY     starttls (default), ssl or none

Run ``python asense_report.py --dry-run`` to print the report without sending it.
Exit status: 0 on success, 1 on an error, 3 with ``--fail-on-silent`` when a
device is silent (so a scheduler can show the run as failed).
"""

from __future__ import annotations

import argparse
import html
import os
import smtplib
import ssl
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Mapping, Optional, Sequence

from asense import AsenseError, Client

AXES = ("x", "y", "z")


@dataclass
class DeviceSummary:
    device: str
    records: int = 0
    last_record: Optional[datetime] = None
    silent: bool = False
    error: Optional[str] = None
    temp_min: Optional[float] = None
    temp_max: Optional[float] = None
    acc_max_g: Optional[float] = None
    tilt_change_deg: Optional[float] = None
    notes: List[str] = field(default_factory=list)


def _num(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # drop NaN


def _column(frame, name: str) -> List[float]:
    if name not in frame.columns:
        return []
    return [v for v in (_num(x) for x in frame[name].tolist()) if v is not None]


def summarise_device(client: Client, device: str, start: datetime, end: datetime,
                     silent_after: timedelta) -> DeviceSummary:
    """Fetch one device's hourly summaries and reduce them to a few numbers."""
    summary = DeviceSummary(device=device)
    try:
        frame = client.get("data", device, start, end)
    except AsenseError as exc:
        summary.error = f"{type(exc).__name__}: {exc}"
        summary.silent = True
        return summary

    summary.records = len(frame)
    if summary.records:
        last_ms = int(max(frame["time"].tolist()))
        summary.last_record = datetime.fromtimestamp(last_ms / 1000, tz=timezone.utc)
    if summary.last_record is None or end - summary.last_record > silent_after:
        summary.silent = True

    temps = _column(frame, "tamb")
    if temps:
        summary.temp_min, summary.temp_max = min(temps), max(temps)

    peaks = [abs(v) for axis in AXES
             for col in (f"amax{axis}", f"amin{axis}")
             for v in _column(frame, col)]
    if peaks:
        summary.acc_max_g = max(peaks)

    # Tilt: the largest movement of theta or phi between the first and last record.
    moves = []
    for col in ("theta", "phi"):
        values = _column(frame, col)
        if len(values) >= 2:
            moves.append(abs(values[-1] - values[0]))
    if moves:
        summary.tilt_change_deg = max(moves)
    return summary


def _fmt(value: Optional[float], unit: str = "", digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}{unit}"


def _when(value: Optional[datetime]) -> str:
    return "never in this period" if value is None else value.strftime("%Y-%m-%d %H:%M UTC")


def build_report(summaries: Sequence[DeviceSummary], start: datetime, end: datetime):
    """Return ``(subject, text, html)`` for the summaries."""
    silent = [s for s in summaries if s.silent]
    window = f"{start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC"
    flag = f" - {len(silent)} silent" if silent else ""
    subject = f"Asense report {end:%Y-%m-%d}: {len(summaries)} device{'' if len(summaries) == 1 else 's'}{flag}"

    lines = [f"Asense report for {window}", ""]
    rows = []
    for s in summaries:
        status = "SILENT" if s.silent else "ok"
        lines.append(f"{s.device}  [{status}]")
        if s.error:
            lines.append(f"  could not read data: {s.error}")
        else:
            lines.append(f"  hourly records: {s.records}, last: {_when(s.last_record)}")
            lines.append(f"  temperature: {_fmt(s.temp_min, ' °C', 1)} to {_fmt(s.temp_max, ' °C', 1)}")
            lines.append(f"  highest acceleration: {_fmt(s.acc_max_g, ' g', 4)}")
            lines.append(f"  tilt change (theta or phi): {_fmt(s.tilt_change_deg, '°', 4)}")
        lines.append("")
        cells = [s.device, status, str(s.records), _when(s.last_record),
                 f"{_fmt(s.temp_min, '', 1)} to {_fmt(s.temp_max, '', 1)}",
                 _fmt(s.acc_max_g, '', 4), _fmt(s.tilt_change_deg, '', 4)]
        rows.append("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in cells) + "</tr>")
    text = "\n".join(lines).rstrip() + "\n"

    head = ["Device", "Status", "Records", "Last record", "Temp (°C)", "Max acc (g)", "Tilt change (°)"]
    page = (
        f"<p>Asense report for {html.escape(window)}</p>"
        "<table border='1' cellpadding='4' cellspacing='0'><tr>"
        + "".join(f"<th>{h}</th>" for h in head) + "</tr>" + "".join(rows) + "</table>"
    )
    return subject, text, page


def send_email(subject: str, text: str, page: str, env: Mapping[str, str]) -> None:
    """Send the report over SMTP, using the SMTP_* and MAIL_* settings."""
    missing = [k for k in ("SMTP_HOST", "MAIL_FROM", "MAIL_TO") if not env.get(k)]
    if missing:
        raise SystemExit(f"missing settings: {', '.join(missing)}")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = env["MAIL_FROM"]
    message["To"] = env["MAIL_TO"]
    message.set_content(text)
    message.add_alternative(page, subtype="html")

    security = env.get("SMTP_SECURITY", "starttls").lower()
    port = int(env.get("SMTP_PORT") or (465 if security == "ssl" else 587))
    context = ssl.create_default_context()
    if security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(env["SMTP_HOST"], port, context=context, timeout=30)
    else:
        server = smtplib.SMTP(env["SMTP_HOST"], port, timeout=30)
    with server:
        if security == "starttls":
            server.starttls(context=context)
        if env.get("SMTP_USER"):
            server.login(env["SMTP_USER"], env.get("SMTP_PASSWORD", ""))
        server.send_message(message)


def run(env: Mapping[str, str], *, dry_run: bool = False, fail_on_silent: bool = False,
        now: Optional[datetime] = None, client: Optional[Client] = None) -> int:
    """Build and send the report. Returns the process exit status."""
    devices = [d.strip() for d in env.get("ASENSE_DEVICES", "").split(",") if d.strip()]
    if not devices:
        print("ASENSE_DEVICES is empty: list your device ids, separated by commas", file=sys.stderr)
        return 1
    try:
        hours = float(env.get("REPORT_HOURS") or 24)
        silent_hours = float(env.get("SILENT_HOURS") or 3)
    except ValueError:
        print("REPORT_HOURS and SILENT_HOURS must be numbers", file=sys.stderr)
        return 1
    if hours <= 0 or silent_hours <= 0:
        print("REPORT_HOURS and SILENT_HOURS must be above zero", file=sys.stderr)
        return 1

    end = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start = end - timedelta(hours=hours)
    client = client or Client(env.get("ASENSE_API_KEY"))
    summaries = [summarise_device(client, d, start, end, timedelta(hours=silent_hours))
                 for d in devices]
    subject, text, page = build_report(summaries, start, end)

    if dry_run:
        print(subject, "", text, sep="\n")
    else:
        send_email(subject, text, page, env)
        print(f"sent: {subject}")
    if fail_on_silent and any(s.silent for s in summaries):
        return 3
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Email a daily Asense report.")
    parser.add_argument("--dry-run", action="store_true", help="print the report, send nothing")
    parser.add_argument("--fail-on-silent", action="store_true",
                        help="exit with status 3 when a device is silent")
    args = parser.parse_args(argv)
    try:
        return run(os.environ, dry_run=args.dry_run, fail_on_silent=args.fail_on_silent)
    except AsenseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

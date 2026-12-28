"""
Email really leaves over SMTP, SMTP failures are handled, and schedules
keep their local time across daylight-saving changes.

- F43 "Real email delivered": a subscription run sends its email, with the
  Excel result attached, to a real SMTP server (tests/smtp_sink.py) - no
  mocked send_email.
- F44 "SMTP failure handled": with the mail server down, send_email returns
  a readable error instead of raising, and the run is recorded as failed.
- F43 "Daylight-saving / timezone": a daily 09:00 job runs at 09:00 local
  time on both sides of a clock change.
"""
import io
import os
import socket
from datetime import datetime
from unittest.mock import patch

import pytest
from openpyxl import load_workbook

from tests.smtp_sink import SmtpSink
from tests.test_alerts_and_subscriptions import SALES_ROWS, _make_job, _replay_ok, app, people  # noqa: F401  (fixtures)

from app.services import email_service, job_schedule, scheduled_job_runner

SMTP_VARS = ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM_EMAIL", "SMTP_USE_TLS", "SMTP_USE_SSL")


@pytest.fixture
def smtp_env(monkeypatch):
    for name in SMTP_VARS:
        monkeypatch.delenv(name, raising=False)

    def point_at(port):
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(port))
        monkeypatch.setenv("SMTP_USE_TLS", "false")
        monkeypatch.setenv("SMTP_FROM_EMAIL", "saarthi@example.test")
    return point_at


def _closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_subscription_email_is_delivered_over_smtp_with_the_excel(people, smtp_env):
    job = _make_job(people["asha"], job_code="SUBS00001", job_type="S", rule=None,
                    name="Weekly sales", subject_template="", message_template="",
                    recipients=["asha@acme.com", "partner@example.org"], attach_scope="full")
    with SmtpSink() as sink:
        smtp_env(sink.port)
        with _replay_ok(SALES_ROWS), patch.object(scheduled_job_runner, "_log_run_query", return_value=None):
            run = scheduled_job_runner.execute_job(job, now=datetime(2026, 10, 21, 9, 0))

    assert run.status == "sent", run.error
    assert len(sink.messages) == 1
    msg = sink.messages[0]
    assert "Weekly sales" in msg["Subject"]
    assert sorted(sink.envelopes[0][1]) == ["asha@acme.com", "partner@example.org"]
    assert msg["From"] == "saarthi@example.test"

    attachments = [p for p in msg.iter_attachments()]
    assert len(attachments) == 1 and attachments[0].get_filename().endswith(".xlsx")
    sheet = load_workbook(io.BytesIO(attachments[0].get_content())).active
    values = [c for row in sheet.iter_rows(values_only=True) for c in row]
    assert {"APAC", "EU", "LATAM"} <= set(values)  # the full result, every row


def test_send_email_with_the_mail_server_down_returns_an_error(smtp_env):
    smtp_env(_closed_port())
    ok, error = email_service.send_email(["asha@acme.com"], "Hello", "Body")
    assert ok is False
    assert "could not be sent" in error.lower()


def test_run_with_the_mail_server_down_is_recorded_as_failed(people, smtp_env):
    job = _make_job(people["asha"], job_code="SUBS00002", job_type="S", rule=None)
    smtp_env(_closed_port())
    with _replay_ok(SALES_ROWS), patch.object(scheduled_job_runner, "_log_run_query", return_value=None):
        run = scheduled_job_runner.execute_job(job, now=datetime(2026, 10, 21, 9, 0))
    assert run.status == "failed", run.status
    assert "could not be sent" in (run.error or "").lower()


@pytest.mark.parametrize("zone, before, after", [
    # Europe/London: clocks go forward 29 Mar 2026, back 25 Oct 2026.
    ("Europe/London", datetime(2026, 3, 27, 12, 0), datetime(2026, 3, 30, 12, 0)),
    ("Europe/London", datetime(2026, 10, 23, 12, 0), datetime(2026, 10, 26, 12, 0)),
    # America/New_York: forward 8 Mar 2026, back 1 Nov 2026.
    ("America/New_York", datetime(2026, 3, 6, 20, 0), datetime(2026, 3, 9, 20, 0)),
    ("America/New_York", datetime(2026, 10, 30, 20, 0), datetime(2026, 11, 2, 20, 0)),
])
def test_daily_job_keeps_its_local_time_across_a_clock_change(zone, before, after):
    from zoneinfo import ZoneInfo
    schedule = {"frequency": "daily", "time": "09:00", "timezone": zone}
    runs, t = [], before
    while t < after:
        t = job_schedule.next_run_after(schedule, t)
        runs.append(t)
    local = [r.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo(zone)) for r in runs]
    assert len(local) >= 2
    assert all((x.hour, x.minute) == (9, 0) for x in local), local
    offsets = {x.utcoffset() for x in local}
    assert len(offsets) == 2, "the runs should straddle the clock change"


def test_job_inside_the_skipped_hour_still_runs_once_that_day():
    """02:30 does not exist in London on 29 Mar 2026; the job still runs once."""
    schedule = {"frequency": "daily", "time": "01:30", "timezone": "Europe/London"}
    first = job_schedule.next_run_after(schedule, datetime(2026, 3, 28, 12, 0))
    second = job_schedule.next_run_after(schedule, first)
    assert (second - first).total_seconds() == 23 * 3600  # short day, still one run

"""
Setting up an alert from a new question on Management > Alerts &
Subscriptions, and finding it on the Alerts list.
"""
import uuid

from playwright.sync_api import expect

from tests.e2e import server as srv
from tests.e2e.conftest import login


def test_create_alert_from_a_new_question(page, live_server):
    login(page, srv.ALICE, "/alerts/new")

    page.locator("#alQuestion").fill(srv.SALES_QUESTION)
    page.locator("#alAskBtn").click()

    # The answer's rows are previewed and rules that fit its columns offered.
    preview = page.locator("#alPreviewWrap")
    expect(preview).to_contain_text("North")
    rule = page.locator("#alRuleOptions .al-opt:not([data-sid=own])").first
    expect(rule).to_contain_text("sales_amount goes below")
    rule.click()
    rule.locator("input:not([type=radio])").fill("100000")

    name = f"Regional sales watch {uuid.uuid4().hex[:6]}"
    page.locator("#alName").fill(name)
    page.locator("#alRecipients").fill("me")
    page.locator("#alSave").click()

    page.wait_for_url(lambda url: "/alerts?saved=" in url)
    expect(page.get_by_text(name).first).to_be_visible()

    from app.models.scheduled_job import ScheduledJob
    with live_server.app.app_context():
        job = ScheduledJob.query.filter_by(name=name).one()
        assert job.job_type == "A"
        assert "100000" in str(job.rule), job.rule

    assert not page.js_errors, page.js_errors
    assert not page.server_errors, page.server_errors

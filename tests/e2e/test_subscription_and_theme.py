"""
Browser journeys added for the test-cycle runner:

- F43: setting up a SUBSCRIPTION (send me this result on a schedule) on
  Management > Alerts & Subscriptions, with a weekly schedule, and finding
  it on the Reports list.
- F62: choosing the Light theme in Settings > Appearance and keeping it on
  every page, including the sign-in page.
"""
import uuid

from playwright.sync_api import expect

from tests.e2e import server as srv
from tests.e2e.conftest import login


def test_create_weekly_subscription_from_a_new_question(page, live_server):
    login(page, srv.ALICE, "/alerts/new")

    page.locator("#alTypeSubOpt").click()
    # A subscription has no rule: the rule card gives way to "when and how".
    expect(page.locator("#alSubCard")).to_be_visible()
    expect(page.locator("#alRuleCard")).to_be_hidden()

    page.locator("#alQuestion").fill(srv.SALES_QUESTION)
    page.locator("#alAskBtn").click()
    expect(page.locator("#alPreviewWrap")).to_contain_text("North")

    page.locator("#alFrequency").select_option("weekly")
    expect(page.locator("#alWeekday")).to_be_visible()
    page.locator("#alWeekday").select_option("0")  # Monday
    page.locator("#alTime").fill("08:00")
    expect(page.locator("#alSkipEmptyLbl")).to_be_visible()
    page.locator("#alSkipEmpty").check()

    name = f"Weekly sales report {uuid.uuid4().hex[:6]}"
    page.locator("#alName").fill(name)
    page.locator("#alRecipients").fill("me")
    expect(page.locator("#alSave")).to_contain_text("ubscription")
    page.locator("#alSave").click()

    page.wait_for_url(lambda url: "/alerts?saved=" in url)
    expect(page.get_by_text(name).first).to_be_visible()

    from app.models.scheduled_job import ScheduledJob
    with live_server.app.app_context():
        job = ScheduledJob.query.filter_by(name=name).one()
        assert job.job_type == "S"
        assert job.rule in (None, {}), job.rule
        assert job.schedule["frequency"] == "weekly" and job.schedule["weekday"] == 0
        assert job.schedule["time"] == "08:00"
        assert job.skip_if_empty is True
        assert job.next_run_at is not None
        assert job.recipients, job.recipients

    assert not page.js_errors, page.js_errors
    assert not page.server_errors, page.server_errors


def test_light_theme_is_kept_on_every_page_and_the_sign_in_page(page, live_server):
    login(page, srv.ALICE, "/settings")
    html = page.locator("html")
    expect(html).to_have_attribute("data-theme", "dark")  # the default

    page.locator("label[for=themeLight]").click()
    expect(html).to_have_attribute("data-theme", "light")

    for path in ("/index", "/query_logs", "/alerts", "/database_connections"):
        page.goto(live_server.url + path)
        expect(html).to_have_attribute("data-theme", "light")

    # Signed out, the sign-in page keeps the choice too.
    page.evaluate("localStorage.removeItem('access_token'); localStorage.removeItem('token')")
    page.goto(live_server.url + "/")
    expect(html).to_have_attribute("data-theme", "light")

    # And switching back is kept as well.
    page.goto(live_server.url + "/settings")
    page.locator("label[for=themeDark]").click()
    page.goto(live_server.url + "/index")
    expect(html).to_have_attribute("data-theme", "dark")

    assert not page.js_errors, page.js_errors

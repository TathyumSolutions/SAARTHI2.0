"""
Asking questions in the chat, as a user sees it: the answer, the table or
single figure, the chart, the Excel download, like/dislike, and Recents.

The AI is the fake in tests/e2e/server.py, so these tests check the screens,
not answer quality.
"""
import io
import re

from openpyxl import load_workbook
from playwright.sync_api import expect

from tests.e2e import server as srv
from tests.e2e.conftest import login

LAST_ANSWER = ".assistant-main-answer >> nth=-1"


def ask(page, question, expect_answer):
    """Types `question`, sends it, and waits until the whole answer (typed
    out letter by letter on screen) and its extras are shown. Returns the
    answer's like/dislike box."""
    page.wait_for_function("() => window.activeBackendModelName")
    page.locator("textarea.chat-input").fill(question)
    page.locator("button.send-btn").click()
    expect(page.locator(".assistant-main-answer").last).to_have_text(expect_answer, timeout=30_000)
    return page.locator(".feedback-buttons").last


def test_chat_bar_selects_the_saved_model(page):
    login(page, srv.ALICE)
    page.wait_for_function("() => window.activeBackendModelName", timeout=15_000)
    assert page.evaluate("() => window.activeBackendModelName") == srv.TEST_MODEL


def test_new_user_picks_a_model_and_it_is_saved(page):
    login(page, srv.DAVE)
    dropdown = page.locator("#standard-llm-dropdown")
    dropdown.locator(f"option[value='{srv.TEST_MODEL}']").wait_for(state="attached")
    assert not page.evaluate("() => window.activeBackendModelName")

    with page.expect_response(lambda r: "/api/user/model-pipeline/main-model" in r.url) as res:
        dropdown.select_option(srv.TEST_MODEL)
    assert res.value.ok, res.value.text()

    page.reload()
    page.wait_for_function("m => window.activeBackendModelName === m", arg=srv.TEST_MODEL)


# Category labels of the chart drawn on a canvas, whichever library drew it.
CHART_LABELS = """el => {
    if (window.Chart && Chart.getChart(el)) return Chart.getChart(el).data.labels;
    for (let n = el; n && window.echarts; n = n.parentElement) {
        const inst = echarts.getInstanceByDom(n);
        if (!inst) continue;
        const o = inst.getOption();
        for (const ax of [].concat(o.xAxis || [], o.yAxis || [])) {
            if (ax.type === 'category' && ax.data) return ax.data.map(d => (d && d.value !== undefined) ? d.value : d);
        }
        const data = ((o.series || [])[0] || {}).data || [];
        return data.map(d => d.name);
    }
    return null;
}"""


def test_question_shows_answer_chart_and_downloads_all_rows(page):
    login(page, srv.ALICE)
    ask(page, srv.SALES_QUESTION, srv.SALES_ANSWER)

    assert "North has the highest sales" in page.locator(LAST_ANSWER).inner_text()
    assert page.get_by_text("North and South together make up over half of all sales.").is_visible()

    # The chart is really drawn (Chart.js or ECharts), with the top 5 regions.
    canvas = page.locator(".assistant-extra-output canvas").last
    canvas.wait_for()
    labels = page.wait_for_function(CHART_LABELS, arg=canvas.element_handle()).json_value()
    assert labels == ["North", "South", "East", "West", "Central"], labels
    assert canvas.bounding_box()["height"] > 100

    # The chart shows 5 of 7 regions, so the full result is offered as Excel.
    followup = page.locator(".export-followup").last
    assert re.search(r"\b7\b", followup.inner_text()), followup.inner_text()  # all 7 rows offered
    with page.expect_download() as dl:
        followup.locator(".export-download-btn").click()
    data = io.BytesIO(open(dl.value.path(), "rb").read())
    sheet = load_workbook(data).active
    rows = list(sheet.iter_rows(values_only=True))
    assert dl.value.suggested_filename.endswith(".xlsx")
    assert len(rows) == 1 + len(srv.SALES_ROWS)  # header + every region
    assert "Islands" in [r[0] for r in rows]

    assert not page.js_errors, page.js_errors
    assert not page.server_errors, page.server_errors


def test_single_figure_question_shows_kpi_card_and_sql(page):
    login(page, srv.ALICE)
    ask(page, srv.COUNT_QUESTION, srv.COUNT_ANSWER)

    assert "1,284 active loans" in page.locator(LAST_ANSWER).inner_text()
    kpi = page.get_by_text("Single summary entry").last
    assert kpi.is_visible()
    assert "1284" in kpi.locator("xpath=..").inner_text()
    assert page.get_by_text("SELECT COUNT(*) AS active_loans", exact=False).count() >= 1
    assert not page.js_errors, page.js_errors


def test_like_is_saved_against_the_query(page, live_server):
    login(page, srv.ALICE)
    feedback = ask(page, srv.SALES_QUESTION, srv.SALES_ANSWER)
    query_code = feedback.get_attribute("data-query-code")
    assert query_code and query_code.startswith("QUERY")

    with page.expect_response("**/api/feedback") as res:
        feedback.locator("button").first.click()
    assert res.value.ok, res.value.text()
    assert all(b.is_disabled() for b in feedback.locator("button").all())

    from app.models.feedback import ResponseFeedback
    with live_server.app.app_context():
        row = ResponseFeedback.query.filter_by(query_code=query_code).one()
        assert row.feedback_type == "like"
        assert row.user_id == 1  # alice, the signed-in user


def test_dislike_asks_for_remarks_and_saves_them(page, live_server):
    login(page, srv.ALICE)
    feedback = ask(page, srv.COUNT_QUESTION, srv.COUNT_ANSWER)
    query_code = feedback.get_attribute("data-query-code")

    feedback.locator("button").nth(1).click()
    dialog = page.locator("#dislike-remarks-box")
    dialog.wait_for(state="visible")
    page.locator("#dislike-remarks-text").fill("Should exclude written-off loans")
    with page.expect_response("**/api/feedback") as res:
        dialog.get_by_role("button", name="Submit").click()
    assert res.value.ok
    dialog.wait_for(state="hidden")

    from app.models.feedback import ResponseFeedback
    with live_server.app.app_context():
        row = ResponseFeedback.query.filter_by(query_code=query_code).one()
        assert row.feedback_type == "dislike"
        assert row.remarks == "Should exclude written-off loans"


def test_conversation_is_kept_in_recents_and_reopens(page):
    login(page, srv.BOB)
    ask(page, srv.SALES_QUESTION, srv.SALES_ANSWER)

    recent = page.get_by_text("💬 What are total sales", exact=False).first
    recent.wait_for(timeout=15_000)

    # Start a new chat (the answer leaves the screen), reload, then reopen
    # the saved conversation from Recents.
    page.locator("#new-chat-btn").click()
    expect(page.locator(".assistant-main-answer")).to_have_count(0)
    page.reload()
    page.get_by_text("💬 What are total sales", exact=False).first.click()
    expect(page.get_by_text(srv.SALES_ANSWER).first).to_be_visible()


def test_question_appears_in_query_logs(page):
    login(page, srv.CAROL)
    ask(page, srv.COUNT_QUESTION, srv.COUNT_ANSWER)

    page.goto("/query_logs")
    page.get_by_text(srv.COUNT_QUESTION).first.wait_for()
    assert not page.js_errors, page.js_errors

"""
Browser checks for the screens the other journey files do not drive:
attaching several files in chat (F13), Data Sources filters (F14), pie and
line charts and the visual pane (F25, F61), Query Logs filters (F40), the
main set-up screens (F55) and the Guardrails page (F56).

Each test leaves a screenshot of its last screen in tests/e2e/artifacts/
(see conftest.py), which the test-cycle runner links in the workbook.
"""
import socket
import uuid

import pytest
from playwright.sync_api import expect

from tests.e2e import server as srv
from tests.e2e.conftest import login
from tests.e2e.test_chat_journeys import ask
from tests.e2e.test_data_journeys import data_source_names, upload_spreadsheet

SERIES_TYPES = """el => {
    const inst = window.echarts && window.echarts.getInstanceByDom(el);
    if (!inst) return null;
    return (inst.getOption().series || []).map(s => s.type);
}"""


def chart_types(page):
    holder = page.locator(".sv-pane .sv-chart").last
    holder.wait_for()
    return page.wait_for_function(SERIES_TYPES, arg=holder.element_handle()).json_value()


def no_errors(page):
    assert not page.js_errors, page.js_errors
    assert not page.server_errors, page.server_errors


# ---------------------------------------------------------------- F13
def test_several_and_large_files_attached_at_once(page, tmp_path):
    login(page, srv.CAROL)
    page.wait_for_function("() => window.activeBackendModelName")
    paths = []
    for i in range(4):
        p = tmp_path / f"small_{i}.csv"
        p.write_text("city,amount\nPune,1\nNagpur,2\n")
        paths.append(str(p))
    big = tmp_path / "large.csv"
    with open(big, "w") as fh:                        # about 20 MB
        fh.write("city,amount\n")
        row = "Mumbai,123456789\n"
        fh.write(row * (20 * 1024 * 1024 // len(row)))
    paths.append(str(big))
    page.locator("#attachInput").set_input_files(paths)
    chips = page.locator("#attachmentBar .attachment-chip .chip-name")
    expect(chips).to_have_count(5, timeout=60_000)
    import os
    shown = sorted(os.path.splitext(t)[0] for t in chips.all_inner_texts())
    assert shown == sorted(os.path.splitext(os.path.basename(p))[0] for p in paths), shown
    assert not page.dialogs, page.dialogs
    no_errors(page)


# ---------------------------------------------------------------- F14
def test_data_sources_filters_and_search(page, tmp_path):
    login(page, srv.CAROL, "/spreadsheets")
    name = f"Filter Targets {uuid.uuid4().hex[:6]}"
    upload_spreadsheet(page, name, tmp_path)
    assert any(name in n for n in data_source_names(page))
    titles = page.locator(".ds-card-title")

    page.locator('.ds-filter-btn[data-filter="database"]').first.click()
    expect(titles.filter(has_text=name)).to_have_count(0)
    page.locator('.ds-filter-btn[data-filter="spreadsheet"]').first.click()
    expect(titles.filter(has_text=name)).to_have_count(1)
    page.locator('.ds-filter-btn[data-filter="all"]').first.click()
    page.locator("#dsSearch").fill(name)
    expect(titles).to_have_count(1)
    page.locator("#dsSearch").fill("no-such-source-xyz")
    expect(titles).to_have_count(0)
    no_errors(page)


# ---------------------------------------------------------------- F25
def test_pie_and_line_charts(page):
    login(page, srv.CAROL)
    ask(page, srv.TREND_QUESTION, srv.TREND_ANSWER)
    assert "line" in chart_types(page), "the trend answer is not drawn as a line"

    ask(page, srv.SHARE_QUESTION, srv.SHARE_ANSWER)
    pane = page.locator(".sv-pane").last
    share_tab = pane.locator('[data-sv-view^="share-"]')
    if share_tab.count():
        share_tab.first.click()
    assert "pie" in chart_types(page), "the share answer has no pie/donut view"
    no_errors(page)


# ---------------------------------------------------------------- F40
def test_query_logs_filters(page):
    login(page, srv.CAROL)
    ask(page, srv.COUNT_QUESTION, srv.COUNT_ANSWER)
    ask(page, srv.SALES_QUESTION, srv.SALES_ANSWER)
    page.goto("/query_logs")
    page.get_by_text(srv.COUNT_QUESTION).first.wait_for()
    page.get_by_text(srv.SALES_QUESTION).first.wait_for()

    page.locator('#qySourceFilters [data-source="DB"]').click()
    expect(page.get_by_text(srv.SALES_QUESTION)).to_have_count(0)
    expect(page.get_by_text(srv.COUNT_QUESTION).first).to_be_visible()

    page.locator('#qySourceFilters [data-source="all"]').click()
    page.locator("#qySearch").fill("total sales by region")
    expect(page.get_by_text(srv.COUNT_QUESTION)).to_have_count(0)
    expect(page.get_by_text(srv.SALES_QUESTION).first).to_be_visible()
    no_errors(page)


# ---------------------------------------------------------------- F55
def _postgres():
    from tests.world import postgres_url
    return postgres_url()


def test_screen_database_connection(page):
    url = _postgres()
    if not url:
        pytest.skip("CANNOT TEST: no PostgreSQL reachable - set TEST_POSTGRES_URL")
    from urllib.parse import urlparse
    u = urlparse(url)
    login(page, srv.ALICE, "/database_connections")
    page.locator(".db-type-card", has_text="PostgreSQL").first.click()
    page.locator("#connectionName").fill(f"Browser PG {uuid.uuid4().hex[:6]}")
    page.locator("#host").fill(u.hostname)
    page.locator("#port").fill(str(u.port or 5432))
    page.locator("#databaseName").fill(u.path.lstrip("/") or "postgres")
    page.locator("#username").fill(u.username)
    page.locator("#password").fill(u.password or "")
    page.locator("#testConnectionBtn").click()
    expect(page.locator("#testResult.success")).to_be_visible(timeout=20_000)
    no_errors(page)


def test_screen_document_upload(page, tmp_path):
    doc = tmp_path / f"policy_{uuid.uuid4().hex[:6]}.txt"
    doc.write_text("Refunds are paid within 14 days.\n")
    login(page, srv.ALICE, "/unstructured_data")
    page.locator('.file-type-card[data-type="documents"]').click()
    page.locator("#fileInput").set_input_files(str(doc))
    with page.expect_response(lambda r: "/api/upload/unstructured" in r.url) as res:
        page.locator("#uploadBtn").click()
    assert res.value.ok, res.value.text()
    expect(page.locator("#uploadedFilesBody")).to_contain_text(doc.name, timeout=15_000)
    no_errors(page)


def test_screen_api_connector(page, monkeypatch):
    real = socket.getaddrinfo

    def resolve(host, *a, **k):          # the example host has no DNS here
        if host == "api.example.com":
            return real("93.184.216.34", *a, **k)
        return real(host, *a, **k)
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    name = f"rates_{uuid.uuid4().hex[:6]}"
    login(page, srv.ALICE, "/api_connectors/rest_apis")
    page.locator("#integrationName").fill(name)
    page.locator("#baseUrl").fill("https://api.example.com")
    page.locator("#endpoint").fill("/v1/rates")
    page.locator("#apiDescription").fill("Daily currency rates")
    with page.expect_response(lambda r: r.url.endswith("/api_connectors/save_tool")) as res:
        page.locator("#saveBtn").click()
    assert res.value.ok, res.value.text()
    expect(page.locator("#toolsTableBody")).to_contain_text(name, timeout=15_000)
    no_errors(page)


def test_screen_settings_query_instructions(page):
    text = f"Show money in INR {uuid.uuid4().hex[:6]}"
    login(page, srv.ALICE, "/settings")
    page.locator(".settings-main-header", has_text="Query Instructions").click()
    page.locator("#queryInstructions").fill(text)
    page.get_by_role("button", name="Save Instructions").click()
    expect(page.locator("#instructionsSaveStatus")).to_contain_text("Saved")
    page.reload()
    page.locator(".settings-main-header", has_text="Query Instructions").click()
    expect(page.locator("#queryInstructions")).to_have_value(text)
    no_errors(page)


def test_screen_llm_mapping(page):
    login(page, srv.ALICE, "/llm_mapping")
    users = page.locator("#userList input.user-checkbox")
    resources = page.locator("#resourceList input.resource-checkbox")
    users.first.wait_for()
    if not resources.count():
        resources.first.wait_for(timeout=5_000)
    users.first.check()
    resources.first.check()
    page.locator("#addPendingBtn").click()
    with page.expect_response(lambda r: r.url.endswith("/api/resource-mapping") and r.request.method == "POST") as res:
        page.locator("#saveMappingsBtn").click()
    assert res.value.ok, res.value.text()
    no_errors(page)


# ---------------------------------------------------------------- F56
def test_guardrails_setting_is_saved(page):
    login(page, srv.ALICE, "/governance/security-guardrails")
    first = page.locator("#sgRows [data-open]").first
    first.wait_for()
    first.click()
    button = page.locator("#sgSave, #sgAdd").first
    button.wait_for()
    with page.expect_response(lambda r: "/api/guardrails/cards/" in r.url and r.request.method == "PUT") as res:
        button.click()
    assert res.value.ok, res.value.text()
    card_id = res.value.url.rsplit("/", 1)[-1]
    cards = page.request.get("/api/guardrails/cards",
                             headers={"Authorization": "Bearer " + page.evaluate("localStorage.getItem('saarthi_token')")})
    stored = [c for c in cards.json().get("cards", []) if str(c.get("id")) == card_id]
    assert stored and stored[0]["state"]["enabled"], stored
    no_errors(page)


# ---------------------------------------------------------------- F61
def test_visual_pane_switch_view_and_export(page):
    login(page, srv.CAROL)
    ask(page, srv.TREND_QUESTION, srv.TREND_ANSWER)
    pane = page.locator(".sv-pane").last
    tabs = pane.locator("[data-sv-view]")
    tabs.first.wait_for()
    if tabs.count() > 1:
        tabs.nth(1).click()
        expect(tabs.nth(1)).to_have_attribute("aria-selected", "true")
    pane.locator("[data-sv-explore]").click()
    with page.expect_download() as dl:
        page.locator(".sv-explore [data-sv-excel]").click()
    assert dl.value.suggested_filename.endswith(".xlsx")
    no_errors(page)

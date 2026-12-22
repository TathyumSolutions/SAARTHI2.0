"""
Every page opens for a signed-in admin with no JavaScript errors and no
server errors (HTTP 500+) from the API calls the page makes as it loads.

The pages are opened as Erin, a new admin with no data, so the result does
not depend on what other tests uploaded.
"""
import pytest

from tests.e2e import server as srv
from tests.e2e.conftest import login_token

PAGES = [
    "/index", "/settings", "/api_mode", "/data_sources", "/query_logs", "/alerts", "/alerts/new",
    "/llm_calls", "/unstructured_data", "/unstructured-data/documents", "/unstructured-data/images",
    "/unstructured-data/videos", "/unstructured-data/audio", "/unstructured-data/email-archives",
    "/database/oracle", "/database/sap-hana", "/database/sap-erp", "/database/salesforce",
    "/database/microsoft-dynamics", "/database/postgresql", "/database/mysql", "/database/mongodb",
    "/database/snowflake", "/database/bigquery", "/database/redis", "/database/amazon-rds",
    "/database/azure-sql", "/database/teradata", "/database/cassandra", "/database_connections",
    "/spreadsheets", "/build_warehouse", "/warehouse/mapping", "/model_selection",
    "/api_connectors/rest_apis", "/models/claude-sonnet", "/models/gpt4-turbo", "/models/llama",
    "/models/gemini-pro", "/models/mixtral", "/models/configure-new", "/connections/sap-hana-prod",
    "/connections/oracle-erp", "/connections/salesforce-crm", "/connections/postgresql-main",
    "/connections/mongodb-analytics", "/connections/configure-new", "/management/role-management",
    "/management/user-groups", "/management/permissions", "/management/audit-logs",
    "/management/system-logs", "/management/power-automate", "/management/pending-approvals",
    "/platform/companies", "/management/rpa-workflows", "/resource_mapping", "/llm_mapping",
    "/api-connectors/rest-apis", "/api-connectors/graphql", "/api-connectors/webhooks",
    "/api-connectors/zapier", "/api-connectors/custom-workflows",
]

# Pages with a known problem. They still run: once the page is fixed the
# test reports XPASS, and the entry should be removed.
KNOWN_ISSUES = {
    "/build_warehouse": "GET /api/warehouse/tables returns HTTP 500 ('Metamind table metadata "
                        "not found for this user') for a user with no data sources, instead of "
                        "an empty list.",
}


# Pages that now forward to another page on purpose.
REDIRECTS = {"/api_mode": "/settings#gateway"}  # API Mode moved to Settings > Saarthi Gateway


@pytest.fixture(scope="module")
def token(browser, live_server):
    """Erin's login token, shared by every page check."""
    ctx = browser.new_context(base_url=live_server.url)
    t = login_token(ctx.new_page(), srv.ERIN)
    ctx.close()
    return t


@pytest.mark.parametrize("path", [
    pytest.param(p, marks=pytest.mark.xfail(reason=KNOWN_ISSUES[p], strict=False)) if p in KNOWN_ISSUES else p
    for p in PAGES
])
def test_page_loads_without_errors(page, token, path):
    page.goto("/")
    page.evaluate("t => localStorage.setItem('saarthi_token', t)", token)

    response = page.goto(path)
    page.wait_for_load_state("networkidle")

    assert response.status == 200
    want = REDIRECTS.get(path, path)
    assert page.url.endswith(want), f"redirected to {page.url}"
    assert page.title().endswith("Saarthi"), page.title()
    assert not page.js_errors, f"JavaScript errors on {path}: {page.js_errors}"
    assert not page.server_errors, f"Server errors on {path}: {page.server_errors}"


def test_login_page_loads(page):
    page.goto("/")
    page.wait_for_load_state("networkidle")
    assert page.locator("#email").is_visible()
    assert not page.js_errors


@pytest.mark.xfail(reason="saarthi_login.html shows <img src=\"saarthi-logo.png\">, a file the app "
                          "does not have (404), so the logo is a broken image.", strict=False)
def test_login_page_images_load(page, live_server):
    missing = []
    page.on("response", lambda r: missing.append(r.url) if r.status == 404 else None)
    page.goto("/")
    page.wait_for_load_state("networkidle")
    assert not missing, f"Not found: {missing}"


def test_signed_out_user_is_sent_to_login(page, live_server):
    page.goto("/index")
    page.wait_for_url(live_server.url + "/")
    assert page.locator("#email").is_visible()

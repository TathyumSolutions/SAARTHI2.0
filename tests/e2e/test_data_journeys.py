"""
Bringing data in and sharing it: uploading a spreadsheet, previewing it, and
an admin sharing it with one colleague through Resource Mapping - after
which that colleague, and nobody else, sees it on the Data Sources page.
"""
import uuid

from playwright.sync_api import expect

from tests.e2e import server as srv
from tests.e2e.conftest import login

CSV = b"branch,target_amount\nMumbai,500000\nPune,320000\nNagpur,150000\n"


def upload_spreadsheet(page, name, tmp_path):
    path = tmp_path / "branch_targets.csv"
    path.write_bytes(CSV)
    page.goto("/spreadsheets")
    page.locator("#connectionName").fill(name)
    page.locator("#excelFileInput").set_input_files(str(path))
    page.locator("#connectionDescription").fill("Yearly sales target for each branch")
    with page.expect_response(lambda r: r.url.endswith("/api/databases/excel")) as res:
        page.locator("#saveConnectionBtn").click()
    assert res.value.ok, res.value.text()
    row = page.locator("#connectionsTableBody tr", has_text=name)
    expect(row).to_be_visible()
    return row


def test_upload_spreadsheet_then_preview_it(page, tmp_path):
    login(page, srv.CAROL, "/spreadsheets")
    name = f"Branch Targets {uuid.uuid4().hex[:6]}"
    row = upload_spreadsheet(page, name, tmp_path)

    row.get_by_role("button", name="View").click()
    preview = page.locator("#previewModalBody")
    expect(preview).to_contain_text("Mumbai")
    expect(preview).to_contain_text("target_amount")
    assert not page.js_errors, page.js_errors
    assert not page.server_errors, page.server_errors


def data_source_names(page):
    page.goto("/data_sources")
    page.wait_for_load_state("networkidle")
    return page.locator(".ds-card-title").all_inner_texts()


def test_admin_shares_a_spreadsheet_with_one_colleague(page, other_page, tmp_path):
    name = f"Shared Targets {uuid.uuid4().hex[:6]}"
    login(page, srv.ALICE, "/spreadsheets")
    upload_spreadsheet(page, name, tmp_path)
    assert any(name in n for n in data_source_names(page)), "the owner sees their own upload"

    bob = other_page()
    login(bob, srv.BOB)
    assert not any(name in n for n in data_source_names(bob)), "not shared yet"

    # Alice grants Bob access on Resource Mapping.
    page.goto("/resource_mapping")
    page.locator("#userSearch").fill(srv.BOB)
    page.locator("#userList .rm-item", has_text=srv.BOB).locator(".user-checkbox").check()
    page.locator("#resourceSearch").fill(name)
    page.locator("#resourceList .rm-item", has_text=name).first.locator(".resource-checkbox").check()
    page.locator("#addPendingBtn").click()
    with page.expect_response(lambda r: r.url.endswith("/api/resource-mapping") and r.request.method == "POST") as res:
        page.locator("#saveMappingsBtn").click()
    assert res.value.ok, res.value.text()

    assert any(name in n for n in data_source_names(bob)), "Bob sees it once it is shared"

    carol = other_page()
    login(carol, srv.CAROL)
    assert not any(name in n for n in data_source_names(carol)), "Carol (another company) never sees it"

    for p in (page, bob, carol):
        assert not p.js_errors, p.js_errors

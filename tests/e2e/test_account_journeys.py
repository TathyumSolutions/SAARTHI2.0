"""
Signing in and out, signing up, verifying the email, and a company admin
approving a new colleague - through the real login and admin screens.
"""
import uuid

from playwright.sync_api import expect

from tests.e2e import server as srv
from tests.e2e.conftest import login


def sign_in(page, email, password=srv.PASSWORD):
    page.goto("/")
    page.locator("#email").fill(email)
    page.locator("#password").fill(password)
    page.locator("#submitBtn").click()


def sign_up(page, name, email, company_code=""):
    page.goto("/")
    page.locator("#tabSignup").click()
    page.locator("#name").fill(name)
    page.locator("#email").fill(email)
    page.locator("#password").fill(srv.PASSWORD)
    page.locator("#confirm_password").fill(srv.PASSWORD)
    if company_code:
        page.locator("#company_code").fill(company_code)
    # The "I agree" box stays locked until the terms have been opened.
    expect(page.locator("#agreeTerms")).to_be_disabled()
    page.get_by_text("Terms & Privacy Policy", exact=True).first.click()
    page.locator("#termsOverlay .terms-modal-footer button").click()
    page.locator("#agreeTermsLabel").click(position={"x": 8, "y": 8})
    expect(page.locator("#agreeTerms")).to_be_checked()
    page.locator("#submitBtn").click()


def verification_link(email):
    links = [link for to, _name, link in srv.OUTBOX if to == email]
    assert links, f"no verification email sent to {email}"
    return links[-1]


def test_sign_in_opens_the_chat_and_shows_the_user(page, live_server):
    sign_in(page, srv.ALICE)
    page.wait_for_url(live_server.url + "/index")
    page.locator("#avatarMenuBtn").click()
    expect(page.locator("#userDropdownName")).to_contain_text("Alice Admin")
    assert not page.js_errors, page.js_errors


def test_wrong_password_shows_an_error_and_stays_on_login(page, live_server):
    sign_in(page, srv.ALICE, "not-the-password")
    expect(page.locator("#formMessage")).to_be_visible()
    assert page.url == live_server.url + "/"
    assert page.evaluate("() => localStorage.getItem('saarthi_token')") is None


def test_sign_out_returns_to_login_and_locks_the_app(page, live_server):
    login(page, srv.ALICE)
    page.locator("#avatarMenuBtn").click()
    page.get_by_text("Log out").click()
    page.wait_for_url(live_server.url + "/")
    page.goto("/index")
    page.wait_for_url(live_server.url + "/")


def test_individual_sign_up_needs_email_verification(page, live_server):
    email = f"new-{uuid.uuid4().hex[:8]}@solo.test"
    sign_up(page, "New Person", email)
    expect(page.locator("#formMessage")).to_contain_text("verif", ignore_case=True)

    # Signing in before clicking the link is refused, with a resend link.
    sign_in(page, email)
    expect(page.locator("#formMessage")).to_contain_text("verify", ignore_case=True)
    expect(page.locator("#resendVerificationLink")).to_be_visible()

    # The link from the email verifies the account.
    page.goto(verification_link(email).replace("http://localhost", live_server.url))
    expect(page.locator("#statusTitle")).to_have_text("Email verified")

    sign_in(page, email)
    page.wait_for_url(live_server.url + "/index")


def test_company_admin_approves_a_new_colleague(page, other_page, live_server):
    email = f"emp-{uuid.uuid4().hex[:8]}@acme.test"
    sign_up(page, "New Employee", email, company_code=srv.COMPANY)
    expect(page.locator("#formMessage")).to_be_visible()
    page.goto(verification_link(email))
    expect(page.locator("#statusTitle")).to_have_text("Email verified")

    # Verified but not yet approved: still cannot sign in.
    sign_in(page, email)
    expect(page.locator("#formMessage")).to_contain_text("approv", ignore_case=True)

    # Alice (ACME admin) approves them on Pending Approvals, in her own browser.
    admin = other_page()
    login(admin, srv.ALICE, "/management/pending-approvals")
    row = admin.locator("tr", has_text=email)
    with admin.expect_response(lambda r: "/api/auth/approve/" in r.url) as res:
        row.locator(".approve-btn").click()
    assert res.value.ok, res.value.text()

    sign_in(page, email)
    page.wait_for_url(live_server.url + "/index")


def test_other_company_admin_does_not_see_the_request(page, live_server):
    email = f"emp-{uuid.uuid4().hex[:8]}@acme.test"
    sign_up(page, "Another Employee", email, company_code=srv.COMPANY)
    expect(page.locator("#formMessage")).to_be_visible()

    login(page, srv.CAROL, "/management/pending-approvals")
    page.wait_for_load_state("networkidle")
    assert page.get_by_text(email).count() == 0

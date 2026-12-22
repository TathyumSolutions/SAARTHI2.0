"""
Playwright fixtures for Saarthi's browser tests.

- `live_server`: one real Saarthi server for all browser tests
  (tests/e2e/server.py); its patches are undone before the unit tests run.
- `page`: a fresh browser tab per test. It records uncaught JavaScript
  errors (`page.js_errors`), console errors (`page.console_errors`), API
  responses with status 500+ (`page.server_errors`) and alert() texts
  (`page.dialogs`, accepted automatically), and saves a screenshot of the
  final screen to tests/e2e/artifacts/.
- `other_page()`: opens a second, separate browser (another person) with
  the same set-up, inside one test.
- Chart.js is served from a pinned copy (4.4.7, from the npm registry,
  cached in tests/e2e/.cache) instead of the CDN, so charts draw the same
  way everywhere, even without internet access. Google Fonts and the API
  docs viewer script are answered with an empty file.
"""
from __future__ import annotations

import io
import os
import re
import tarfile

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -r tests/e2e/requirements.txt")
from playwright.sync_api import sync_playwright  # noqa: E402

from tests.e2e import server as srv  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ARTIFACTS = os.path.join(HERE, "artifacts")
CACHE = os.path.join(HERE, ".cache")
CHART_JS_VERSION = "4.4.7"


def pytest_collection_modifyitems(config, items):
    for item in items:
        if str(item.fspath).startswith(HERE):
            item.add_marker(pytest.mark.e2e)


def pytest_configure(config):
    config.addinivalue_line("markers", "e2e: browser test (Playwright); deselect with -m 'not e2e'")


@pytest.fixture(scope="package")
def live_server():
    server = srv.LiveServer().start()
    yield server
    server.stop()


@pytest.fixture(scope="session")
def chart_js():
    """Chart.js UMD bundle bytes, or None to let the CDN request through."""
    path = os.path.join(CACHE, f"chart-{CHART_JS_VERSION}.umd.js")
    if not os.path.exists(path):
        try:
            import requests
            url = f"https://registry.npmjs.org/chart.js/-/chart.js-{CHART_JS_VERSION}.tgz"
            tgz = requests.get(url, timeout=30)
            tgz.raise_for_status()
            with tarfile.open(fileobj=io.BytesIO(tgz.content)) as tf:
                data = tf.extractfile("package/dist/chart.umd.js").read()
            os.makedirs(CACHE, exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
        except Exception as exc:  # pragma: no cover - offline fallback
            print(f"[e2e] Could not fetch Chart.js {CHART_JS_VERSION} ({exc}); using the CDN")
            return None
    with open(path, "rb") as fh:
        return fh.read()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _open_page(browser, live_server, chart_js):
    """A new browser (context) and tab with the CDN handling and recorders."""
    context = browser.new_context(base_url=live_server.url, viewport={"width": 1440, "height": 900},
                                  accept_downloads=True)
    if chart_js is not None:
        context.route(re.compile(r"https://cdn\.jsdelivr\.net/npm/chart\.js.*"),
                      lambda route: route.fulfill(body=chart_js, content_type="application/javascript"))
    context.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"),
                  lambda route: route.fulfill(body="", content_type="text/css"))
    context.route(re.compile(r"https://unpkg\.com/.*"),
                  lambda route: route.fulfill(body="", content_type="application/javascript"))

    pg = context.new_page()
    pg.set_default_timeout(15_000)
    pg.js_errors, pg.console_errors, pg.server_errors, pg.dialogs = [], [], [], []
    pg.on("pageerror", lambda exc: pg.js_errors.append(str(exc)))
    pg.on("console", lambda msg: pg.console_errors.append(msg.text) if msg.type == "error" else None)
    pg.on("response", lambda r: pg.server_errors.append(f"{r.status} {r.request.method} {r.url}")
          if r.status >= 500 and r.url.startswith(live_server.url) else None)

    def _dialog(d):
        pg.dialogs.append(d.message)
        d.accept()
    pg.on("dialog", _dialog)
    return pg


def _screenshot(pg, name):
    os.makedirs(ARTIFACTS, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:120]
    try:
        pg.screenshot(path=os.path.join(ARTIFACTS, f"{name}.png"), full_page=False)
    except Exception:
        pass


@pytest.fixture
def page(browser, live_server, chart_js, request):
    pg = _open_page(browser, live_server, chart_js)
    yield pg
    _screenshot(pg, request.node.name)
    pg.context.close()


@pytest.fixture
def other_page(browser, live_server, chart_js, request):
    """Opens a second, separate browser (another person) during a test:
    `admin = other_page()`. Each is screenshotted and closed at the end."""
    opened = []

    def _open():
        pg = _open_page(browser, live_server, chart_js)
        opened.append(pg)
        return pg
    yield _open
    for i, pg in enumerate(opened, 1):
        _screenshot(pg, f"{request.node.name}_other{i}")
        pg.context.close()


def login_token(page, email, password=srv.PASSWORD):
    res = page.request.post("/api/auth/login", data={"email": email, "password": password})
    assert res.ok, res.text()
    return res.json()["access_token"]


def login(page, email, path="/index"):
    """Signs `email` in without the form (the login form has its own test)
    and opens `path`."""
    token = login_token(page, email)
    page.goto("/")
    page.evaluate("t => { localStorage.setItem('saarthi_token', t); localStorage.removeItem('saarthi_chat_history'); }",
                  token)
    page.goto(path)
    return token


@pytest.fixture
def as_alice(page):
    login(page, srv.ALICE)
    return page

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
- Chart.js and ECharts are served from pinned copies (CDN_LIBS, from the npm
  registry, cached in tests/e2e/.cache) instead of the CDN, so charts draw the same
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
# Chart libraries the pages load from cdn.jsdelivr.net, served from the npm
# registry instead (same files), so the tests work where the CDN is blocked.
# (URL pattern, npm package, version, file inside the package)
CDN_LIBS = [
    (r"https://cdn\.jsdelivr\.net/npm/chart\.js.*", "chart.js", "4.4.7", "package/dist/chart.umd.js"),
    (r"https://cdn\.jsdelivr\.net/npm/echarts@.*", "echarts", "5.5.1", "package/dist/echarts.min.js"),
]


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


def _npm_file(package, version, member):
    """A file from an npm package, cached in tests/e2e/.cache; None if offline."""
    path = os.path.join(CACHE, f"{package}-{version}-{os.path.basename(member)}")
    if not os.path.exists(path):
        try:
            import requests
            url = f"https://registry.npmjs.org/{package}/-/{package.split('/')[-1]}-{version}.tgz"
            tgz = requests.get(url, timeout=60)
            tgz.raise_for_status()
            with tarfile.open(fileobj=io.BytesIO(tgz.content)) as tf:
                data = tf.extractfile(member).read()
            os.makedirs(CACHE, exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
        except Exception as exc:  # pragma: no cover - offline fallback
            print(f"[e2e] Could not fetch {package} {version} ({exc}); using the CDN")
            return None
    with open(path, "rb") as fh:
        return fh.read()


@pytest.fixture(scope="session")
def cdn_libs():
    """[(compiled URL pattern, file bytes)] for every library that could be fetched."""
    out = []
    for pattern, package, version, member in CDN_LIBS:
        data = _npm_file(package, version, member)
        if data is not None:
            out.append((re.compile(pattern), data))
    return out


# Package scope, not session: Playwright's sync API keeps an asyncio loop
# running while it is open, which breaks later tests that call asyncio.run()
# (tests/test_gateway.py) when the whole suite runs in one go.
@pytest.fixture(scope="package")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _serve_js(data):
    # A one-argument handler: Playwright passes the request as a second
    # argument to handlers that take two, which would replace `data`.
    return lambda route: route.fulfill(body=data, content_type="application/javascript")


def _open_page(browser, live_server, cdn_libs):
    """A new browser (context) and tab with the CDN handling and recorders."""
    context = browser.new_context(base_url=live_server.url, viewport={"width": 1440, "height": 900},
                                  accept_downloads=True)
    for pattern, data in cdn_libs:
        context.route(pattern, _serve_js(data))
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
def page(browser, live_server, cdn_libs, request):
    pg = _open_page(browser, live_server, cdn_libs)
    yield pg
    _screenshot(pg, request.node.name)
    pg.context.close()


@pytest.fixture
def other_page(browser, live_server, cdn_libs, request):
    """Opens a second, separate browser (another person) during a test:
    `admin = other_page()`. Each is screenshotted and closed at the end."""
    opened = []

    def _open():
        pg = _open_page(browser, live_server, cdn_libs)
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

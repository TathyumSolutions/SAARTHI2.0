# Browser tests (Playwright)

These tests open Saarthi in a real Chromium browser and click through it the
way a person does: sign in, ask a question, read the chart, download the
Excel file, like an answer, upload a spreadsheet, share it, and set up an alert.

They need **no PostgreSQL, Redis, Qdrant, Ollama or AI key**. A real Saarthi
server is started inside the test run (`server.py`) with:

| Real service | In the tests |
|---|---|
| PostgreSQL | SQLite files in a temp folder |
| AI router (OpenAI / Ollama) | `fake_smart_response`: fixed answers for a few known questions |
| Email | kept in `server.OUTBOX` (the sign-up test follows the link from it) |
| Rate limits | off |
| Chart libraries on cdn.jsdelivr.net (Chart.js 4.4.7, ECharts 5.5.1) | pinned copies from the npm registry, cached in `.cache/` |

So these tests check **the screens and the flows**, not answer quality.

## Run them

Use Python 3.11, as the Dockerfile and CI do (the pinned pyarrow does not build on 3.13).

```bash
pip install -r requirements.txt -r tests/e2e/requirements.txt
```

```bash
python -m playwright install chromium
```

```bash
pytest tests/e2e
```

Only the unit tests:

```bash
pytest tests -m "not e2e"
```

A screenshot of the last screen of every test is saved in
`tests/e2e/artifacts/` (not committed). Open them to see what was tested, or
why a test failed.

To click around the same test server yourself:

```bash
python -m tests.e2e.server
```

It prints the address. Sign in as `alice@acme.test` / `Passw0rd!`.

## Test users (seeded by `server.py`)

| User | Company | Role | Notes |
|---|---|---|---|
| alice@acme.test | ACME | admin | |
| bob@acme.test | ACME | user | |
| carol@solo.test | none | admin | another tenant |
| dave@solo.test | none | admin | has not picked a model yet |
| erin@solo.test | none | admin | used only by the page checks; never has data |

Password for all: `Passw0rd!`. Each user has a "Test Model" configuration.

## What is covered

| File | Journeys |
|---|---|
| `test_pages_smoke.py` | All 63 pages open for a signed-in admin with no JavaScript errors and no HTTP 500 from their API calls; login page; signed-out users are sent to login |
| `test_account_journeys.py` | Sign in, wrong password, sign out; sign up, verify email from the link, then sign in; company sign-up waits for admin approval; another company's admin cannot see the request |
| `test_chat_journeys.py` | Chat bar model (saved, and picked by a new user); answer + insight + chart (top 5, Chart.js or ECharts) + Excel download of all rows; single-figure card + SQL; Like saved against the query; Dislike asks for and saves remarks; conversation in Recents reopens; question shows in Query Logs |
| `test_data_journeys.py` | Upload a CSV on Spreadsheets and preview it; admin shares it with one colleague in Resource Mapping, who then sees it on Data Sources while a user from another company does not |
| `test_alert_journey.py` | Create an alert from a new question, with a suggested rule and amount; it appears on the Alerts list |
| `test_subscription_and_theme.py` | Create a weekly subscription from a new question (no rule, skip if empty); Light theme kept on every page and the sign-in page |

## Known problems the tests found

Marked `xfail`: they still run, and report `XPASS` once fixed (then remove the mark).

- **Warehouse Builder page:** `GET /api/warehouse/tables` returns HTTP 500 for a user with no data sources, instead of an empty list.
- **Login page:** `<img src="saarthi-logo.png">` points at a file that does not exist, so the logo is broken.

## Adding a test

1. Use the `page` fixture. `login(page, srv.ALICE, "/some_page")` signs in without the form.
2. For a second person in the same test, use `other = other_page()`.
3. To give the fake AI a new question, add a branch to `fake_smart_response` in `server.py`.
4. End with `assert not page.js_errors` and `assert not page.server_errors` where it makes sense.

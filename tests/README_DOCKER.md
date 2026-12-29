# Run the tests in Docker

Everything runs inside Docker: Python, the browser (Chromium), PostgreSQL, Redis and
Qdrant. Nothing to install on your PC except Docker Desktop. Your repository
folder is mounted into the container, so the tests use your current code and
the results land in your folder.

Run these in the repository folder.

**1. Build the test image** (first time, and after `requirements.txt` changes):

```bash
docker compose build tests
```

**2. Run all tests** (writes `test-results.xml`):

```bash
docker compose run --rm tests
```

**3. Write the results into the workbook** (`docs/Saarthi_Feature_Test_Coverage.xlsx`, close it in Excel first):

```bash
docker compose run --rm tests python scripts/coverage_workbook/record_results.py --junit test-results.xml
```

**Run only the cases you picked** (Run in this cycle = Y), or pick by feature:

```bash
docker compose run --rm tests python scripts/coverage_workbook/run_cycle.py
```

```bash
docker compose run --rm tests python scripts/coverage_workbook/run_cycle.py --select F43,F62
```

**One test file or one test:**

```bash
docker compose run --rm tests python -m pytest tests/test_auth.py -v
```

## What the container uses

| Needed by | Comes from |
|---|---|
| AI tests (`tests/llm`) | `OPENAI_API_KEY` (or `SAARTHI_TEST_MODEL` + its key) in `.env` |
| The PostgreSQL test | the `db` service (started for you) |
| Question-bank cases | the `web` service: start it first with `docker compose up -d web`, with the demo databases loaded and connected (`tests/eval/README.md`) |
| Everything else | nothing: a temporary SQLite database, a fake AI and a local test mail server |

`docker compose up` does not start the `tests` service; it only runs when
you ask for it.

# Coverage workbook

`docs/Saarthi_Feature_Test_Coverage.xlsx` has two sheets:

- **README**: result counts and how to use the workbook.
- **Test Cases**: one row per test case, with the one test that checks it,
  the code that test runs, and the result of the last run.

Features, bugs found, the plan and the question bank are in
`docs/TESTING_NOTES.md`. To run everything in Docker, see `tests/README_DOCKER.md`.

## Columns of Test Cases

| Column | Who fills it | Meaning |
|---|---|---|
| Test case, Feature, Scenario, Steps, Expected result, Type, Priority | build.py | what is checked |
| Automated? | build.py | `Yes` (pytest, no AI key needed), `Yes - needs AI model`, `No - by hand` |
| Test | build.py | exactly one test: `tests/file.py::test_name`, `eval:<question ids>`, or `manual:<why>` |
| Code tested | build.py | app files and functions this test runs that most other tests do not (from `code_map.json`) |
| Run in this cycle | you | `Y` = run it in the next cycle, `N` = skip it (default) |
| Status | the run | `P` passed, `F` failed, `C` cannot test |
| Run date, Details | the run | when; why it failed or could not run; browser tests link their screenshot |

To trace a case to the code: open the file in **Test** and search for the
test name; **Code tested** says which app functions it exercises.

## Run the cases marked Y

1. Set **Run in this cycle** to `Y` on the cases to run. Save and close the workbook.
2. Run:

   ```bash
   python scripts/coverage_workbook/run_cycle.py
   ```

Each `Y` row gets a **Status** (`P`, `F` or `C`), a Run date and Details.
**Run in this cycle** stays `Y` until you set it back to `N`.

```bash
python scripts/coverage_workbook/run_cycle.py --select F43,F62,TC-F02-04   # set these to Y, then run
```
```bash
python scripts/coverage_workbook/run_cycle.py --dry-run                     # list what would run
```

## Record every row after a full run

```bash
python -m pytest tests --junitxml=test-results.xml
```
```bash
python scripts/coverage_workbook/record_results.py --junit test-results.xml
```

Add `--eval latest` to include a question-bank run (`tests/eval/README.md`),
and `--keep-screenshots docs/test_screenshots` to copy the browser
screenshots into the repository so the links work for everyone.

## What each kind of test needs

| Test | Needs |
|---|---|
| `tests/...` (Unit, API, Security) | nothing; database cases use PostgreSQL from `TEST_POSTGRES_URL` or `DATABASE_URL`, document cases use Qdrant at `QDRANT_URL` (default `localhost:6333`) |
| `tests/e2e/...` (Browser) | `pip install -r tests/e2e/requirements.txt` and `python -m playwright install chromium` |
| `tests/llm/...` (AI) | `OPENAI_API_KEY` in `.env` (gpt-4o-mini is used), or `SAARTHI_TEST_MODEL` and its key |
| `eval:...` (question bank) | Saarthi running with the demo sources, plus `EVAL_EMAIL`, `EVAL_PASSWORD` in `.env` |
| `manual:...` | nothing runs: the row is `C` with the reason; check it by hand |

If the workbook is open in Excel the save fails: close it and run again.

## Rebuild

```bash
python scripts/coverage_workbook/build.py
```

Edit cases in `testcases.py` and the test behind each in `test_links.py`.
A rebuild keeps **Run in this cycle**, **Status**, **Run date** and **Details**.
To refresh **Code tested**:

```bash
python -m pytest tests --cov=app --cov-context=test --cov-report=
```
```bash
python scripts/coverage_workbook/code_map.py
```

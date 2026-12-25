# Coverage workbook

`docs/Saarthi_Feature_Test_Coverage.xlsx`: features, tests, bugs, question bank,
and the **Test Cases** sheet with a **Result** for every case.

## Record PASS / FAIL after a test run

```bash
pip install -r requirements.txt
python -m pytest tests --junitxml=test-results.xml
python scripts/coverage_workbook/record_results.py --junit test-results.xml
```

To check answers to the question bank with a real model as well, run the
evaluation first (see `tests/eval/README.md`), then add `--eval latest`:

```bash
python scripts/coverage_workbook/record_results.py --junit test-results.xml --eval latest
```

What it writes:

| Column (Test Cases) | Meaning |
|---|---|
| Result | `PASS`, `FAIL`, `PARTIAL`/`ERROR` (question answers), `SKIPPED`, `Not run - needs AI run`, `Not run - check by hand` |
| Run date | when the result was recorded |
| Details | failing tests and their error, or what an answer missed |

- Filter **Result = FAIL** to see what to fix. The Summary sheet's
  **LAST TEST RUN** block counts each result.
- For `Not run - check by hand` cases, test by hand and pick PASS or FAIL
  from the list in the cell. A later run keeps what you entered unless an
  automated test now covers that case.
- The script prints every FAIL with its details at the end of the run.

## Rebuild the workbook

```bash
python scripts/coverage_workbook/build.py
```

It reads the question banks in `docs/`. A rebuild clears the Result columns,
so run `record_results.py` again afterwards.

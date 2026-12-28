# Coverage workbook

`docs/Saarthi_Feature_Test_Coverage.xlsx`: features, tests, bugs, question bank,
and the **Test Cases** sheet with a **Result** for every case.

To run everything inside Docker instead of on your PC, see `tests/README_DOCKER.md`.

## Pick the cases to run this cycle (Y → P / F / C)

The **Test Cases** sheet has a column **Run in this cycle** (column L).
Every case starts as `N`.

1. Set `Y` on the cases you want to run (filter by Feature, Type or
   Priority first). Save and close the workbook.
2. Run:

   ```bash
   python scripts/coverage_workbook/run_cycle.py
   ```

3. Each `Y` becomes:

   | Mark | Meaning | Details column says |
   |---|---|---|
   | `P` | passed | how many tests passed |
   | `F` | failed | which test failed and its error, or what an answer missed |
   | `C` | cannot test | why: no automated test yet, no AI model or key in `.env`, Saarthi not running, test not found |

   Result, Run date and Details are filled in too. The Summary sheet counts
   Y / P / F / C / N under **THIS TEST CYCLE**. Rows marked `N`, `P`, `F` or
   `C` are left alone, so next cycle you pick again (set `F` back to `Y` after
   a fix, or use `--also F`).

What a case runs comes from its **Existing test / where** column:

| Where | Runs | Needs |
|---|---|---|
| `tests/...py`, `file::test`, a folder | pytest | nothing |
| `tests/e2e/...` | browser tests (Playwright) | `pip install -r tests/e2e/requirements.txt` and `python -m playwright install chromium` |
| `tests/llm/...` | tests that call a real AI model | `SAARTHI_TEST_MODEL` and its key in `.env` |
| `eval:all`, `eval:category=4`, `eval:LEN-S1,MFG-S1`, and every `TC-LEN-`/`TC-MFG-`/`TC-LQ-` case | question-bank questions asked to Saarthi, scored against reference answers | Saarthi running with the demo sources, plus `EVAL_EMAIL`, `EVAL_PASSWORD` and a model in `.env` (`tests/eval/README.md`) |
| `-` | nothing: the case is `C`. Check it by hand and type `P` or `F` | - |

A case that has several parts is `P` only if every part passes. If one part
could not run, it is `C`.

The `.env` settings are listed at the end of `.env.example`.

Handy options:

```bash
python scripts/coverage_workbook/run_cycle.py --select F43,F62,TC-F02-04   # set these to Y, then run
```
```bash
python scripts/coverage_workbook/run_cycle.py --also F                      # re-run last cycle's failures too
```
```bash
python scripts/coverage_workbook/run_cycle.py --dry-run                     # list what would run
```

If the workbook is open in Excel, the save fails: close it and run again.
The results are also saved to `tests/cycle_reports/<date-time>/cycle_results.csv`.
The command exits with code 1 when any case is `F`.

## Record PASS / FAIL after a full test run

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

It reads the question banks in `docs/`. A rebuild keeps **Run in this
cycle** and the Result, Run date and Details of every case.

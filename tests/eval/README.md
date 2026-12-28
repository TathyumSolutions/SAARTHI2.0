# Question-bank evaluation

Measures how often Saarthi answers the questions in `docs/` correctly:

| Catalogue | Source | Questions |
|---|---|---|
| `catalogue/lending.yaml` | `docs/NBFC Lending Question Bank.docx` | 15 bank questions, 3 API questions, 7 should-refuse |
| `catalogue/manufacturing.yaml` | `docs/Manufacturing Question Bank (2).docx` | 15 bank questions, 3 API questions, 5 should-refuse |
| `catalogue/loan_questions.yaml` | `docs/LoanQestions.txt` | 15 graded questions |

Each question has its **reference SQL** (written from the bank's "Expected
logic"), the **sources** a correct answer must use, the **facts** from the
policy documents and rating/commission cards it must state, and the
**caveats** a careful answer adds. `expected/*.json` holds the result of every
reference query on the seeded demo data. The generators use a fixed random
seed, so these results come out identical on every fresh load, and they are
committed.

There are three parts:

- **`build_expected.py`** runs the reference SQL against the demo databases.
  You need it only after a catalogue or generator change.
- **`run_eval.py`** asks a running Saarthi every question through
  `/api/chat/message`, scores the answers and writes a report.
- **`test_eval_harness.py`** runs in the normal test suite with no database or
  model. It checks the catalogue is complete, that `expected/` matches it, and
  that the scorer passes a correct answer and fails wrong ones.

## Running an evaluation

### 1. Load the demo data

```bash
python demo_lending/db_lending.py --db-url postgresql://USER:PASS@HOST:5432/postgres
```

```bash
python demo_manufacturing/db_manufacturing.py --db-url postgresql://USER:PASS@HOST:5432/postgres
```

Replace `USER`, `PASS` and `HOST` with your PostgreSQL login. For a local
install that is usually:

```bash
python demo_lending/db_lending.py --db-url postgresql://postgres:YOUR_PASSWORD@localhost:5432/postgres
```

Keep the default size (`--scale full`): the expected answers were built at
that size, so a smaller load makes the checks fail.

Each takes about 3 minutes and writes about 1.8 GB and 1.2 GB.

### 2. Give one Saarthi account all three source types (in the UI)

1. **Database Connections:** add `lending_demo_db` and `manufacturing_demo_db`
   (PostgreSQL), then process both.
2. **Spreadsheets:** upload `demo_lending/output/excel/03_agent_commission_slabs.xlsx`
   and `demo_manufacturing/output/excel/03_vendor_rating_card.xlsx`.
3. **Unstructured data:** upload
   `demo_lending/output/guidelines/npa_provisioning_norms.docx` and
   `demo_manufacturing/output/guidelines/vendor_management_policy.docx`, then
   process them.
4. **API connectors** (only for the API questions): register the World Bank
   and OSRM APIs from the banks. The API track currently fails on every call
   (see the Bugs sheet in `docs/Saarthi_Feature_Test_Coverage.xlsx`), so
   expect these to show as ERROR until that is fixed.

Save a model in the model menu. Its name is what you pass as `--model`.

### 3. Run

```bash
export EVAL_PASSWORD='...'
```

```bash
python -m tests.eval.run_eval --base-url http://localhost:5000 --email you@company.com --model gpt-4o-mini
```

Useful options:

- `--catalogue lending` or `--category "1 Simple"` or `--only LEN-S1,MFG-M1`
  asks a subset.
- `--fail-under 0.6` exits with code 1 below a 60% pass rate (for CI or
  nightly runs).
- `--rescore tests/eval/reports/<run>/responses.jsonl` scores saved answers
  again after a catalogue change, without asking Saarthi.

The chat API allows 20 questions a minute, so the runner waits 3.5 s between
questions. A full run of 61 questions takes about 5 minutes plus answer time.

Reports go to `tests/eval/reports/<date>-<model>/`, which is not committed:

- `report.md`: verdicts by bank and category, then one line per question
  with what was missed
- `results.csv`: the same, one row per question
- `responses.jsonl`: Saarthi's raw answers, kept for `--rescore`

## How an answer is scored

| Check | Passes when |
|---|---|
| Route | every source type in `expect_sources` appears in the answer's sources |
| Numbers | at least 90% of the reference numbers (`keys` columns, zeros left out) appear in the answer text or table |
| Text | at least 90% of the reference names and codes (`text_keys`) appear |
| Facts | every `facts` rule matches the answer |
| Refusal | for should-refuse questions: the answer says the data is missing and returns no table |

Numbers match allowing for how they are written: "₹3,559.04 Cr",
"35,59,03,57,000", "35.6 lakh", "76.9%" or a fraction 0.7692. A written
number matches within its own rounding, and table values match to
2-decimal rounding.

The **score** is the average of the content checks (numbers, text, facts and
refusal). The verdicts are:

- **PASS**: every check passes, route included.
- **PARTIAL**: the score is 50% or more, or the only miss is numbers on a
  question marked `definition_dependent` (an ambiguous question such as
  "collection efficiency", where another stated definition can be right).
- **FAIL**: anything else.
- **ERROR**: Saarthi returned no answer.
- **SKIPPED**: the bank has no expected answer yet (Lending F2 PIN code and
  Manufacturing F1 exchange rate: their responses were never captured).

Caveats (for example "the card is undated" or "the snapshot is stale") are
listed in the report but not scored, because they can be worded too many
ways to check reliably. Read them in `report.md`.

## Choices made while writing the catalogue

- **`:as_of` is fixed** to the day each generator treats as today: 2026-08-22
  for Lending and 2026-08-25 for Manufacturing. Every question is sent with
  "Answer as of <date>: treat <date> as today", because Saarthi would
  otherwise read "last quarter" from the real date.
- **Placeholders** use real rows:
  - Lending: loan `LN000000142` (agent-sourced, Sub-Standard), agent
    `AGT000731` and branch `BR0082`.
  - Manufacturing: supplier `SUP000353` (rated 2.4) and plant `PLT0043`.
- **Should-refuse questions** are written from each bank's "What the sources
  cannot answer" list.
- **Manufacturing C2** is garbled in the .docx after "ordered again", so the
  end of the question is rebuilt from its expected logic
  (`question_reconstructed: true`).
- **The two F3 questions** are shortened, because the bank's text runs past
  the table cell.
- **Each question's `notes`** record findings in the data that a correct answer
  has to deal with. For example:
  - `provisioning_pct` is stored as a fraction in a 2-decimal column, so the
    0.4% Standard rate shows as 0.00.
  - Payables do not follow the commission card.
  - Shipment invoices include freight.
  - Only 4 agents (Lending M3) and 9 suppliers (Manufacturing M1) meet the
    "at least N" filters.

## Changing the catalogue

Each question lists these fields:

- `id` and `category`.
- `question`, which may use `:as_of` and the question's own `params`.
- `expect_sources`.
- `reference`, a list of queries. Each has:
  - `name` and `sql` (psycopg2 `%(param)s` style), plus an optional
    `sql_tail` appended to it, so several queries can share one WITH block
    through a YAML anchor.
  - `keys` (numeric columns that must appear) and `text_keys`.
  - `role`: `primary` (the default; all are averaged), `alternative` (another
    valid presentation, counted if it scores better) or `info` (kept, not
    scored).
  - `definition_dependent`.
- `facts`, `caveats`: `any_of`, `all_of` or `none_of` regex lists.
- `expect_refusal`, `scorable: false`, `notes`.

After editing, rebuild and check:

```bash
python -m tests.eval.build_expected --db-url postgresql://USER:PASS@HOST:5432/postgres --only LEN-M2 --show
```

```bash
python -m pytest tests/eval
```

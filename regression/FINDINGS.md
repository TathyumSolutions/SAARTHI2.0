# Findings from the question-bank evaluation

Run on 2026-11-27 against `lending_demo_db` and `manufacturing_demo_db`
(`--scale small`), 45 questions with reference SQL.

## Fixed

### 1. Inferred join relations were almost all wrong
`app/services/automated_metamind.py`, `_infer_db_relations`

On `main` the inference offered QuerySense 39 (lending) and 56
(manufacturing) "relations". Both schemas declare every real foreign
key, so none was needed, and nearly all were harmful:

- Sibling foreign keys: `agents.branch_id ~ loans.branch_id`. Both point
  at `branches`, so this join pairs every agent with every loan of a
  branch. It is the wrong path for the questions that need "loans by
  agent" (TXT-M4, TXT-C4, T1, A1-A3), which goes through
  `loan_applications`. `purchase_orders.plant_id ~ shipments.plant_id`
  likewise invents the supplier-to-shipment link the question bank says
  does not exist.
- Plain attributes that share a name: `order_date`, `unit_price`,
  `category`, `mobile`, `email`, `gstin`, `is_active`, `city`.
- `paid_date` accepted as a key because "pa**id**" contains "id".

Now one side must be a key (PK, UNIQUE, or profiled unique with an
id-like name); sibling FKs are rejected; key names match on whole tokens.
Undeclared FKs to a key, SAP-style names and unannotated schemas still
work (`tests/test_infer_db_relations.py`).
Stage check `relations`: 95 suspect relations -> 0.

### 2. Local models were shown the wrong tables
`app/services/databridge_services/agents/query_sense_agent.py`, `_relevant_tables`

For Ollama models QuerySense sends only 6 tables. On `main`, 8 of 45
questions lost a table the answer needs:

- "rejection rate" never reached `production_log.rejected_qty`, and
  "logged" never reached `production_log` (no stemming).
- "POs" was dropped (words under 3 letters were ignored).
- One point per matching column let tables with many generic hits
  (`status`, `amount`, `branch_id`) push out `branches`, the only table
  with `region`.
- The bridge table (`loans` between `repayment_schedule` and
  `branches`) was only added if slots were left.

Now: a shared stem function, capitalised acronyms, IDF-weighted column
words, FK role words ("requester" -> employees), and bridge tables taken
with the table they connect (`tests/test_query_sense_table_relevance.py`).
Stage check `trim`: 8 failures -> 4. The remaining four need meaning
rather than words ("money" -> `transactions_ledger`, "volume slab" ->
`loans`) or a 7th table where the limit is 6 (`OLLAMA_SCHEMA_MAX_TABLES`).

### 3. A failed LLM call was reported as "LLM returned empty response"
`app/services/databridge_services/agents/sql_generator_agent.py`

A missing API key or a refused call surfaced as an empty response. The
error now carries the exception, e.g. "the LLM call raised
ValidationError: 1 validation error for ChatAnthropic".

## Not run here

The `--pipeline` run (questions answered by the LLM) needs a model. This
environment has no Ollama host and no LLM API key, so no LLM answers
were graded. The pipeline plumbing was verified up to the LLM call.
Run `python -m regression.run_regression --pipeline` with a model
configured (see README) to grade the answers and get the next round of fixes.

## Data notes worth knowing before reading results

See README, "Data facts the reference SQL relies on". In short:
- Commission payables are not tied to the sourcing agent, so per-agent
  commission totals (TXT-C4) reflect the generator, not real attribution.
- `loans.current_dpd` is the trailing unpaid streak; the question bank's
  C3 rule (oldest unpaid installment) therefore flags 1,060 loans by design.

# Whole-app run (`--app`), 2026-11-30

Every question asked through the chat router with the demo database,
Excel cards, policy documents and API connectors loaded, model
`api://gpt-4o`. Questions in the rewritten wording
(`regression/rewrites/`); the full list with correct answers and results
is `docs/Saarthi_Question_Bank_Tested.md`.

| Domain | Pass | Partial | Fail | After router fixes (pass / partial / fail) |
|---|---|---|---|---|
| Lending (36) | 13 | 8 | 15 | 14 / 9 / 13 |
| Manufacturing (21) | 8 | 2 | 11 | 9 / 4 / 8 |

## Fixed

- `api_services.ask_dynamic_model_with_tools` did not accept the
  `feedback_context` and `hint_tool_name` arguments the router passes, so
  every external-API question raised `TypeError`.

## Fixed after this run (router)

- Router schema rendered compactly (`router_schema_compact.py`), budget
  12000: the whole 16-table schema plus spreadsheets and documents now
  fits; before, 2 tables x 3 columns per source.
- Static-data hints shared between database and spreadsheet, ranked by
  table relevance, at most 2 per table.
- Prompt rule: company data (named spreadsheets/documents, listed tables,
  codes) never goes to general knowledge.
- Greeting shortcut matched substrings: "hey " in "do they agree?" sent T3
  and lending A3 to the GENERAL track. Whole words only now.

Result: manufacturing A3 (your plant question) and T3 now pass; A1, A2,
M2, M3 moved to partial.

## Open (not fixed - app behaviour)

1. **(Fixed - see above.) Router sees almost none of the database.** `ROUTER_CONTEXT_TOKEN_BUDGET`
   (6000) only fits at 2 tables x 3 columns per source, while spreadsheet
   column names (`plant_code`, `rating_band`) match question words. Mixed
   questions go to the spreadsheet: A3 answered "15 suppliers" (correct 5)
   from a spreadsheet that holds no supplier list. Raising the budget to
   24000 (`REGRESSION_ROUTER_BUDGET`, test-only) helped a little
   (lending pass+partial 18 -> 21) but is not the whole fix.
2. **(Fixed - see above.) Router answers from general knowledge** with sources loaded: T3
   (manufacturing), A3 (lending), and any question worded like an
   instruction ("count each customer once...") - it replies with steps.
3. **SQL generator, simple mistakes:** grouped column left out of SELECT
   (TXT-S1 region); integer division gives 0 rates (M2); share computed
   after filtering (TXT-M2, 900 %); non-existent `loans.agent_id`
   (TXT-M4); conditional count turned into a WHERE filter (M3).
4. **Spreadsheet track invents figures** when the sheet lacks the data (A3).
5. **API answers are bare** ("92.74" with no unit, F1 manufacturing).
6. **Refusals:** R2/R3 get SQL answers instead of "the data cannot say".
7. **Run-to-run variance:** the same question can pass in one run and
   fail in the next (M1).

Spreadsheet vs database mismatch in the demo data: plant master XLSX names
PLT0001 "Nagpur Assembly Plant 1", the database "Mumbai Electronics
Assembly Plant 1".

Lending F2 (and one F1 run) failed on network timeouts in the test sandbox,
not in the app. Lending F1 answered 8.567 % for 2022 (correct; graded
PARTIAL only because the text check looks for "8.57").

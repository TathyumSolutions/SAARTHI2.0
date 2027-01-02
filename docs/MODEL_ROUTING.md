# Model Routing

Governance > Model Routing (admins only). Settings belong to one company, or to one individual account.

## What it does

- **Approved models**: data is only sent to models on this list, with routing on or off. The first time an organisation makes a model call, the list is filled with the models it already uses. Models an admin configures are approved automatically; models an employee configures wait for an admin.
- **Fixed rules**: each step runs on a chosen primary model.
- **Automatic**: picks among approved models that pass the step's minimum accuracy, by accuracy, cost, speed or a balance of the three. A model needs at least 10 counted test results for a step. If nothing qualifies, the fixed primary is used and the page shows a warning.
- **Scope**: overall, with optional overrides per step.
- **If the model fails**: stop with a clear message (default), or try the backup once. A backup is only used for timeouts, rate limits, outages and retired models, never for a bad key or bad request. Optional steps (simplifier, insights, narration) are skipped rather than stopping the answer.

When routing is on it replaces the chat bar and Model Selection choice for everyone in the organisation. When it is off, model selection works as before.

Query Validator, Data Visualizer and Error Diagnosis make no model calls, so they are not listed.

## Accuracy tests

A test question has either an expected answer (one value per line) or reference SQL: a SELECT that produces the correct answer from the user's connected PostgreSQL database, run read-only. With reference SQL the answer must have the same rows, in any order; extra columns are fine.

`demo_lending/test_questions.csv` and `demo_manufacturing/test_questions.csv` hold 25 questions each for the demo databases. Import one on the page while that database is your connection.

## Where it lives

| File | Purpose |
|---|---|
| `app/services/model_routing_service.py` | Settings, ranking, the decision |
| `app/services/model_routing_runtime.py` | Approval check, backup, logging, on every call |
| `app/services/model_routing_tests.py` | Known-answer tests |
| `app/routes/model_routing_routes.py` | Admin API |
| `app/templates/model_routing.html` | Page |

New model calls must use `tracked_invoke()` (cloud) or `ollama_post()` (local). `test_no_model_call_bypasses_the_two_doors` fails otherwise.

New tables and columns are created at startup by the existing bootstrap.

## How it fits with the other model settings

- **Guardrails** run inside both doors. Cloud models get placeholders for personal data only when Security Guardrails is in Enforce mode; local Ollama models get the real values.
- **Automatic cloud fallback** (`ollama_fallback.py`): with routing off, a failed local model is still answered by the chat bar's cloud model, but only if that model is approved. With routing on, the page's "If the model fails" setting decides.
- **Evaluators** that test a named model use that model, not the route. It must still be approved.

## Changing Saarthi's GPT models

`OPENAI_MODEL` and `OPENAI_MINI_MODEL` in `.env` are used for question routing (when model routing is off), summaries and similar jobs. After changing them, run `python scripts/switch_retired_gpt_models.py`, then again with `--apply`. It moves saved model choices, approved models and routing settings to the new models. Without it, organisations that already have an approved list will see "model not approved" until an admin approves the new ones. Accuracy results belong to the old model, so run the tests again.

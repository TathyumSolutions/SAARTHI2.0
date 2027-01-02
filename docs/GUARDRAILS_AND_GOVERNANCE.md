# Guardrails & Governance

Company admins set rules that keep Saarthi's answers grounded in the data,
keep personal data (PII) out of answers, logs and external AI providers, and
keep offensive or unsafe content out of questions and answers. Every check runs
**only when its box is ticked**. Each check runs on Saarthi's built-in engine or
on a cloud guardrail service the admin connects: AWS Bedrock Guardrails, Azure
AI Content Safety / Language, GCP Model Armor / Sensitive Data Protection,
OpenAI Moderation, or Llama Guard on your own Ollama server.

## Where it lives

| Menu | Page | Who |
|---|---|---|
| Management › Guardrails & Governance | `/management/guardrails` | Company admins (the menu item is hidden for everyone else; the API returns 403). |

One policy per company (`scope_key` = company code). An individual account with
no company has its own policy (`user:<id>`). Changes are written to the Audit Log.

## What it guards

`run_guarded()` (`app/services/guardrails/pipeline.py`) wraps
`RouterService.get_smart_response` at **every** entry point:

| Channel | Route | Policy switch |
|---|---|---|
| Chat | `POST /api/chat/message` | Apply to › Chat |
| Public API | `POST /api/v1/chat` (response gains a `guardrails` field) | Apply to › Public API |
| Alerts & Subscriptions | `POST /api/alerts/ask`, plus PII masking of scheduled emails | Apply to › Alerts & Subscriptions |

```
question ─► input checks ─► answer pipeline ─► output checks ─► (regenerate once) ─► mask / block / warn ─► response
                 │ block (Enforce)                                                        │
                 └──────────────► "blocked" response, pipeline never runs                 └─► events, Query Log scrub, emails
```

**Monitor mode** (on by default) runs every ticked check and logs what it would
have done under *Violations*, but changes nothing. Untick it to **Enforce**.
Admins see a "Monitor mode: N findings logged" note under answers while it is on.

## The options

### A. General
Enable guardrails · Monitor mode · Apply to Chat / Public API / Alerts · Show a
"Safety Checks" step in Chain of Thought · Export / import policy (JSON, no
credentials) · Reset to defaults.

### B. Hallucination
| Option | What it does |
|---|---|
| Strict grounding instructions | Adds grounding rules to the answer-writing prompts (general-knowledge questions still answered normally). |
| Low-creativity answers | Temperature (0–0.3) for the multi-source synthesis step. |
| Refuse when no data is found | A database / spreadsheet / multi-source answer that states figures although no rows came back is replaced by the "no data" message. |
| Numeric fact check | Every figure in the answer must be in the retrieved rows, document passages, API payload or combiner totals, or a simple aggregate of a result column (sum, average, min, max, count, share of total, and for ≤20 rows the difference / % change between two rows). Understands ₹/Rs/$, `1,23,456`, %, K, lakh, crore, M, B and rounding ("1.2 million" for 1,234,567). Skips years after a month/FY, ordinals, list numbering, numbers echoed from the question and small whole numbers (configurable). No AI call. |
| Empty-result check | Flags figures stated with no data behind them. |
| AI judge: faithfulness / relevance | A judge model scores 0–100. Engine: built-in judge (any configured model, or the one the user asked with), AWS contextual grounding, or Azure groundedness detection. Pass score and sample rate (% of answers) control strictness and cost. |
| When a check fails | Warn badge only · Regenerate once with the failed figures fed back, then warn · Block. |
| Source attribution / Verified badge | Shown under the chat answer. |

### C. PII protection
Detects Aadhaar (Verhoeff checksum), PAN, phone, email, bank account + IFSC,
card (Luhn), UPI ID, GSTIN (checksum), passport, voter ID, driving licence and
date of birth. Passport, voter ID, date of birth and bare account numbers are
only matched after a keyword such as "passport" or "a/c". Person names and
addresses need a cloud engine. Admins can also add custom regex patterns and an
allow-list. Each type has its own action: **Mask** (`XXXX XXXX 1234`,
`r***@domain.com`), **Block**, or **Allow**.

| Where | Behaviour |
|---|---|
| The user's question | A "Block" type refuses the question. |
| **External AI models** | PII in any prompt sent to a cloud LLM is swapped for tokens like `[[PAN_1]]` in `tracked_invoke`, and the real values are put back into the reply (text and tool-call arguments). SQL still filters on the real PAN, but OpenAI / Anthropic / Gemini never see it. Names and addresses are found by column (`customer_name`, `address`, or an SQL alias of one) in result rows, sample values and API responses; a name typed in a question or written in a document is not detected unless the same value was also in such a column. Ollama models get the real values. Needs Monitor mode off. |
| Answer text and insights | Masked or withheld. |
| Result tables, Excel exports, scheduled emails | Cells masked; columns *named* like PII (`aadhaar_no`, `pan`, `mobile`, `customer_name`, ...) are masked whole. Alert rules are still evaluated on the real values. Charts are cleared when a table was masked. |
| Logs | Query Logs (question and answer), LLM Call log prompts/responses, and the router's debug prints. |
| Roles that see unmasked values | Admin and/or User. Findings are still logged. |

### D. Language & content
Profanity on questions (block / warn) and answers (mask / block), English,
Hindi (Devanagari) and Hinglish word lists, matched on whole words so innocent
words like "Scunthorpe" or "class" are not flagged, and disguises like `f*ck`,
`sh1t` or `fuuuck` are caught. Custom blocked words/phrases and allowed terms.
AI-based harmful-content detection (hate, harassment, violence, sexual,
self-harm) with low / medium / high sensitivity. A repeat-offender flag, raised
once per window, can email the admins.

### E. Prompt safety & scope
Prompt-injection / jailbreak detection (block / warn) · flag documents / API
data containing instructions · block data-changing requests, and withhold any
generated SQL that is not read-only · maximum question length · protected
material (Azure) · malicious URLs (GCP) · topic scope (denied topics are
refused; with allowed topics listed, a general-knowledge answer that mentions
none of them is refused).

### F. Messages & alerts
Editable user-facing messages, email to admins when a request is blocked, and
how long guardrail events are kept (30–365 days).

### G. Providers
One card per provider: Enable, Save, **Test connection**, Remove. Secrets are
encrypted with `ENCRYPTION_KEY` (`app/utils/crypto.py`) and never sent back to
the browser. Leave a secret field blank to keep the saved value.

| Provider | Checks it can run | Setup |
|---|---|---|
| AWS Bedrock Guardrails | PII, profanity, toxicity, injection, topics, grounding | Create a guardrail in the AWS console and enter its ID + version. Uses the standalone `ApplyGuardrail` API, so it works with any model. Results depend on the policies switched on in that guardrail. IAM role or access key. Needs `boto3`. |
| Azure AI Content Safety | Toxicity (severity 0–7), blocklists, Prompt Shields, groundedness (preview), protected material | Endpoint (https) + key, or Entra ID (`azure-identity`). |
| Azure AI Language | PII (names, addresses, Indian IDs) | Endpoint + key. |
| GCP Model Armor | Toxicity, injection / jailbreak, malicious URLs, PII | Project, location, template ID; service-account JSON or default credentials. Needs `google-auth`. |
| GCP Sensitive Data Protection | PII (150+ info types incl. `INDIA_AADHAAR_INDIVIDUAL`, `INDIA_PAN_INDIVIDUAL`) | Project ID, optional info types. Needs `google-auth`. |
| OpenAI Moderation | Toxicity | Key, or the server's `OPENAI_API_KEY`. |
| Llama Guard (Ollama) | Toxicity (14 categories) | Ollama URL + model (`ollama pull llama-guard3`). Nothing leaves your environment. |

Every check that can use a cloud engine also has an **Engine** setting, an
optional **second engine**, and **Flag when** (either engine flags / both
agree). Shared settings: timeout per check, what happens when a provider fails
or times out (use built-in instead / allow / block), a result cache, and
masking PII with the built-in engine before text goes to a cloud *non-PII* check.
The page warns when a ticked check uses a provider that isn't connected.

Optional packages (not in the default install):

```
pip install boto3            # AWS Bedrock Guardrails
pip install google-auth      # GCP Model Armor / Sensitive Data Protection
pip install azure-identity   # Azure Entra ID authentication
```

## Test console and violations

*Test Console* runs the checks on pasted text (a question, or an answer with its
question and source data) using the saved or the unsaved on-screen policy, as
Enforce mode would. Nothing is logged and no query runs.

*Violations* lists `guardrail_events` (filter by period, check, action, stage),
with counts per action and check, the user, channel, engine, a PII-masked
excerpt and the query code.

## API (admin only, JWT)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/guardrails/catalog` | PII types, engines per check, provider form schemas, defaults, judge models |
| GET / PUT | `/api/guardrails/policy` | Read / save (`{policy, version}`; a stale `version` returns 409) |
| POST | `/api/guardrails/policy/reset` · `/policy/import` | Reset to defaults · import an export |
| GET | `/api/guardrails/policy/export` | Download the policy JSON |
| GET | `/api/guardrails/providers` | Connections (secrets shown only as set / not set) |
| PUT / DELETE | `/api/guardrails/providers/<type>` | Save (`{enabled, values}`) / remove |
| POST | `/api/guardrails/providers/<type>/test` | Test with submitted + saved values |
| POST | `/api/guardrails/test` | Test console |
| GET | `/api/guardrails/events` | Violations log (`days, check, action, stage, channel, user_id, page, per_page`) |

## Code map

| Path | Role |
|---|---|
| `app/services/guardrails/policy.py` | Options, defaults, validation, per-tenant load/save (30 s cache) |
| `app/services/guardrails/pipeline.py` | `run_guarded()` |
| `app/services/guardrails/input_guard.py` / `output_guard.py` | The checks |
| `app/services/guardrails/context.py` | Per-request context: PII tokens for external LLMs, log scrubbing, prompt rules, temperature |
| `app/services/guardrails/detectors/` | Built-in PII, profanity, injection, scope |
| `app/services/guardrails/evaluators/` | Numeric fact check, AI judge |
| `app/services/guardrails/providers/` | Cloud adapters, form schemas, engine registry (timeout, cache, fallback, combine) |
| `app/services/guardrails/events.py` / `delivery.py` | Violations log, notifications, retention · scheduled-email masking |
| `app/routes/guardrail_routes.py`, `app/templates/management/guardrails.html` | Admin API and page |
| `app/models/guardrail_{policy,provider,event}.py` | Tables (created automatically at startup) |

Pipeline hooks: tracks return the data they answered from as
`grounding_context` (document passages, raw API payload, the multi-source
synthesis context), which `run_guarded` removes before replying. The stream
manager keeps one extra "DONE" slot open so the Safety Checks step reaches the
browser. Parallel tracks copy the request context so they share one token vault.

## Limits

- Result tables, insights and scheduled emails are always masked by the built-in
  detector (a cloud call per cell would be too slow), so names and addresses in
  tables are only masked through PII-named columns.
- External-LLM tokenisation covers every cloud call (`tracked_invoke`). A model that rewrites a token (e.g. drops the brackets
  *and* the number) gets the token text back instead of the value.
- The numeric fact check cannot verify figures the model derived in more complex
  ways (e.g. ratios of two different columns), so those show as unverified.
- Cloud features and regions change; check each provider's documentation
  (for example, Azure groundedness detection is in preview in selected regions).

Tests: `tests/test_guardrails_detectors.py`, `tests/test_guardrails_pipeline.py`,
`tests/test_guardrails_providers.py`.

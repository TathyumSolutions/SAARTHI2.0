# Saarthi Roadmap

Planned capabilities that are not yet part of the product. Each entry says what the feature is, why it matters, and its expected scope.

## 1. Follow-up queries

**What:** Let users ask follow-up questions that build on the previous answer in the same chat, e.g. "Show me last quarter's disbursements" → "Now split that by branch" → "Only the ones above ₹50 lakh".

**Why:** Today every question has to be self-contained, so users restate filters, time ranges and entities each time. Conversational refinement is how business users naturally explore data.

**Scope:**
- Keep a per-session conversation context: prior questions, the SQL/plan generated, the resolved entities, filters and time range.
- Rewrite each follow-up into a standalone question (or extend the previous query plan) before it reaches the SQL / document-retrieval pipeline.
- Resolve references such as "that", "those customers" and "same period last year".
- Show the interpreted standalone question to the user so they can see and correct how the follow-up was understood.
- Offer suggested follow-up questions under each answer.
- Allow users to clear the context or start a new thread.
- Apply the existing guardrails and role-based data access to the rewritten question, not only the raw follow-up text.

## 2. Speech-to-text (STT) — voice queries

**What:** Let users ask questions by voice from the chat screen, in addition to typing.

**Why:** Field and floor users (branch staff, plant supervisors) often can't type easily. Voice input also lowers the barrier for leadership users on mobile.

**Scope:**
- Microphone button in the chat input that records and transcribes speech into the query box. The user can review and edit the text before sending.
- Reuse the existing OpenAI transcription integration used for audio/video file ingestion (`app/services/ingestion/openai_media.py`, model `gpt-4o-transcribe`).
- Support Indian English and Hindi, including mixed Hindi-English (Hinglish) speech; evaluate other regional languages later.
- Domain vocabulary hints, such as product names, branch names, plant/line names and lending terms, to improve transcription accuracy.
- Record transcription calls in the LLM Calls log like every other model call.

## 3. Text-to-speech (TTS) — spoken answers

**What:** Read answers aloud on request.

**Why:** Completes the hands-free experience with STT and helps users on mobile or on the shop floor.

**Scope:**
- "Listen" button on each answer, plus an optional auto-read setting for voice-initiated questions.
- Speak a concise spoken summary rather than reading out tables or charts verbatim; keep the full answer visible on screen.
- Hindi and English voices, matching the language the question was asked in.
- Playback controls: play/pause, stop and speed.
- Record TTS calls in the LLM Calls log so they are covered by usage tracking and pricing.

---

# Enterprise readiness: items that would slow or block a deal

These are the gaps an enterprise buyer (bank, NBFC, manufacturer) is likely to find during evaluation or due diligence. They come from a review of the code and the question-bank results in `regression/FINDINGS.md` (run of 2026-11-30). Items 4 to 6 are blockers for a paid pilot; items 7 to 9 slow the deal down.

## 4. Answer accuracy

**What:** Raise the share of questions answered correctly and publish the figure.

**Why:** "How often is the answer right?" is the first question a buyer asks. On the 57-question lending and manufacturing bank, with GPT-4o and all demo sources loaded, the latest run scored:

| Domain | Pass | Partial | Fail | Fully correct |
|---|---|---|---|---|
| Lending (36) | 14 | 9 | 13 | 39% |
| Manufacturing (21) | 9 | 4 | 8 | 43% |
| **Total (57)** | **23** | **13** | **21** | **~40%** |

**Scope:**
- Fix the SQL generator mistakes listed in `regression/FINDINGS.md`: grouped column missing from SELECT, integer division giving 0 rates, share computed after filtering, invented columns (e.g. `loans.agent_id`), conditional counts turned into WHERE filters.
- Stop the spreadsheet track from inventing figures when the sheet lacks the data.
- Answer "the data cannot say" for out-of-scope questions (R2/R3) instead of producing SQL.
- Reduce run-to-run variance (the same question passing in one run and failing in the next).
- Give API answers units and context (e.g. "92.74" alone is not an answer).
- Make the regression run (`python -m regression.run_regression --app`) part of every release, and publish the pass rate per domain and per model.
- Set a target before approaching large enterprises (e.g. 80%+ fully correct on the question bank).

## 5. Accuracy on self-hosted (local) models

**What:** Bring local Ollama models close to cloud-model accuracy, and measure them separately.

**Why:** Self-hosting to avoid token costs and data leakage is the lead point of the sales pitch, but it is the weaker path today. Local models see at most 6 tables (`OLLAMA_SCHEMA_MAX_TABLES`), and 4 of 45 questions still lose a table they need because the match is by words, not meaning ("money" -> `transactions_ledger`).

**Scope:**
- Run the full question bank on the recommended local model(s) and publish the results next to GPT-4o.
- Pick tables by meaning (embeddings or a schema glossary) rather than word overlap.
- Revisit the 6-table limit per model, based on context size.
- Document a recommended local model and the hardware it needs.

## 6. Connectors that are shown but not built

**What:** Make every data source in the UI either work end to end or be clearly marked "Coming soon".

**Why:** A technical evaluator who picks a source from the list and finds it cannot be queried stops trusting the rest of the product.

Today only PostgreSQL, MySQL, SQL Server / ODBC, Oracle and MongoDB connect. Snowflake, BigQuery, SAP HANA, Teradata, Cassandra, Redis and Salesforce can be selected and saved, but no code connects to them. The pages under `app/templates/connections/` (sample named connections), Zapier, GraphQL, Webhooks, Custom Workflows, RPA Workflows and Power Automate have no backend. (REST API connectors and document, image, audio and video uploads do work.)

**Scope:**
- Short term: hide unbuilt sources or label them "Coming soon", and remove the sample connection pages.
- Then build the connectors buyers ask for most, likely Snowflake, BigQuery and SAP HANA first, each with a test against a real instance.

## 7. Single sign-on (SSO)

**What:** Log in through the company's identity provider.

**Why:** Most enterprises will not start a pilot with separate usernames and passwords. There is no SAML, OIDC or LDAP support today.

**Scope:**
- OIDC login with Microsoft Entra ID (Azure AD) first, then Okta and Google Workspace; SAML 2.0 for buyers who require it.
- Map identity-provider groups to Saarthi roles and user groups, so existing role-based access follows the company directory.
- SCIM or scheduled sync to disable users who leave the company.

## 8. Production deployment and security posture

**What:** Give buyers a deployment and security story they can take to their IT and risk teams.

**Why:** Docker Compose is enough for a pilot, not for production. Security questionnaires will ask about certification, data residency and secrets.

**Scope:**
- Kubernetes deployment (Helm chart) with high availability, backups and upgrade steps.
- Secrets in a vault (Azure Key Vault, AWS Secrets Manager, HashiCorp Vault) rather than `.env` files.
- Data-residency statement: which data, prompts and logs stay inside the customer environment in each deployment mode (fully local vs. cloud model).
- Security documentation pack: architecture, data flow, encryption at rest and in transit, penetration-test report.
- Start toward SOC 2 Type II and/or ISO 27001.

## 9. Repository and documentation clean-up

**What:** Make the repository fit for a buyer's code review.

**Why:** Buyers often ask to see the code. Small signs of carelessness hurt more than their size suggests.

**Scope:**
- Rewrite `README.md`: remove the stray `sudo apt-get …` setup line and replace the outdated project-structure tree with the current one.
- Remove committed Office lock files (`~$*.pptx`, `~$*.docx`, `~$*.xlsx`) and add `~$*` to `.gitignore`.
- Fix the demo-data mismatch between the plant-master spreadsheet and the database (PLT0001 is "Nagpur Assembly Plant 1" in the XLSX, "Mumbai Electronics Assembly Plant 1" in the database).

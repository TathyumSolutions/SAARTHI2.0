# Saarthi Gateway – Third-Party Integration (REST API + MCP)

Status: **Design – agreed scope, not yet implemented**
Branch: `claude/intelligent-babbage-dzo8rx`

## 1. Goal

Make Saarthi a generic third-party integration point in **both directions**:

| Direction | What it means | Where it lives in the UI |
|---|---|---|
| **Input (Inbound)** | Saarthi pulls data from outside systems – REST APIs (exists today) **and MCP servers** (new) | **Data Sources → Integrations** |
| **Output (Outbound)** | Outside systems use Saarthi as a service – via **REST API** or as an **MCP server** | **Settings → Saarthi Gateway** |

Name: **Saarthi Gateway** for the outbound service. The inbound side keeps the
Data Sources vocabulary and is called **Integrations** (renamed from "API Integrations").

## 2. Decisions taken

| # | Topic | Decision |
|---|---|---|
| 1 | Scope | Both input and output. Input sits under Data Sources; output sits under Settings. |
| 2 | Who can use it | Every user can enable the Gateway and create their own keys. Keys act **as that user** – they see only what the user can see (existing `ResourceScopeMixin` / company scoping applies). |
| 3 | Auth (v1) | Personal API keys (assumed). OAuth 2.1 for MCP is phase 3. |
| 4 | Capabilities exposed | Query/answer + read first; data-source management and uploads in a later phase (see §7). |
| 5 | Header switch | **Remove** the Standalone / API Mode switch entirely. `/api_mode` redirects to `/settings#gateway`. |
| 6 | Name | Saarthi Gateway. |

## 3. Current state (as of this design)

- `app/templates/base.html:391-394` – header `mode-selector` with Standalone / API Mode buttons; JS at ~`:691` toggles the active state.
- `app/routes/page_routes.py:38` – `/api_mode` renders `apidocs.html` (RapiDoc loaded from the unpkg CDN).
- `app/routes/api_v1_routes.py` – only `POST /api/v1/chat`, protected by the **login JWT** (`@jwt_required`), which expires and is not suitable for machine clients.
- `app/models/api_connector.py` + `app/routes/api_routes.py` – inbound REST connectors, one endpoint per connector, translated into LLM tools by `fetch_and_translate_tools()` in `app/services/api_services.py`.
- `app/templates/api_connectors/` – `rest_apis.html` works; `graphql.html`, `webhooks.html`, `zapier.html`, `custom_workflows.html` have no backend.
- No MCP support in either direction.

## 4. Outbound – Settings → Saarthi Gateway

### 4.1 UI

New section in `settings.html` (anchor `#gateway`) with three tabs:

**Access**
- Gateway on/off toggle (per user).
- API keys table: name, prefix (`sg_live_ab12…`), scopes, allowed data sources (optional narrowing), expiry, last used, status. Actions: create, revoke.
- Key value shown **once** at creation, copy button; never retrievable again.

**REST API**
- Base URL, auth header example (`Authorization: Bearer sg_live_…`).
- The current RapiDoc reference moves here, served from `app/static/` (no CDN).
- Copy-ready curl and Python snippets.

**MCP**
- Server URL (`<host>/mcp`), transport: **Streamable HTTP** (SSE transport is deprecated in the MCP spec).
- List of tools exposed (§4.4).
- Copy-ready client configs: Claude Desktop, VS Code, Cursor.

### 4.2 Data model (new, `app/models/gateway_api_key.py`)

`gateway_api_keys`
- `id`, `user_id`, `company_code`
- `name`, `key_prefix` (first 12 chars, for display/lookup), `key_hash` (SHA-256 of full key; key itself is never stored)
- `scopes` (JSON: e.g. `["query", "read", "export"]`)
- `allowed_datasources` (JSON, nullable = everything the user can see)
- `rate_limit` (e.g. `"60 per minute"`), `expires_at`, `last_used_at`, `revoked_at`, `created_at`

Plus a per-user `gateway_enabled` flag (user settings or `users` column).
Alembic migration under `migrations/versions/`.

### 4.3 Authentication

- `app/utils/gateway_auth.py`: `@gateway_key_required(scope=...)` decorator – reads `Authorization: Bearer sg_…`, looks up by prefix, constant-time hash compare, checks expiry/revocation/gateway toggle, loads the user into the same context `get_current_user()` returns so all existing scoping works unchanged.
- Existing `/api/v1/*` endpoints accept **either** login JWT **or** Gateway key (backwards compatible).
- Rate limiting via existing `Flask-Limiter`, keyed by API key instead of IP.

### 4.4 One service layer, two protocols

```
            REST /api/v1/*          MCP /mcp (tools)
                  \                     /
                   \                   /
             app/services/gateway/service.py   <- single source of truth
                          |
     RouterService -> run_guarded (guardrails) -> attach_visual_bundle
                          |
                  QueryLog (channel = UI | API | MCP, api_key_id)
```

Operations (REST endpoint ↔ MCP tool):

| Operation | REST | MCP tool | Scope |
|---|---|---|---|
| Ask a question | `POST /api/v1/chat` (exists) | `ask_question` | query |
| List data sources | `GET /api/v1/datasources` | `list_data_sources` | read |
| Describe a source (schema / metadata summary) | `GET /api/v1/datasources/{type}/{id}` | `describe_data_source` | read |
| Fetch result rows of a previous answer | `GET /api/v1/results/{id}/rows` | `get_result_rows` | read |
| Export a result (CSV/XLSX) | `POST /api/v1/results/{id}/export` | `export_result` | export |

Guardrails, model selection (`get_user_main_model`) and visual bundle behave exactly as in the UI.

### 4.5 MCP server

- Official MCP Python SDK (`mcp` package).
- Flask is WSGI; the SDK's Streamable HTTP server is ASGI. Option chosen: run the MCP app as an ASGI app mounted next to Flask (Flask wrapped with an ASGI-WSGI adapter, or a separate process behind the same reverse proxy at `/mcp`). Final choice confirmed at build time against the current SDK version.
- MCP tools are thin wrappers that call `gateway/service.py`; they never duplicate logic.

### 4.6 Observability

- `QueryLog` gets `channel` and `api_key_id` columns; Query Logs page gets a Channel filter.
- Audit log entries for key create / revoke.

## 5. Inbound – Data Sources → Integrations

### 5.1 UI

- LHS item "API Integrations" (`base.html:437`) is renamed **Integrations**.
- The page offers two working connector types:
  - **REST API** – existing flow, unchanged.
  - **MCP Server** – new.
- GraphQL / Webhooks / Zapier / Custom Workflows pages (no backend today) are hidden or labelled "Coming soon" – no dead ends.
- Data Sources directory: stat card "API Integrations" becomes "Integrations" and counts both types.

### 5.2 MCP Server as a data source

Register form: name, server URL (Streamable HTTP), auth (None / Bearer / API key header), description.

On **Test connection**: connect, run MCP `initialize` + `tools/list`, show the discovered tools; user selects which tools to enable.

Data model – new `mcp_connectors` table (same `resources` bind, `ResourceScopeMixin`):
- `id`, `name`, `server_url`, `auth_type`, `auth_token` (encrypted with existing `app/utils/crypto`), `description`
- `enabled_tools` (JSON), `tools_snapshot` (JSON – names, descriptions, input schemas from last sync)
- `status`, `metamind_summary`, `company_code`, `created_by_user_id`, timestamps

### 5.3 Runtime

- `app/services/mcp_client_service.py`: list tools, call tool (with timeout), reusing `network_guard.is_safe_url` for SSRF protection.
- `fetch_and_translate_tools()` is extended to also emit the enabled MCP tools **with their real input schemas** (REST connectors today send empty `parameters`), so the router LLM can pass arguments.
- Tool calls go through the existing `ask_dynamic_model_with_tools` path; results flow into the same answer/visual pipeline and guardrails.
- Metamind (`automated_metamind.py`) indexes MCP tool descriptions like it does REST connectors, so the router can pick them.

## 6. Security

- Keys hashed, shown once, revocable, expiring; constant-time compare.
- Keys inherit the user's visibility; optional narrowing to specific data sources.
- Per-key rate limits; guardrails apply to every Gateway call.
- Inbound MCP: SSRF guard, encrypted credentials, per-call timeout, output passes through existing redaction.
- Gateway calls never return secrets (connector tokens, DB passwords).

## 7. Phasing

| Phase | Deliverables |
|---|---|
| **1 – Gateway REST + Settings** | Remove header switch, `/api_mode` redirect, Settings → Saarthi Gateway (Access + REST tabs), API keys model/migration/auth, read endpoints, QueryLog channel. |
| **2 – MCP both ways** | Outbound MCP server + MCP tab; inbound MCP Server connector under Data Sources → Integrations; rename LHS item; hide dead connector pages. |
| **3 – Management & OAuth** | Data-source management + upload endpoints/tools (scope `manage`), OAuth 2.1 for remote MCP clients, usage dashboard per key. |

## 8. Files touched (expected)

New: `app/models/gateway_api_key.py`, `app/models/mcp_connector.py`, `app/utils/gateway_auth.py`,
`app/services/gateway/` (service + MCP server), `app/services/mcp_client_service.py`,
`app/routes/gateway_routes.py`, `app/routes/mcp_connector_routes.py`, Alembic migrations, tests under `tests/`.

Changed: `base.html` (header switch, LHS label), `settings.html` (Gateway section),
`page_routes.py` (`/api_mode` redirect), `api_v1_routes.py` (dual auth, read endpoints),
`api_services.py` (MCP tools in tool list), `data_sources.html`, `query_log` model/page, `requirements.txt` (`mcp`).

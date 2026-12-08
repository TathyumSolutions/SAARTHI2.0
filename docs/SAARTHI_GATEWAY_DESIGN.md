# Saarthi Gateway – Third-Party Integration (REST API + MCP)

Status: **Phases 1 and 2 implemented** (phase 3 open, see §8)
Branch: `claude/intelligent-babbage-dzo8rx`
Endpoint reference: `API_DOCUMENTATION.md` → *Saarthi Gateway*; interactive at `/gateway/docs`.

## 1. Goal

Make Saarthi a generic third-party integration point in **both directions**:

| Direction | What it means | Where it lives in the UI |
|---|---|---|
| **Input (Inbound)** | Saarthi pulls data from outside systems – REST APIs (existed) **and MCP servers** (new) | **Data Sources → Integrations** (REST APIs / MCP Servers tabs) |
| **Output (Outbound)** | Outside systems use Saarthi as a service – via **REST API** or as an **MCP server** | **Settings → Saarthi Gateway** |

Name: **Saarthi Gateway** for the outbound service. The inbound side keeps the
Data Sources vocabulary and is called **Integrations** (renamed from "API Integrations").

## 2. Decisions

| # | Topic | Decision |
|---|---|---|
| 1 | Scope | Both input and output. Input under Data Sources; output under Settings. |
| 2 | Who can use it | Every user can turn the Gateway on and create their own keys. A key acts **as that user** and sees only what the user can see. |
| 3 | Auth | Personal API keys (Bearer `sg_…`). OAuth 2.1 for remote MCP clients is phase 3. |
| 4 | Capabilities | Ask, list/describe data sources, read and export results now; data-source management and uploads in phase 3. |
| 5 | Header switch | Removed. `/api_mode` redirects to `/settings#gateway`. |
| 6 | Name | Saarthi Gateway. |

### 2.1 Changes from the first draft

| Draft | Built | Why |
|---|---|---|
| Per-key "allowed data sources" narrowing | Not offered; a key sees everything its owner sees | The router cannot be limited to chosen sources when answering, so the setting would have only hidden sources from listings – a false sense of restriction. |
| Per-key `rate_limit` column | One limit per key from `GATEWAY_RATE_LIMIT` (default 60/min; `/chat` 20/min) | Simpler; per-key overrides can come with the phase 3 usage dashboard. |
| Alembic migration | None | The schema lives in the models: `db.create_all()` creates the new tables and `sync_missing_columns()` adds the new columns (`users.gateway_enabled`, `query_logs.channel`, `query_logs.api_key_id`) on start-up, as for every other model. |
| MCP tool `export_result` | Not on MCP; Excel export is REST only (`/results/{id}/export`) | MCP clients work with text/JSON; a binary workbook is of no use to a model. |
| Mount MCP inside the Flask process | Separate process (`gateway-mcp`, uvicorn) | The SDK's Streamable HTTP transport is ASGI; the web app runs on gunicorn's threaded WSGI workers. A separate process keeps both on their native servers. |
| RapiDoc embedded in Settings | Own page `/gateway/docs`, linked from Settings; RapiDoc vendored under `app/static/vendor/rapidoc` | A full API viewer inside a collapsible settings section was cramped. |
| "Hide" placeholder connector pages | Left as is | GraphQL / Webhooks / Zapier / Custom Workflows pages are not linked from any menu, so there is no dead end to hide. |

## 3. Outbound – Settings → Saarthi Gateway

### 3.1 UI (`templates/settings/_gateway.html`, `static/js/settings_gateway.js`)

- **Enable Saarthi Gateway** toggle. Off = every key of the user is refused (keys are kept).
- **Access** tab: create a key (name, expiry 30/90/180/365 days or never, scopes `query` / `read` / `export`); the key is shown **once** with a copy button; table of keys with prefix, scopes, last used (and channel), expiry, status, Revoke.
- **REST API** tab: base URL, endpoint list, curl / Python / PowerShell snippets, link to the full reference (`/gateway/docs`).
- **MCP** tab: server URL, tools, setup snippets for Claude Code, VS Code, Cursor and Claude Desktop (via the `mcp-remote` bridge). A key created on this visit is filled into the snippets.

### 3.2 Data model

`gateway_api_keys` (core DB, `app/models/gateway_api_key.py`): `user_id`, `company_code`, `name`,
`key_prefix` (`sg_` + 8 chars), `key_hash` (SHA-256; the key is never stored), `scopes`,
`expires_at`, `last_used_at`, `last_used_channel`, `revoked_at`, `created_at`.
`users.gateway_enabled` (default off). `query_logs.channel` (`UI` / `API` / `MCP`) and `query_logs.api_key_id`.

### 3.3 Authentication

- `app/services/gateway/keys.py`: create (32 random bytes, `sg_` prefix), verify (prefix lookup + constant-time hash compare; refuses revoked, expired, inactive owner, Gateway off), revoke. At most 25 live keys per user.
- `app/utils/gateway_auth.py`: `@gateway_auth_required` for `/api/v1/*` – Gateway key **or** login token (existing callers keep working). Rate limits keyed by key prefix.
- MCP server: ASGI middleware checks the same key on every request, and every tool call re-checks it, so a revoked key stops at once.
- Key management routes (`/api/gateway/*`) accept the login token only – a key can never create or revoke keys.

### 3.4 One service layer, two protocols

```
            REST /api/v1/*          MCP /mcp (tools)
                  \                     /
             app/services/gateway/service.py   <- single source of truth
                          |
     RouterService -> run_guarded (guardrails) -> attach_visual_bundle
                          |
           QueryLog (channel = API | MCP, api_key_id) + saved result (result_id)
```

| Operation | REST | MCP tool | Scope |
|---|---|---|---|
| Ask a question | `POST /api/v1/chat` | `ask_question` | query |
| List data sources | `GET /api/v1/datasources` | `list_data_sources` | read |
| Describe a source | `GET /api/v1/datasources/{type}/{id}` | `describe_data_source` | read |
| Result rows | `GET /api/v1/results/{id}/rows` | `get_result_rows` | read |
| Excel export | `GET /api/v1/results/{id}/export` | – | export |

Guardrails run with policy channel `api` for both protocols. Each call without a
`session_id` gets its own session, so concurrent callers never share live-step streams.

### 3.5 MCP server (`app/services/gateway/mcp_server.py`, `asgi.py`)

- Official MCP Python SDK (`mcp==2.3.0`, `MCPServer`), Streamable HTTP, **stateless + JSON responses**: no per-client state, so it scales by adding workers/replicas. Negotiates both the handshake-era protocol versions (2024-11-05 … 2025-11-25) and 2026-07-28.
- Runs as docker-compose service `gateway-mcp` (`uvicorn app.services.gateway.asgi:app`, port 5002). `result_exports` volume is shared with `web`, so a `result_id` from either protocol works in both.
- `ask_question` returns at most 50 rows inline (`table_truncated` flags more); the rest through `get_result_rows`.
- Optional DNS-rebinding protection via `GATEWAY_MCP_ALLOWED_HOSTS`.

### 3.6 Observability

- Query Logs: Channel filter (All / App / REST API / MCP) and badges.
- Audit log: `gateway_enabled`, `gateway_disabled`, `gateway_key_created`, `gateway_key_revoked`.

## 4. Inbound – Data Sources → Integrations

### 4.1 UI

- LHS item renamed **Integrations**; the page has **REST APIs** (unchanged) and **MCP Servers** tabs (`templates/api_connectors/_integrations_tabs.html`).
- MCP Servers page (`mcp_servers.html`, `static/js/mcp_servers.js`): register (name, URL, auth: none / Bearer / API key with custom header, description), **Test connection** lists the tools to choose from; per server: tools on/off, Sync, Activate/Deactivate, Edit, Delete. Only the owner (or an admin of the same company) can change a server; shared servers show read-only.
- Data Sources directory: MCP servers listed as "MCP Server"; the "Integrations" filter and count cover REST APIs and MCP servers.

### 4.2 Data model

`mcp_connectors` (resources DB, `ResourceScopeMixin`): `name` (unique), `server_url`, `auth_type`,
`auth_header`, `auth_token` (encrypted), `description`, `tools_snapshot`, `enabled_tools`,
`server_info`, `last_synced_at`, `status`, `company_code`, `created_by_user_id`, timestamps.
Visibility: own + granted through Resource Mapping (`resource_type='mcp'`).

### 4.3 Runtime

- `app/services/mcp_client_service.py` (SDK `mcp.Client`): `discover()` lists tools; `call_tool()` calls one enabled tool. SSRF guard on every call, saved credential sent, 30 s / 60 s time limits, redirects only within the same origin (SDK rule), secrets redacted from errors.
- `fetch_and_translate_tools(user_id)` offers the asking user's enabled MCP tools next to the REST connectors, **with their real input schemas**, named `mcp_<server>_<tool>`.
- `ask_dynamic_model_with_tools()` calls a chosen MCP tool instead of an HTTP request; the result goes through the same answer refinement, grounding and guardrails. Only tools actually offered to the model can be called.
- `app/services/mcp_connector_service.py`: save (always connects first), sync (keeps choices, turns on new tools), enable/disable, delete.

## 5. Security

- Keys: 256-bit random, hashed, shown once, revocable, expiring, scoped; owner's Gateway toggle as a kill switch.
- A key never sees more than its owner. While building this, `can_view_datasource()` (shared with the Knowledge Base "Details" endpoint) was tightened: being `admin` now opens only resources of the admin's own company. Before, any admin – including every individual account, which is admin of itself – could read any data source's metadata by id.
- Rate limits per key; guardrails on every Gateway question.
- Inbound MCP: SSRF guard, encrypted credentials, timeouts, redaction.
- No Gateway response includes connector tokens or database credentials.

## 6. Configuration

`.env.example` → *Saarthi Gateway*: `GATEWAY_PUBLIC_URL`, `GATEWAY_MCP_PORT`, `GATEWAY_MCP_URL`,
`GATEWAY_RATE_LIMIT`, `GATEWAY_MCP_ALLOWED_HOSTS`, `GATEWAY_MCP_ALLOWED_ORIGINS`.
`requirements.txt`: `mcp==2.3.0`, `httpx2`, `uvicorn`; `pydantic` moved from `==2.11.9` to `>=2.12,<3` (required by the SDK).

## 7. Tests

`tests/test_gateway.py`: key lifecycle; settings routes (own keys only); REST auth, scopes,
channel tagging, result privacy, visibility; `/api_mode` redirect; a real uvicorn MCP server
exercised by Saarthi's own MCP client (lists tools, tools act as the key's owner, bad/revoked
keys refused, missing scope returned as a tool error); router API track calling an MCP tool;
connector save/sync rules; SSRF guard.

## 8. Phase 3 (open)

- Data-source management and upload endpoints/tools (scope `manage`).
- OAuth 2.1 for remote MCP clients (lets Claude Desktop / claude.ai add Saarthi as a connector without the `mcp-remote` bridge).
- Usage dashboard per key; per-key rate limits.
- Resource Mapping page: offer `mcp` resources for granting (the visibility rule already honours such grants).

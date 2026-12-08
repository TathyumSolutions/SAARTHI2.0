# Saarthi Enterprise API - Complete Endpoint Documentation

## Table of Contents
1. [Authentication APIs](#authentication-apis)
2. [Workspace APIs](#workspace-apis)
3. [LLM Provider APIs](#llm-provider-apis)
4. [Database Connection APIs](#database-connection-apis)
5. [Query Execution APIs](#query-execution-apis)
6. [Datasource APIs](#datasource-apis)
7. [Analytics APIs](#analytics-apis)
8. [Chat APIs](#chat-apis)
9. [History & Audit APIs](#history--audit-apis)
10. [Export APIs](#export-apis)
11. [Model Configuration APIs](#model-configuration-apis)
12. [User Management APIs](#user-management-apis)
13. [Saarthi Gateway (REST API, MCP server, MCP Servers data sources)](#saarthi-gateway)


Start PostgreSQL in Docker on port 5433 (different from the existing 5432)
docker run --name postgres-container \
  -e POSTGRES_PASSWORD=mypassword123 \
  -e POSTGRES_USER=myflaskuser \
  -e POSTGRES_DB=myflaskdb \
  -p 5433:5432 \
  -d postgres:13

# Wait for it to start
echo "Waiting for PostgreSQL to start..."
sleep 10

# Check if Docker container is running
docker ps

psql -h localhost -p 5433 -U myflaskuser -d myflaskdb433
Unable to find image 'postgres:13' locally
13: Pulling from library/postgres
d7ecded7702a: Pull complete 
80e8d95fdf53: Pull complete 
fcfd49225910: Pull complete 
947bdcac0ea3: Pull complete 
097f34b018c0: Pull complete 
4d2c7a7b3dba: Pull complete 
8cb000c698bc: Pull complete 
ba168ff08d42: Pull complete 
bad194149a82: Pull complete 
5f1cded65589: Pull complete 
7d0650bb210f: Pull complete 
23a39b1003e9: Pull complete 
21f7a31efcb7: Pull complete 
ae52c8ce1a35: Pull complete 
Digest: sha256:4689940c683801b4ab839ab3b0a0a3555a5fe425371422310944e89eca7d8068
Status: Downloaded newer image for postgres:13
2b95f5b3497b6672d9e1335e7b3579e34ff597358d335e7522ce135ee8767946
Waiting for PostgreSQL to start...
CONTAINER ID   IMAGE         COMMAND                  CREATED          STATUS          PORTS                                         NAMES
2b95f5b3497b   postgres:13   "docker-entrypoint.s…"   12 seconds ago   Up 11 seconds   0.0.0.0:5433->5432/tcp, [::]:5433->5432/tcp   postgres-container
Password for user myflaskuser: 
psql (16.11 (Ubuntu 16.11-0ubuntu0.24.04.1), server 13.23 (Debian 13.23-1.pgdg13+1))
Type "help" for help.

myflaskdb=# SELECT 1
myflaskdb-# CREATE TABLE A (B NUMER)
myflaskdb-# SELECT * FROM A
myflaskdb-# ;
ERROR:  syntax error at or near "CREATE"
LINE 2: CREATE TABLE A (B NUMER)
        ^
myflaskdb=# SELECT 1
CREATE TABLE A (B NUMER)
SELECT * FROM A
;
ERROR:  syntax error at or near "CREATE"
LINE 2: CREATE TABLE A (B NUMER)
        ^
myflaskdb=# CREATE TABLE test_table (
    id INTEGER,
    name VARCHAR(50)
);
CREATE TABLE
myflaskdb=# INSERT INTO test_table (id, name) VALUES (1, 'Test Data');
INSERT 0 1
myflaskdb=# SELECT * FROM test_table;
 id |   name    
----+-----------
  1 | Test Data
(1 row)

myflaskdb=# \dt
             List of relations
 Schema |    Name    | Type  |    Owner    
--------+------------+-------+-------------
 public | test_table | table | myflaskuser
(1 row)

myflaskdb=# \conninfo
You are connected to database "myflaskdb" as user "myflaskuser" on host "localhost" (address "::1") at port "5433".
myflaskdb=# 


---

sudo apt-get update && sudo apt-get install -y postgresql postgresql-contrib && sudo service postgresql start && sudo -u postgres psql -c "CREATE DATABASE myflaskdb;" && sudo -u postgres psql -c "CREATE USER myflaskuser WITH PASSWORD 'mypassword123';" && sudo -u postgres psql -c "GRANT ALL PRIVILEGES ON DATABASE myflaskdb TO myflaskuser;" && sudo -u postgres psql -c "ALTER DATABASE myflaskdb OWNER TO myflaskuser;" && sudo sed -i 's/local   all             all                                     peer/local   all             all                                     md5/' /etc/postgresql/*/main/pg_hba.conf && sudo service postgresql restart && pip install psycopg2-binary flask && echo "PostgreSQL setup complete!"

## Authentication APIs

### 1. Login
**Endpoint:** `POST /api/auth/login`

**Request:**
```json
{
  "email": "user@example.com",
  "password": "password123"
}
```

**Response:**
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGc...",
  "user": {
    "id": 1,
    "email": "user@example.com",
    "name": "John Doe",
    "role": "editor"
  }
}
```

### 2. Register
**Endpoint:** `POST /api/auth/register`

**Request:**
```json
{
  "email": "newuser@example.com",
  "password": "password123",
  "name": "Jane Smith"
}
```

---

## Workspace APIs

### 1. Get All Workspaces
**Endpoint:** `GET /api/workspaces`

**Headers:** `Authorization: Bearer <token>`

**Response:**
```json
{
  "workspaces": [
    {
      "id": 1,
      "name": "Sales Analytics",
      "description": "Sales team data workspace",
      "created_at": "2024-01-15T10:00:00Z",
      "database_count": 3,
      "member_count": 5
    }
  ]
}
```

### 2. Create Workspace
**Endpoint:** `POST /api/workspaces`

**Request:**
```json
{
  "name": "Marketing Insights",
  "description": "Marketing data analysis workspace"
}
```

---

## LLM Provider APIs

### 1. Get Available Providers
**Endpoint:** `GET /api/llm/providers`

**Response:**
```json
{
  "providers": [
    {
      "id": "openai",
      "name": "OpenAI",
      "models": ["gpt-4", "gpt-3.5-turbo"],
      "status": "active"
    },
    {
      "id": "anthropic",
      "name": "Anthropic",
      "models": ["claude-3-opus", "claude-3-sonnet"],
      "status": "active"
    }
  ]
}
```

### 2. Set Active Model
**Endpoint:** `POST /api/llm/models/active`

**Request:**
```json
{
  "model_id": "gpt-4",
  "provider": "OpenAI",
  "workspace_id": 1
}
```

---

## Database Connection APIs

### 1. Create Database Connection
**Endpoint:** `POST /api/databases`

**Request:**
```json
{
  "name": "Production PostgreSQL",
  "type": "PostgreSQL",
  "host": "db.example.com",
  "port": 5432,
  "database": "production_db",
  "username": "db_user",
  "password": "secure_password",
  "workspace_id": 1
}
```

### 2. Test Connection
**Endpoint:** `POST /api/databases/{db_id}/test`

**Response:**
```json
{
  "status": "success",
  "latency_ms": 45,
  "message": "Connection successful"
}
```

### 3. Get Database Schema
**Endpoint:** `GET /api/databases/{db_id}/schema`

**Response:**
```json
{
  "schema": {
    "tables": [
      {
        "name": "customers",
        "columns": [
          {"name": "id", "type": "integer", "primary_key": true},
          {"name": "name", "type": "varchar", "nullable": false},
          {"name": "email", "type": "varchar", "nullable": true}
        ]
      }
    ]
  }
}
```

---

## Query Execution APIs

### 1. Execute Natural Language Query
**Endpoint:** `POST /api/queries/execute`

**Request:**
```json
{
  "query": "Show me top 10 customers by revenue in the last quarter",
  "database_id": 1,
  "workspace_id": 1
}
```

**Response:**
```json
{
  "results": [
    {"customer_id": 101, "name": "Acme Corp", "revenue": 1500000},
    {"customer_id": 102, "name": "TechStart Inc", "revenue": 1200000}
  ],
  "sql": "SELECT customer_id, name, SUM(revenue) as revenue FROM sales WHERE date >= '2023-10-01' GROUP BY customer_id, name ORDER BY revenue DESC LIMIT 10",
  "execution_time_ms": 123,
  "row_count": 10
}
```

### 2. Translate to SQL
**Endpoint:** `POST /api/queries/translate`

**Request:**
```json
{
  "query": "Show average order value by month",
  "database_id": 1
}
```

**Response:**
```json
{
  "sql": "SELECT DATE_TRUNC('month', order_date) as month, AVG(order_total) as avg_order_value FROM orders GROUP BY DATE_TRUNC('month', order_date) ORDER BY month",
  "explanation": "This query calculates the average order value grouped by month"
}
```

### 3. Save Query
**Endpoint:** `POST /api/queries/saved`

**Request:**
```json
{
  "name": "Monthly Revenue Report",
  "query": "Show total revenue by month",
  "sql": "SELECT DATE_TRUNC('month', date) as month, SUM(revenue) FROM sales GROUP BY month",
  "workspace_id": 1
}
```

---

## Chat APIs

### 1. Create Chat Session
**Endpoint:** `POST /api/chat/sessions`

**Request:**
```json
{
  "title": "Q4 Sales Analysis",
  "workspace_id": 1
}
```

### 2. Send Message
**Endpoint:** `POST /api/chat/message`

**Request:**
```json
{
  "session_id": 1,
  "message": "What were our top selling products last month?",
  "mode": "query"
}
```

**Response:**
```json
{
  "response": "Based on the sales data, here are the top 5 products from last month...",
  "query_result": {
    "data": [...],
    "sql": "SELECT product_name, SUM(quantity) as total_sold..."
  },
  "suggestions": [
    "Show me the revenue for these products",
    "Compare with previous month"
  ]
}
```

`session_id` is the chat's id (e.g. `"session_1760339012345"`). Files attached to that chat (below) are searched only when the question is asked in that same chat.

### 2a. Visual bundle (`chart.bundle`)

Answers from `POST /api/chat/message` and `POST /api/v1/chat` that return a
table of 2 or more rows carry `chart.bundle`. It describes an interactive
view of that table: named tabs of charts, filters and measures. The chat UI
renders it as the visual pane under the answer, with tabs, a measure toggle
and an **Explore** panel. API consumers can render it themselves.

The bundle **never contains cell values**. Read the rows from the answer's
own `table`, the same rows after guardrail masking, and do the grouping and
filtering on your side. `chart.bundle` is absent for a single value, a
lookup with nothing to measure or count, or an error.

```json
{
  "version": 1,
  "row_count": 66,
  "columns": [
    {"name": "month", "label": "Month", "role": "time", "dtype": "date", "format": "date",
     "grain": "month", "bucket": "month", "distinct": 3},
    {"name": "region", "label": "Region", "role": "dimension", "dtype": "string", "distinct": 3},
    {"name": "loan_count", "label": "Loan Count", "role": "measure", "format": "count", "aggregation": "sum"},
    {"name": "total_disbursed_amount", "label": "Total Disbursed Amount", "role": "measure",
     "format": "currency", "aggregation": "sum"}
  ],
  "time": "month",
  "measures": ["loan_count", "total_disbursed_amount"],
  "default_measure": "loan_count",
  "dimensions": ["region", "category"],
  "filters": [
    {"column": "month", "label": "Month", "type": "period_range", "grain": "month"},
    {"column": "region", "label": "Region", "type": "values", "searchable": false}
  ],
  "views": [
    {"id": "trend", "kind": "trend", "chart": "bar", "x": "month", "series": "region",
     "tab": "Monthly trend · Region", "title": "{measure} by month, per Region",
     "question": "Is {measure} rising or falling for each Region?", "measure_mode": "selectable"},
    {"id": "breakdown-category-region", "kind": "breakdown", "chart": "heatmap",
     "rows": "category", "cols": "region", "tab": "Category × Region", "...": "..."},
    {"id": "data", "kind": "data", "chart": "table", "pivot": {"rows": ["region", "category"], "cols": "month"},
     "tab": "Data table", "...": "..."}
  ],
  "default_view": "trend",
  "top_n": 5,
  "max_series": 8,
  "coverage": {"present": 3, "requested": 6, "requested_grain": "month", "covered": 3},
  "notes": ["You asked for the last 6 months (Jun 2026 – Nov 2026), but the data only has 3 (Jun 2026 – Aug 2026). No rows for Sep 2026 – Nov 2026."]
}
```

| Field | Meaning |
|---|---|
| `columns[].role` | `time`, `measure`, `dimension`, `identifier` (unique key) or `text` (free text, never charted) |
| `columns[].aggregation` | How a measure combines across rows: `sum`, `avg` (rates, ratios, averages), `min`, `max`, or `count` (the virtual `__records__` measure, which counts rows when the table has no measure) |
| `columns[].format` | `currency`, `count`, `percent` (`percent_scale` is 1 for 0–1 fractions, 100 for 0–100), `number` or `date` |
| `columns[].grain` / `bucket` | Time columns: the grain of the data, and the grain to chart at. For example, a year of daily rows is charted by month. Period keys look like `2026-06`, `2026-Q2`, `2026-W07`, `2026-06-15` and `2026` |
| `views[].chart` | `line` or `bar` (trend: bars when there are 4 or fewer periods), `hbar` (ranking, top `top_n`), `heatmap` (`rows` × `cols`), `stacked_bar` (`x` stacked by `series`), `donut` (share; 6 or fewer slices), `scatter` (`x_measure` vs `y_measure`, one point per `label`), `table` (rows or a pivot) |
| `views[].title`, `question` | Fill in `{measure}` with the shown measure's label, and `{top}` with `"Top N "` when the view is cut to the top N |
| `views[].measure_mode` | `selectable`: one measure at a time, the user's choice. `fixed`: the view sets its own measures (scatter) |
| `columns[].parts` | On the virtual `__period__` column only (`virtual: true`, not in `table`). It is built from numeric period columns: `{"year": "year", "month": "month"}` gives keys like `2026-06`, `{"yyyymm": "yyyymm"}` gives `2026-06`, and `{"month": "month"}` alone gives `06` (grain `month_of_year`). The source columns have role `time_part` |
| `coverage.anchor` | `data`: "last N months" counts back from the newest period in the data, the same rule the SQL step follows. `today`: it counts back from today, used when the Query Instructions say so |
| `max_series` | Colour at most this many series; fold the rest into "Others" |
| `notes` | Coverage warnings to show with the visuals: fewer periods than asked, gaps, a partial first or last period |

### 3. Chat Attachments (attach "+" button)
Local files attached to **one chat only**. They are stored and processed like Knowledge Base uploads (documents → embeddings, Excel/CSV → spreadsheet tables), but they are marked `scope = 'session_local'` with `chat_session_id` set on the `files` / `database_connections` row. As a result:
- only the uploader can use them, and only in that chat;
- they never appear in the Knowledge Base, Data Sources or Resource Mapping screens, and they can't be granted to another user;
- they are deleted, together with all their metadata, vectors and Parquet data, when the chat is deleted (`DELETE /api/chat/sessions/<session_id>`).

Supported types: `pdf, docx, txt, md, xlsx, xls, csv`. Limits: 25 MB per file, 20 attachments per chat.

**Attach:** `POST /api/chat/sessions/<session_id>/resources` (multipart, one or more `files`). This creates the chat session if it hasn't been saved yet.

**Response:**
```json
{
  "resources": [
    {"kind": "file", "id": "DOC-NOT-20261013-101500", "name": "notes.txt", "status": "uploaded",
     "error_message": null, "process_url": "/api/datasources/unstructured/DOC-NOT-20261013-101500/process"},
    {"kind": "spreadsheet", "id": 42, "name": "sales", "status": "uploaded",
     "error_message": null, "process_url": "/api/databases/42/process"}
  ]
}
```
Then call `POST <process_url>` for each attachment. These are the same Process endpoints Knowledge Base uploads use.

**List:** `GET /api/chat/sessions/<session_id>/resources`. Same shape, with `status` set to `uploaded` / `processed` / `error`.

**Remove one:** `DELETE /api/chat/sessions/<session_id>/resources/<kind>/<id>`

---

## Analytics APIs

### 1. Get Dashboard Data
**Endpoint:** `GET /api/analytics/dashboard?workspace_id=1&date_range=30d`

**Response:**
```json
{
  "metrics": {
    "total_revenue": 5200000,
    "total_orders": 8543,
    "avg_order_value": 608.5,
    "growth_rate": 12.5
  },
  "charts": [
    {
      "id": "revenue_trend",
      "type": "line",
      "data": {...}
    }
  ]
}
```

### 2. Generate Insights
**Endpoint:** `POST /api/analytics/insights`

**Request:**
```json
{
  "database_id": 1,
  "table": "sales",
  "columns": ["revenue", "date", "region"]
}
```

**Response:**
```json
{
  "insights": [
    {
      "type": "trend",
      "title": "Revenue Growth",
      "description": "Revenue has increased 15% month-over-month",
      "confidence": 0.92
    },
    {
      "type": "anomaly",
      "title": "Unusual Pattern Detected",
      "description": "Sales in the Northeast region dropped 20% last week",
      "confidence": 0.87
    }
  ]
}
```

---

## Export APIs

### 1. Export to CSV
**Endpoint:** `POST /api/export/csv`

**Request:**
```json
{
  "query_id": 123
}
```

**Response:** CSV file download

### 2. Export to Excel
**Endpoint:** `POST /api/export/excel`

**Request:**
```json
{
  "query_id": 123,
  "sheet_name": "Q4 Results"
}
```

**Response:** Excel file download

### 3. Result rows (visual pane)
**Endpoint:** `GET /api/export/results/<export_id>/rows`

Returns the saved rows behind a chat answer (`response.export.id`). Only the
user who asked the question can read them. A reopened chat uses this to
redraw its visual pane when the rows were too large to keep in the saved chat.

**Response:** `{"columns": [...], "rows": [...], "row_count": 66}`, or 404 when expired (after 7 days) or not the caller's.

### 4. Filtered result export (visual pane)
**Endpoint:** `POST /api/export/results/<export_id>/filtered`

Downloads only the rows the user has filtered to in the visual pane. The pane
filters in the browser, so it sends the positions of the rows it is showing
in `table` and a plain-words summary of the filters. The summary is written
to the workbook's About sheet.

**Request:**
```json
{"row_indices": [0, 3, 7], "filter_summary": "Region: West; Category: Vehicle, Housing"}
```

**Response:** Excel file download (`..._filtered.xlsx`). 400 if `row_indices` is not a list of integers; 404 when expired or not the caller's.

### 5. Schedule Export
**Endpoint:** `POST /api/export/schedule`

**Request:**
```json
{
  "type": "report",
  "format": "excel",
  "schedule": "daily",
  "time": "08:00",
  "recipients": ["manager@example.com"],
  "workspace_id": 1
}
```

---

## List of Values (LOV) Endpoints

These endpoints populate dropdown lists and selection options in the UI:

### 1. Database Types
**Endpoint:** `GET /api/databases/types`

**Response:**
```json
{
  "types": [
    "PostgreSQL",
    "MySQL",
    "MongoDB",
    "SQL Server",
    "Oracle",
    "BigQuery",
    "Snowflake",
    "Redshift"
  ]
}
```

### 2. LLM Providers
**Endpoint:** `GET /api/llm/providers`

**Response:**
```json
{
  "providers": [
    "OpenAI",
    "Anthropic",
    "Azure OpenAI",
    "AWS Bedrock",
    "Google Vertex AI",
    "Local Models"
  ]
}
```

### 3. User Roles
**Endpoint:** `GET /api/users/roles`

**Response:**
```json
{
  "roles": [
    "admin",
    "editor",
    "viewer",
    "analyst"
  ]
}
```

### 4. Datasource Types
**Endpoint:** `GET /api/datasources/types`

**Response:**
```json
{
  "types": [
    "api",
    "file",
    "s3",
    "gcs",
    "azure_blob",
    "ftp",
    "sftp"
  ]
}
```

### 5. Chart Types
**Response:**
```json
{
  "types": [
    "bar",
    "line",
    "pie",
    "scatter",
    "area",
    "heatmap"
  ]
}
```

---

## Guardrails & Governance (admin only)

Company admins manage the guardrail policy and cloud guardrail providers. Full
details: `docs/GUARDRAILS_AND_GOVERNANCE.md`.

- `GET /api/guardrails/catalog` - option catalog, engines per check, provider form schemas
- `GET|PUT /api/guardrails/policy` - read / save the policy (`{policy, version}`; stale version → 409)
- `POST /api/guardrails/policy/reset`, `POST /api/guardrails/policy/import`, `GET /api/guardrails/policy/export`
- `GET /api/guardrails/providers`, `PUT|DELETE /api/guardrails/providers/<type>`, `POST /api/guardrails/providers/<type>/test`
- `POST /api/guardrails/test` - test console (nothing logged)
- `GET /api/guardrails/events` - violations log

`POST /api/v1/chat` responses include a `guardrails` object (`mode`, `status`
verified / unverified / blocked / not_checked, `notes`, `sources`, `checks`).

## Error Codes

| Code | Description |
|------|-------------|
| 400 | Bad Request |
| 401 | Unauthorized |
| 403 | Forbidden |
| 404 | Not Found |
| 409 | Conflict |
| 422 | Validation Error |
| 500 | Internal Server Error |

## Rate Limiting

- Default: 60 requests per minute per user
- Authenticated users: 120 requests per minute
- Admin users: Unlimited

## Pagination

For list endpoints, use query parameters:
- `page` - Page number (default: 1)
- `per_page` - Items per page (default: 20, max: 100)

Example: `GET /api/queries/history?page=2&per_page=50`

---

## Saarthi Gateway

Saarthi as a service for other systems, and MCP servers as data sources.
Design: `docs/SAARTHI_GATEWAY_DESIGN.md`. Interactive reference: `/gateway/docs`.

### Authentication

Each user turns the Gateway on and creates personal API keys under
**Settings > Saarthi Gateway > Access**. Send a key as
`Authorization: Bearer sg_...`. A key acts as its owner: it sees only the
owner's data sources, with the same guardrails and model selection.
Scopes: `query` (ask questions), `read` (list/describe data sources, result rows),
`export` (Excel download). A key stops working when it is revoked or expires,
or when its owner turns the Gateway off. Keys are stored hashed and shown once.

`/api/v1/*` also accepts the app's own login token.

| Status | Meaning |
|---|---|
| 401 | No key, unknown/revoked/expired key, or the owner's Gateway is off |
| 403 | The key lacks the scope this endpoint needs |
| 429 | Rate limit (`GATEWAY_RATE_LIMIT` per key, default 60/min; `/chat` 20/min) |

### REST API (`/api/v1`)

| Endpoint | Scope | Purpose |
|---|---|---|
| `POST /api/v1/chat` | query | Ask a question. Body: `query` (required), `model`, `session_id`, `chat_history`, `system_instructions` |
| `GET /api/v1/datasources?type=` | read | Data sources visible to the key's owner (`database`, `file`, `api`, `mcp`) |
| `GET /api/v1/datasources/<type>/<id>` | read | What Saarthi knows about one source (tables/columns, documents, tools) |
| `GET /api/v1/results/<result_id>/rows?offset=&limit=` | read | Every row behind an answer, paged (limit up to 1000) |
| `GET /api/v1/results/<result_id>/export` | export | Every row behind an answer as `.xlsx` |

`POST /api/v1/chat` response adds, to the existing fields, `query_code` (Query
Logs entry, tagged channel `API`), `session_id` (send it back to continue),
`model`, and `result_id` / `result_row_count` (set when the answer has 2+ rows;
kept 7 days).

```bash
curl -X POST "https://<host>/api/v1/chat" \
  -H "Authorization: Bearer sg_..." -H "Content-Type: application/json" \
  -d '{"query": "Show revenue by region for last quarter"}'
```

### MCP server

Streamable HTTP at `http://<host>:5002/mcp` (docker-compose service
`gateway-mcp`; set `GATEWAY_MCP_URL` when published elsewhere), stateless,
JSON responses. Same API keys as the REST API. Tools: `ask_question`
(`question`, optional `session_id`; returns up to 50 rows inline plus
`result_id`), `list_data_sources`, `describe_data_source`, `get_result_rows`.
Questions are tagged channel `MCP` in Query Logs. Client setup snippets
(Claude Code, VS Code, Cursor, Claude Desktop) are on **Settings > Saarthi
Gateway > MCP**.

### Gateway settings (login token only)

| Endpoint | Purpose |
|---|---|
| `GET /api/gateway` | On/off, the user's keys (never the secrets), REST and MCP URLs |
| `PUT /api/gateway/settings` | `{"enabled": true\|false}` |
| `POST /api/gateway/keys` | `{"name", "scopes": [...], "expires_in_days": 1-730 or null}` -> `{"key", "secret"}` (the only time the secret is returned) |
| `DELETE /api/gateway/keys/<id>` | Revoke one of your keys |

### MCP Servers as data sources (login token)

Page: **Data Sources > Integrations > MCP Servers**. Saarthi connects over
Streamable HTTP, lists the server's tools, and offers the enabled ones to the
router's API track with their input schemas.

| Endpoint | Purpose |
|---|---|
| `GET /api/mcp-connectors` | Servers visible to the user (own + granted) |
| `POST /api/mcp-connectors/test` | Connect with form values and list tools; saves nothing |
| `POST /api/mcp-connectors` | Register: `name`, `server_url`, `description`, `auth_type` (`No Auth`, `Bearer Token`, `API Key`), `auth_header`, `auth_token`, optional `enabled_tools` |
| `PUT /api/mcp-connectors/<id>` | Change connection details (reconnects) |
| `PATCH /api/mcp-connectors/<id>` | `enabled_tools` and/or `status` (`Active`/`Inactive`) |
| `POST /api/mcp-connectors/<id>/sync` | Re-list tools (new tools are turned on) |
| `DELETE /api/mcp-connectors/<id>` | Remove |

Server URLs pass the same SSRF guard as REST connectors, tokens are encrypted
at rest, and each call is time-limited (30 s to connect and list, 60 s per tool call).


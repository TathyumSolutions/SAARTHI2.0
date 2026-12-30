"""
Builds each user's personal router config (not a shared file, and not
cached in any table - DatabaseConnection/ApiConnector/FileResource are the
single source of truth for MetaMind data) by introspecting:
1. This user's own + resource-mapped PostgreSQL database connections
   (falling back to the legacy DATABRIDGE_TARGET_* env vars if this user
   has none registered) -> DB datasource (SAP-style tables)
2. This user's own + resource-mapped API connectors (saarthi_resources_db,
   via the ApiConnector ORM model) -> API datasource
3. This user's own + resource-mapped spreadsheet-backed tables -> SPREADSHEET datasource
4. This user's own + resource-mapped documents in Qdrant -> FILES datasource
   (RAG document collection, filtered by metadata.document_code)

Features:
- Skips any datasource that is unreachable/missing instead of failing
"""

import os
import re
import json
import copy
import datetime

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
from langchain_core.messages import SystemMessage, HumanMessage
from app.services.llm_call_logger import tracked_invoke
from app.services.openai_models import openai_chat_model, openai_mini_model

try:
    from qdrant_client import QdrantClient
except ImportError:
    QdrantClient = None


# ============================================================
# CONFIG - Environment-driven DB credentials
# ============================================================

# The fallback database is external - no fallback to the app's own Postgres here. If DATABRIDGE_TARGET_HOST
# isn't set, the connect attempt below fails fast and is caught, same as
# any other unreachable/unconfigured datasource.
DB_CONFIG = {
    "host": os.getenv("DATABRIDGE_TARGET_HOST"),
    "port": os.getenv("DATABRIDGE_TARGET_PORT", "5432"),
    "dbname": os.getenv("DATABRIDGE_TARGET_DBNAME"),
    "user": os.getenv("DATABRIDGE_TARGET_USER"),
    "password": os.getenv("DATABRIDGE_TARGET_PASSWORD", ""),
}

QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "saarthi_unstructured")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _persist_metamind_summary(resource, summary_text):
    """
    Writes the AI-generated `metamind_summary` field on a resource (a
    DatabaseConnection, FileResource, or ApiConnector row) - kept separate
    from that resource's own user-editable `description`. No-ops if the
    text hasn't changed, so router config regeneration (which can run
    often) doesn't churn out no-op commits every time.
    """
    if not resource or resource.metamind_summary == summary_text:
        return
    from app import db
    resource.metamind_summary = summary_text
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"⚠️ Could not persist metamind_summary for {resource.__class__.__name__} id={getattr(resource, 'id', None)}: {e}")


def _apply_db_column_intelligence(tables: dict, connection=None) -> dict:
    """Adds a deterministic role/unit to every introspected DB column (see
    column_intelligence.profile_column), then the LLM column meanings
    stored for this connection by enrich_db_column_semantics(), if any -
    so the router, the SQL agent and the result combiner all see what a
    column means, not just its name and a handful of sample values."""
    from app.services.column_intelligence import apply_profiles, merge_semantics

    stored = ((getattr(connection, "config", None) or {}).get("column_semantics") or {}) if connection else {}
    for table_name, table_data in (tables or {}).items():
        columns = table_data.get("columns") or []
        apply_profiles(columns, row_count=table_data.get("row_count"))
        table_semantics = stored.get(table_name)
        if table_semantics and table_semantics.get("signature") == sorted(c.get("name") for c in columns):
            merge_semantics(columns, table_semantics)
    return tables


def enrich_db_column_semantics(connection, llm_invoke=None, max_tables: int = 40, stats=None) -> int:
    """For a PostgreSQL connection's last-introspected tables
    (schema_metadata), asks an LLM - once per table - what each column
    means, from its name, type, sample values and the table/connection
    descriptions. Stored on connection.config["column_semantics"] keyed by
    table, with the column-name signature it was made for (a table whose
    columns change is re-done, never mis-applied), and applied onto
    schema_metadata straight away. Run from Process; tables already done
    are skipped, so repeated runs cost nothing. Returns tables enriched."""
    from app import db
    from app.services.column_intelligence import enrich_table_semantics

    tables = copy.deepcopy(connection.schema_metadata or {})
    if not tables:
        return 0
    config = copy.deepcopy(connection.config or {})
    stored = config.get("column_semantics") or {}
    enriched = 0
    for table_name, table_data in list(tables.items())[:max_tables]:
        columns = table_data.get("columns") or []
        signature = sorted(c.get("name") for c in columns)
        if stored.get(table_name, {}).get("signature") == signature:
            continue
        sample_rows = []
        for i in range(5):
            row = {c["name"]: c["sample_values"][i]
                   for c in columns if i < len(c.get("sample_values") or [])}
            if row:
                sample_rows.append(row)
        semantics = enrich_table_semantics(
            table_name, columns, sample_rows,
            title=table_data.get("description") or "", context=connection.description or "",
            llm_invoke=llm_invoke,
        )
        if stats is not None:
            stats["attempted"] = stats.get("attempted", 0) + 1
        if not semantics.get("columns"):
            if stats is not None:
                stats["failed"] = stats.get("failed", 0) + 1
            continue
        stored[table_name] = {"signature": signature, "columns": semantics["columns"]}
        enriched += 1
    if not enriched:
        return 0
    config["column_semantics"] = stored
    connection.config = config
    connection.schema_metadata = _apply_db_column_intelligence(tables, connection)
    db.session.commit()
    return enriched


# These are Saarthi's own internal application tables - never show them
# to the AI as if they were customer/business data.
INTERNAL_SYSTEM_TABLES = {
    "charts", "reports", "audit_logs", "activities",
    "chat_sessions", "chat_messages", "database_connections",
    "datasources", "response_feedback", "model_configurations",
    "queries", "saved_queries", "app_users", "workspaces",
    "users", "user_resource_mapping", "alembic_version",
}


def _is_internal_table(table_name: str) -> bool:
    """
    True for Saarthi's own app tables (INTERNAL_SYSTEM_TABLES) plus any
    table named with a leading underscore - the convention for tables that
    exist as filler/housekeeping, not real business data. Without this,
    such a table shows up in the router's known-tables list like any other
    business table, inviting the SQL agent to consider joining/querying it
    for a question that has nothing to do with it.
    """
    return table_name in INTERNAL_SYSTEM_TABLES or table_name.startswith("_")


# ============================================================
# STEP 1: INTROSPECT the external SAP database -> DB datasource
# ============================================================

# Tables larger than this are still counted, but skipped for the
# per-column null/unique/sample profiling queries below, since those run
# roughly one full-table scan per column - fine for hundreds/thousands of
# rows, not something you want on a 50-million-row table every time a
# datasource is added. Raise/remove this if your tables are small and you
# always want full stats.
MAX_ROWS_FOR_COLUMN_PROFILING = 100_000


def _safe_fetchone(cur, conn, query, params=None, context="query"):
    try:
        cur.execute(query, params)
        return cur.fetchone()
    except Exception as e:
        conn.rollback()
        print(f"⚠️ [DB] Could not run {context}: {e}")
        return None


def _safe_fetchall(cur, conn, query, params=None, context="query"):
    try:
        cur.execute(query, params)
        return cur.fetchall()
    except Exception as e:
        conn.rollback()
        print(f"⚠️ [DB] Could not run {context}: {e}")
        return []


def introspect_databridge_db(db_config=None):
    """
    Connects to the external SAP database and pulls every table + column + simple
    description (derived from PostgreSQL comments if present, else generic),
    plus:
    - row_count: total rows in the table
    - constraints: primary key / foreign keys / unique columns
    - per column: data_type, nullable, unique_values, null_count, sample_values

    db_config, if given, overrides the module-level DB_CONFIG (which reads
    DATABRIDGE_TARGET_* from this process's own environment) - used to
    introspect one exact connection using its stored credentials
    directly rather than relying on env vars.

    Skips the connection attempt entirely (no error, just a quiet skip)
    when there's no host to even try - the DATABRIDGE_TARGET_* env-var
    fallback is a standalone/dev CLI convenience, not something a normal
    multi-tenant deployment configures, so a user with zero registered
    PostgreSQL connections would otherwise hit this on every single
    query: psycopg2.connect(host=None, ...) falls back to a local unix
    socket that doesn't exist in this container, logging a scary-looking
    "No such file or directory" warning for what's actually a completely
    normal, expected state (this user just hasn't connected a database).
    """
    effective_config = db_config or DB_CONFIG
    if not effective_config.get("host"):
        return None

    try:
        conn = psycopg2.connect(**effective_config, connect_timeout=5)
    except Exception as e:
        print(f"⚠️ [DB] Could not connect to the external SAP database: {e}")
        return None

    tables_out = {}
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            table_rows = _safe_fetchall(
                cur,
                conn,
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_type = 'BASE TABLE'
                ORDER BY table_name;
                """,
                context="table list query",
            )

            for row in table_rows:
                table_name = row["table_name"]

                if _is_internal_table(table_name):
                    continue

                comment_row = _safe_fetchone(
                    cur,
                    conn,
                    """
                    SELECT obj_description(
                        (quote_ident(%s))::regclass, 'pg_class'
                    ) AS comment;
                    """,
                    (table_name,),
                    context=f"table comment query for {table_name}",
                )
                description = (comment_row["comment"] if comment_row and comment_row["comment"]
                               else f"Table storing {table_name} records.")

                row_count_row = _safe_fetchone(
                    cur,
                    conn,
                    sql.SQL("SELECT COUNT(*) AS cnt FROM {};").format(sql.Identifier(table_name)),
                    context=f"row count for {table_name}",
                )
                row_count = row_count_row["cnt"] if row_count_row else None

                constraints = _get_table_constraints(cur, conn, table_name)

                col_rows = _safe_fetchall(
                    cur,
                    conn,
                    """
                    SELECT column_name, data_type, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = %s
                    ORDER BY ordinal_position;
                    """,
                    (table_name,),
                    context=f"column metadata for {table_name}",
                )

                columns = []
                should_profile = isinstance(row_count, int) and row_count is not None and row_count <= MAX_ROWS_FOR_COLUMN_PROFILING

                if not should_profile and isinstance(row_count, int):
                    print(f"ℹ️ [DB] Skipping column profiling for {table_name} because row_count={row_count} exceeds {MAX_ROWS_FOR_COLUMN_PROFILING}.")

                for col in col_rows:
                    col_name = col["column_name"]
                    col_type = col["data_type"]
                    nullable = col["is_nullable"] == "YES"
                    type_normalized = (col_type or "").lower()

                    if type_normalized in {"json", "jsonb"}:
                        unique_values = None
                        null_count = None
                        sample_values = []
                        profiling_note = "distinct count not supported for json/jsonb columns"
                    elif should_profile:
                        profiling_note = None
                        profile_row = _safe_fetchone(
                            cur,
                            conn,
                            sql.SQL(
                                "SELECT COUNT(DISTINCT {}) AS unique_values, "
                                "SUM(CASE WHEN {} IS NULL THEN 1 ELSE 0 END) AS null_count "
                                "FROM {};"
                            ).format(
                                sql.Identifier(col_name),
                                sql.Identifier(col_name),
                                sql.Identifier(table_name),
                            ),
                            context=f"profiling count for {table_name}.{col_name}",
                        )

                        if profile_row:
                            unique_values = profile_row["unique_values"]
                            null_count = profile_row["null_count"]
                        else:
                            unique_values = None
                            null_count = None

                        sample_rows = _safe_fetchall(
                            cur,
                            conn,
                            sql.SQL("SELECT {} FROM {} WHERE {} IS NOT NULL LIMIT 5;").format(
                                sql.Identifier(col_name),
                                sql.Identifier(table_name),
                                sql.Identifier(col_name),
                            ),
                            context=f"sample query for {table_name}.{col_name}",
                        )

                        sample_values = []
                        for sample_row in sample_rows:
                            value = sample_row.get(col_name)
                            if value is None:
                                continue
                            if not isinstance(value, (str, int, float, bool)):
                                value = str(value)
                            sample_values.append(value)
                    else:
                        unique_values = None
                        null_count = None
                        sample_values = []
                        profiling_note = None

                    column_entry = {
                        "name": col_name,
                        "data_type": col_type,
                        "nullable": nullable,
                        "unique_values": unique_values,
                        "null_count": null_count,
                        "sample_values": sample_values,
                    }

                    if profiling_note:
                        column_entry["profiling_note"] = profiling_note

                    columns.append(column_entry)

                tables_out[table_name] = {
                    "description": description,
                    "row_count": row_count,
                    "constraints": constraints,
                    "columns": columns
                }

    except Exception as e:
        print(f"⚠️ [DB] Error introspecting the external SAP database: {e}")
        return None
    finally:
        conn.close()

    if not tables_out:
        print("⚠️ [DB] No tables found in the external SAP database, skipping DB datasource.")
        return None

    print(f"✅ [DB] Found {len(tables_out)} tables in the external SAP database")
    return tables_out


def enrich_table_descriptions_with_llm(db_config, connection_description=None, stats=None):
    """
    For every table in this connection that has no real COMMENT ON TABLE
    (so introspect_databridge_db() above would otherwise fall back to a
    generic "Table storing X records."), asks an LLM to describe what it
    actually contains and writes that back as a real COMMENT ON TABLE -
    so introspect_databridge_db() picks it up like any hand-written
    comment on every future run, and the connection's own metamind_summary
    (built from these same per-table descriptions in
    _introspect_visible_databases) picks it up automatically the next
    time router config regenerates. No separate storage needed.

    connection_description is the user's own free-text description of
    this connection (e.g. "Our SAP ECC replica, standard tables") -
    passed to the LLM as a hint so it can recognize a standard schema
    (SAP, Salesforce, NetSuite, ...) from its own training knowledge and
    describe tables like MARA/VBAK/KNA1 by what they actually are in
    that system, not just guess blind from column names.

    Best-effort throughout: a table this DB user can't COMMENT ON (common
    for a read-only replica) just doesn't get a persisted description -
    it's skipped, never fails the whole run. Returns the number of
    tables successfully enriched.
    """
    try:
        conn = psycopg2.connect(**db_config, connect_timeout=5)
    except Exception as e:
        print(f"⚠️ [DB] Could not connect for table description enrichment: {e}")
        return 0

    model_name = openai_mini_model()
    llm = openai_chat_model(model_name, temperature=0.2, api_key=os.getenv("OPENAI_API_KEY"))
    enriched = 0

    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            table_rows = _safe_fetchall(
                cur, conn,
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                ORDER BY table_name;
                """,
                context="table list query (enrichment)",
            )

            for row in table_rows:
                table_name = row["table_name"]
                if _is_internal_table(table_name):
                    continue

                comment_row = _safe_fetchone(
                    cur, conn,
                    "SELECT obj_description((quote_ident(%s))::regclass, 'pg_class') AS comment;",
                    (table_name,),
                    context=f"table comment query for {table_name} (enrichment)",
                )
                if comment_row and comment_row["comment"]:
                    continue  # already has a real, human-written comment - never overwrite it

                col_rows = _safe_fetchall(
                    cur, conn,
                    """
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = %s
                    ORDER BY ordinal_position;
                    """,
                    (table_name,),
                    context=f"column list for {table_name} (enrichment)",
                )
                columns_desc = ", ".join(f"{c['column_name']} ({c['data_type']})" for c in col_rows)
                if not columns_desc:
                    continue

                hint = (
                    f"\n\nContext about this database, from whoever registered it: \"{connection_description}\""
                    if connection_description else ""
                )
                prompt = (
                    f"A database table is named \"{table_name}\" with columns: {columns_desc}.{hint}\n\n"
                    "If this table name matches a known standard schema you're aware of (e.g. SAP ECC/S4, "
                    "Salesforce, NetSuite, Workday, or another well-known ERP/CRM system's table naming "
                    "convention), identify it precisely using what you know about that system - name the "
                    "real-world module/entity it represents. Otherwise, infer plausibly from the table and "
                    "column names. Answer in exactly one sentence, plain business language, no preamble."
                )

                if stats is not None:
                    stats["attempted"] = stats.get("attempted", 0) + 1
                try:
                    response = tracked_invoke(
                        llm,
                        [
                            SystemMessage(content="You are a database documentation assistant that writes single-sentence table descriptions."),
                            HumanMessage(content=prompt),
                        ],
                        purpose="metamind.table_description", model_name=model_name, provider="openai",
                    )
                    description = (response.content or "").strip()
                except Exception as e:
                    print(f"⚠️ [DB] Could not generate a description for {table_name}: {e}")
                    if stats is not None:
                        stats["failed"] = stats.get("failed", 0) + 1
                        stats["error"] = str(e)
                    continue

                if not description:
                    continue

                try:
                    cur.execute(
                        sql.SQL("COMMENT ON TABLE {} IS %s;").format(sql.Identifier(table_name)),
                        (description,),
                    )
                    conn.commit()
                    enriched += 1
                except Exception as e:
                    conn.rollback()
                    print(f"⚠️ [DB] Could not write COMMENT ON TABLE for {table_name} (likely a read-only connection): {e}")

    except Exception as e:
        print(f"⚠️ [DB] Error during table description enrichment: {e}")
    finally:
        conn.close()

    print(f"✅ [DB] Enriched {enriched} table description(s) via LLM.")
    return enriched


def to_sql_agent_schema(db_tables: dict, relations: list = None) -> dict:
    """
    Converts introspect_databridge_db()'s output shape into the
    {"tables": {name: {"description", "columns": {col: {...}}, "foreign_keys"}},
     "relations": [...]}
    shape the LangGraph SQL agents (databridge_services/agents/*) expect -
    columns keyed by name rather than a list, and foreign keys flattened to
    "table.column" references. Used to feed those agents this specific
    user's own live-introspected schema instead of a static, global
    schema file.

    `relations` carries join keys inferred by _infer_db_relations() (see
    below) - relationships this database never declared as a real FK
    constraint but that column-name and/or sample-value evidence points
    to. QuerySenseAgent._foreign_keys_text() reads this alongside each
    table's declared `foreign_keys` so its SQL planner can find a join
    even when the schema itself was never annotated with one.
    """
    tables = {}
    for table_name, table_data in (db_tables or {}).items():
        columns = {
            col["name"]: {
                "type": col.get("data_type"),
                "nullable": col.get("nullable"),
                "example_values": col.get("sample_values", []),
                **({"lookup_hint": col["lookup_hint"]} if col.get("lookup_hint") else {}),
                **{k: col[k] for k in ("meaning", "role", "unit") if col.get(k)},
            }
            for col in table_data.get("columns", [])
        }
        foreign_keys = [
            {"column": fk["column"], "references": f"{fk['references_table']}.{fk['references_column']}"}
            for fk in (table_data.get("constraints") or {}).get("foreign_keys", [])
        ]
        tables[table_name] = {
            "description": table_data.get("description", ""),
            "columns": columns,
            "foreign_keys": foreign_keys,
        }
    return {"tables": tables, "relations": relations or []}


# ============================================================
# STEP 3.5: INFER JOIN KEYS THAT WERE NEVER DECLARED AS REAL FKs
# ============================================================

# Column names too generic to count as a cross-table relationship signal
# on their own - nearly every table has its own "id"/"code"/"name", so
# treating those as a match without sample-value confirmation would flag
# unrelated tables as joinable just because they both have a PK called
# "id". A compound name like "material_id" is specific enough to stand on
# its own.
_GENERIC_JOIN_COLUMN_NAMES = {
    "id", "code", "key", "name", "description", "value", "amount",
    "status", "type", "date", "createdat", "updatedat", "notes", "no",
}


def _normalize_join_column_name(name: str) -> str:
    """Lowercases and strips separators so 'Material_ID', 'material id',
    and 'MaterialId' all compare equal."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


# Trailing name tokens that mark a column as an identifier. Matched on whole
# tokens, not substrings: a substring test let "paid_date" (pa-ID-date) and
# "annotation" (anNOtation) through as join keys.
_JOIN_KEY_TOKENS = {"id", "code", "key", "num", "no", "number", "ref"}


def _name_tokens(col_name: str) -> list:
    """'material_ID' -> ['material', 'id']; 'customerId' -> ['customer', 'id']."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", col_name or "")
    return re.findall(r"[a-z0-9]+", spaced.lower())


def _looks_like_join_key(col_name: str) -> bool:
    """True when the column's name says it holds an id/code/key - its last
    word is one of _JOIN_KEY_TOKENS (material_id, po_number, customerId),
    or a single word ending in "id" (matid)."""
    tokens = _name_tokens(col_name)
    if not tokens:
        return False
    return tokens[-1] in _JOIN_KEY_TOKENS or (len(tokens) == 1 and tokens[0].endswith("id"))


def _is_key_column(table_data: dict, col: dict) -> bool:
    """Whether `col` identifies one row of its table, so another table's
    same-named column can reference it.

    A declared primary key or UNIQUE column always counts (this is what
    lets unannotated SAP-style names like MATNR join). Without one,
    profiling that shows every row holds a distinct non-null value counts
    too, but only for a column whose name also looks like an id - a column
    of unique phone numbers or e-mails is not a join key."""
    constraints = table_data.get("constraints") or {}
    name = col.get("name")
    if name in (constraints.get("primary_key") or []) or name in (constraints.get("unique_columns") or []):
        return True
    row_count = table_data.get("row_count")
    unique_values = col.get("unique_values")
    return (
        _looks_like_join_key(name)
        and isinstance(row_count, int) and row_count > 1
        and unique_values == row_count
        and not col.get("null_count")
    )


def _declared_fk_target(table_data: dict, col_name: str):
    """'(table, column)' a declared FK on col_name references, else None."""
    for fk in (table_data.get("constraints") or {}).get("foreign_keys", []) or []:
        if fk.get("column") == col_name and fk.get("references_table"):
            return (fk["references_table"], fk.get("references_column"))
    return None


def _sample_value_overlap(a: list, b: list):
    """Ratio of the smaller sample set that also appears in the other,
    case/whitespace-insensitive. None when either side has no samples to
    compare - kept distinct from a confirmed 0.0 overlap so callers don't
    treat "nothing to compare" as "confirmed unrelated"."""
    if not a or not b:
        return None
    set_a = {str(v).strip().lower() for v in a}
    set_b = {str(v).strip().lower() for v in b}
    if not set_a or not set_b:
        return None
    return len(set_a & set_b) / min(len(set_a), len(set_b))


def _infer_db_relations(db_tables: dict) -> list:
    """
    Finds likely join keys between DB tables that are NOT already declared
    as real foreign-key constraints. Many production databases (including
    ones this app connects to) don't enforce every logical relationship
    with a formal Postgres FK, so relying on _get_table_constraints() alone
    misses joins the SQL planner genuinely needs (e.g. an undeclared
    materials-to-valuation relationship joined only by convention, never by
    constraint) - QuerySenseAgent's "NAME THE METRIC" rule can only chase a
    foreign key it's actually told about.

    A candidate pair is accepted only when the two column names match once
    normalized, and the name is specific enough to mean something on its
    own (e.g. "material_id", not bare "id") - confidence "name_only",
    upgraded to "name+value" when sample values also overlap strongly
    (>= 50% of the smaller column's samples also appear in the other) -
    the strongest signal, name and data both agreeing.

    Sample-value overlap alone (no name match at all) used to also be
    accepted as a weaker "value_only" tier, but sample_values are only
    the first 5 non-null rows returned per column (see
    introspect_databridge_db), not a random sample - for any two ordinary
    small-integer surrogate-key columns (agent_id, branch_id, product_id,
    ...) that's overwhelmingly likely to be 1,2,3,4,5 on both sides
    regardless of whether the tables are related at all. In practice that
    flagged dozens of coincidental id-to-id "relations" between entirely
    unrelated tables (e.g. loan_products.product_id <-> branches.branch_id)
    that were confident-sounding enough to steer QuerySenseAgent into
    joining through the wrong table instead of the one the question
    actually needed. A name match is a real, language-level signal this
    sampling artifact can't fake, so it's now required.

    Returns a list of {"from_table", "from_column", "to_table",
    "to_column", "confidence", "inferred": True} dicts - kept structurally
    identical to a declared foreign_keys entry (see to_sql_agent_schema)
    but tagged `inferred` so downstream prompts/UI can tell a guessed join
    apart from a real constraint. Read-only: never mutates db_tables.
    """
    declared_pairs = set()
    for table_name, table_data in (db_tables or {}).items():
        for fk in (table_data.get("constraints") or {}).get("foreign_keys", []) or []:
            if fk.get("column") and fk.get("references_table") and fk.get("references_column"):
                declared_pairs.add(frozenset({
                    (table_name, fk["column"]),
                    (fk["references_table"], fk["references_column"]),
                }))

    tables = db_tables or {}
    # Only tables with no declared primary key at all (an unannotated
    # schema) fall back to a bare name match: there is nothing to tell a key
    # from a plain attribute.
    unannotated = {
        t for t, d in tables.items()
        if not (d.get("constraints") or {}).get("primary_key")
    }

    join_columns = []  # [(table_name, column_dict), ...]
    for table_name, table_data in tables.items():
        for col in table_data.get("columns", []) or []:
            if _looks_like_join_key(col.get("name", "")) or col.get("sample_values"):
                join_columns.append((table_name, col))

    relations = []
    seen_pairs = set()
    for i, (t1, c1) in enumerate(join_columns):
        for t2, c2 in join_columns[i + 1:]:
            if t1 == t2:
                continue
            pair_key = frozenset({(t1, c1["name"]), (t2, c2["name"])})
            if pair_key in declared_pairs or pair_key in seen_pairs:
                continue

            n1 = _normalize_join_column_name(c1.get("name", ""))
            n2 = _normalize_join_column_name(c2.get("name", ""))
            name_match = bool(n1) and n1 == n2 and n1 not in _GENERIC_JOIN_COLUMN_NAMES
            if not name_match:
                continue

            # Two columns that both reference the same parent through a
            # declared FK (agents.branch_id and loans.branch_id ->
            # branches) are siblings, not a relation: joining them directly
            # pairs every agent with every loan of that branch. The real
            # path goes through the parent table or a bridge table.
            target1 = _declared_fk_target(tables[t1], c1["name"])
            target2 = _declared_fk_target(tables[t2], c2["name"])
            if target1 and target1 == target2:
                continue

            # One side has to identify a single row (a primary key, a UNIQUE
            # column, or a column profiled as unique with an id-like name).
            # Two non-key columns sharing a name - order_date, unit_price,
            # category, mobile - join many rows to many rows and describe no
            # relationship. Unannotated tables keep the bare name match, but
            # only for id-like names.
            key1 = _is_key_column(tables[t1], c1)
            key2 = _is_key_column(tables[t2], c2)
            if not (key1 or key2):
                if not ({t1, t2} & unannotated and _looks_like_join_key(c1["name"])):
                    continue

            overlap = _sample_value_overlap(c1.get("sample_values"), c2.get("sample_values"))
            # A UNIQUE attribute that is not the primary key (pan_number,
            # gstin) needs the sample values to agree before it is trusted:
            # customers.gstin and suppliers.gstin share a name, and both are
            # unique, but hold different companies.
            pk1 = c1["name"] in ((tables[t1].get("constraints") or {}).get("primary_key") or [])
            pk2 = c2["name"] in ((tables[t2].get("constraints") or {}).get("primary_key") or [])
            if not (pk1 or pk2) and not _looks_like_join_key(c1["name"]) and not overlap:
                continue

            confidence = "name+value" if overlap is not None and overlap >= 0.5 else "name_only"

            # Point the relation at the key side, FK-style
            # (referencing.column -> key_table.column).
            if key1 and not key2:
                (t1, c1), (t2, c2) = (t2, c2), (t1, c1)

            seen_pairs.add(pair_key)
            relations.append({
                "from_table": t1, "from_column": c1["name"],
                "to_table": t2, "to_column": c2["name"],
                "confidence": confidence, "inferred": True,
            })

    return relations


def _get_table_constraints(cur, conn, table_name):
    """
    Returns primary key, foreign key, and unique constraint info for one
    table, using Postgres's own information_schema (same trusted catalog
    source as everything else in this file - no user input involved).
    """
    constraints = {"primary_key": [], "foreign_keys": [], "unique_columns": []}

    try:
        primary_rows = _safe_fetchall(
            cur,
            conn,
            """
            SELECT kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.table_schema = kcu.table_schema
            WHERE tc.constraint_type = 'PRIMARY KEY'
              AND tc.table_name = %s AND tc.table_schema = 'public';
            """,
            (table_name,),
            context=f"primary key lookup for {table_name}",
        )
        constraints["primary_key"] = [r["column_name"] for r in primary_rows]

        foreign_rows = _safe_fetchall(
            cur,
            conn,
            """
            SELECT
                kcu.column_name AS column,
                ccu.table_name AS references_table,
                ccu.column_name AS references_column
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.table_schema = kcu.table_schema
            JOIN information_schema.constraint_column_usage ccu
              ON tc.constraint_name = ccu.constraint_name
             AND tc.table_schema = ccu.table_schema
            WHERE tc.constraint_type = 'FOREIGN KEY'
              AND tc.table_name = %s AND tc.table_schema = 'public';
            """,
            (table_name,),
            context=f"foreign key lookup for {table_name}",
        )
        constraints["foreign_keys"] = [
            {
                "column": r["column"],
                "references_table": r["references_table"],
                "references_column": r["references_column"],
            }
            for r in foreign_rows
        ]

        unique_rows = _safe_fetchall(
            cur,
            conn,
            """
            SELECT kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.table_schema = kcu.table_schema
            WHERE tc.constraint_type = 'UNIQUE'
              AND tc.table_name = %s AND tc.table_schema = 'public';
            """,
            (table_name,),
            context=f"unique constraint lookup for {table_name}",
        )
        constraints["unique_columns"] = [r["column_name"] for r in unique_rows]

    except Exception as e:
        print(f"⚠️ [DB] Could not fetch constraints for {table_name}: {e}")

    return constraints


# ============================================================
# STEP 2: INTROSPECT saarthi_resources_db -> API datasource (DYNAMIC)
# ============================================================

def _visible_resource_ids(user_id, resource_type):
    """
    IDs of resources of the given type visible to this user - their own,
    plus anything explicitly granted via Resource Mapping. Same "own +
    granted" rule used everywhere else in the app; nothing is auto-shared
    just for sharing a company_code.
    """
    from app.models.resource_mapping import ResourceMapping

    granted = {
        m.resource_id for m in ResourceMapping.query.filter_by(
            resource_type=resource_type, user_id=user_id
        ).all()
    }
    return granted


def _visible_filter(model, user_id, resource_type, chat_session_id=None):
    """
    The one "own + granted" visibility rule every resource introspection
    below shares - shared resources this user created or was granted via
    Resource Mapping, plus (only when a chat_session_id is given) their own
    session-local uploads from that exact chat session. See
    app/models/resource_scope.py.
    """
    from app.models.resource_scope import visibility_filter
    return visibility_filter(model, user_id, _visible_resource_ids(user_id, resource_type), chat_session_id)


def visible_document_codes(user_id, chat_session_id=None):
    """
    document_code values for uploaded files visible to this user - their
    own uploads, plus anything explicitly granted via Resource Mapping,
    plus files attached in the chat session `chat_session_id` (if given).
    Same rule as introspect_api_db/introspect_spreadsheets; used to scope
    both the FILES status shown in the router config and the actual Qdrant
    retrieval in llm_service.answer_from_docs, so a document uploaded by
    (or not shared with) another user - or attached in a different chat -
    never surfaces in this user's answers.
    """
    from app.models.file_resource import FileResource, rag_document_filter

    # Spreadsheet rows are served by their linked Excel connections, not
    # Qdrant - see file_processing_service.py.
    resources = FileResource.query.filter(
        _visible_filter(FileResource, user_id, 'file', chat_session_id),
        rag_document_filter(),
    ).all()
    return [r.document_code for r in resources]


def _introspect_visible_databases(user_id, sap_db_config=None):
    """
    Introspects the external SAP-style database(s) this user can actually
    see - their own PostgreSQL database connections plus any granted via
    Resource Mapping (same "own + granted" rule as everywhere else),
    merging their tables into one DB datasource.

    If sap_db_config is given explicitly, it's used as-is instead (see
    introspect_databridge_db's docstring) - this is how the Process button
    asks for one *specific* connection to be (re)introspected right after
    testing it, without this broader
    per-user lookup. Every other caller (creating/updating/deleting a
    connection, resource mapping changes, file uploads, etc.) doesn't know
    - and shouldn't need to know - which connection to use, so they rely
    on this lookup instead of passing sap_db_config themselves.

    Falls back to the legacy DATABRIDGE_TARGET_* env vars (via
    introspect_databridge_db(None)) only if this user has no PostgreSQL
    connection registered at all - the standalone/dev CLI use case
    documented on DB_CONFIG above.
    """
    if sap_db_config is not None:
        return introspect_databridge_db(sap_db_config)

    connections = _visible_postgresql_connections(user_id)
    if not connections:
        return introspect_databridge_db(None)

    from app import db

    merged_tables = {}
    for connection in connections:
        config = _connection_to_db_config(connection)
        conn_error = _test_postgres_connectivity(config)
        if conn_error:
            connection.status = 'error'
            connection.error_message = conn_error
            db.session.commit()
            continue

        tables = introspect_databridge_db(config)
        if connection.status == 'error':
            connection.status = 'connected'
        connection.error_message = None
        if tables:
            _apply_db_column_intelligence(tables, connection)
            # Cache the raw (pre-description-merge) shape so
            # _load_cached_visible_databases() can apply this connection's
            # *current* description at read time, same as the live path
            # below does - a description edited later without
            # re-introspecting still shows up correctly from cache.
            connection.schema_metadata = copy.deepcopy(tables)
        db.session.commit()

        if tables:
            summary_text = "; ".join(
                f"{name} ({t.get('row_count')} rows): {t.get('description', '')}".strip()
                for name, t in tables.items()
            )
            _persist_metamind_summary(connection, summary_text)

            if connection.description:
                for table_data in tables.values():
                    table_data["description"] = f"{connection.description} — {table_data.get('description', '')}".strip(" —")
            merged_tables.update(tables)

    return merged_tables or None


def _load_cached_visible_databases(user_id):
    """
    Query-time counterpart to _introspect_visible_databases(): same "own +
    resource-mapped" PostgreSQL connections, but reads each connection's
    schema_metadata (captured the last time it was actually introspected -
    create/update/test/Process, or a resource-mapping change) instead of
    re-scanning the live database. Used by generate_router_config() when
    called for routing an actual question, so answering a query never pays
    for a fresh COUNT(*) + per-column profiling pass over every visible
    table just to route it - that scan already ran, and was persisted,
    the last time this connection was (re)introspected.

    A connection that has never been introspected yet (schema_metadata
    still None, e.g. just created and not yet tested/saved) simply
    contributes no tables here until that first introspection happens -
    it doesn't fall back to a live scan.

    Doesn't touch connection.status/error_message - that's connection
    health, established by the explicit test/introspect flows, not
    something query-time routing should silently overwrite.
    """
    connections = _visible_postgresql_connections(user_id)
    if not connections:
        return introspect_databridge_db(None)

    merged_tables = {}
    for connection in connections:
        cached = connection.schema_metadata
        if not cached:
            continue

        tables = _apply_db_column_intelligence(copy.deepcopy(cached), connection)
        if connection.description:
            for table_data in tables.values():
                table_data["description"] = f"{connection.description} — {table_data.get('description', '')}".strip(" —")
        merged_tables.update(tables)

    return merged_tables or None


def _test_postgres_connectivity(db_config):
    """
    Cheap standalone reachability check for a PostgreSQL connection, used
    only to attribute a connection failure to the specific DatabaseConnection
    row it came from. introspect_databridge_db() deliberately swallows its
    own connect failures and returns None instead of raising - that's the
    right call for its other two callers (the legacy env-var CLI fallback
    and the explicit sap_db_config passthrough used by the agentic process
    route, which already does its own error handling) - but it means a
    failed connection inside the per-connection loop above used to vanish
    silently, leaving a stale/incorrect status on the connection (e.g. still
    "connected" after the DB became unreachable). Returns the error message
    string on failure, or None if the connection is reachable.
    """
    try:
        conn = psycopg2.connect(**db_config, connect_timeout=5)
        conn.close()
        return None
    except Exception as e:
        return str(e)


def _visible_postgresql_connections(user_id):
    """PostgreSQL DatabaseConnection rows visible to this user - own + resource-mapped.
    Shared only: a chat's attach button never creates a live database
    connection, only files and Excel/CSV uploads."""
    from app.models.database_connection import DatabaseConnection

    return DatabaseConnection.query.filter(
        DatabaseConnection.type == 'PostgreSQL',
        _visible_filter(DatabaseConnection, user_id, 'database'),
    ).all()


def _connection_to_db_config(connection):
    from app.utils.crypto import decrypt
    return {
        "host": connection.host,
        "port": connection.port or 5432,
        "dbname": connection.database,
        "user": connection.username,
        "password": decrypt(connection.password) if connection.password else "",
    }


def resolve_query_execution_config(user_id):
    """
    Connection config to actually RUN generated SQL against for this user -
    not just introspect for schema. Picks this user's first visible
    PostgreSQL connection (own + resource-mapped); returns None if they
    have none registered, in which case the caller should fall back to its
    own default (e.g. the app's own database, for local/dev use).

    Only a single connection is supported here for now - if a user has
    multiple PostgreSQL connections, their combined schema is still shown.
    (introspect_databridge_db can merge tables across connections; query
    execution against a specific one of several cannot yet, since nothing
    tracks which connection a given table actually came from once the two
    schemas are merged.) This matches the existing "still global for now"
    caveat on the external SAP-style database.
    """
    connections = _visible_postgresql_connections(user_id)
    if not connections:
        return None
    return _connection_to_db_config(connections[0])


def introspect_api_db(user_id, chat_session_id=None):
    """
    API connectors visible to this specific user - their own, plus any
    explicitly granted via Resource Mapping, plus any local to the chat
    session `chat_session_id` (if given).
    """
    from app.models.api_connector import ApiConnector
    from app.utils.redaction import redact_secrets

    tools = ApiConnector.query.filter(
        _visible_filter(ApiConnector, user_id, 'api', chat_session_id),
        ApiConnector.status == 'Active',
    ).all()

    if not tools:
        print(f"⚠️ [API] No API tools visible to user {user_id}, skipping API datasource.")
        return None

    tools_out = []
    for tool in tools:
        description = redact_secrets(tool.api_description) or f"API integration: {tool.integration_name}"
        method = tool.method
        endpoint = redact_secrets(tool.endpoint)
        _persist_metamind_summary(tool, f"{method} {endpoint} — {description}".strip(" —"))
        tools_out.append({
            "name": tool.integration_name,
            "description": description,
            "method": method,
            "endpoint": endpoint,
        })

    print(f"✅ [API] Found {len(tools_out)} API tool(s) visible to user {user_id}")
    return tools_out


# ============================================================
# STEP 3: INTROSPECT Qdrant -> FILES datasource
# ============================================================

def introspect_qdrant(user_id, chat_session_id=None):
    """
    Confirms Qdrant collection metrics to verify active uploads visible to
    this specific user - their own uploads plus anything explicitly
    granted via Resource Mapping (see visible_document_codes). Points
    belonging to other users'/companies' documents are never counted here,
    so the router never even reports them as "available" to this user.
    """
    if QdrantClient is None:
        print("⚠️ [FILES] qdrant_client not installed, skipping FILES datasource.")
        return None

    doc_codes = visible_document_codes(user_id, chat_session_id)
    if not doc_codes:
        print(f"⚠️ [FILES] No documents visible to user {user_id}, skipping FILES datasource.")
        return None

    try:
        from qdrant_client.http import models as qmodels

        client = QdrantClient(url=QDRANT_URL, timeout=5)
        collections = client.get_collections().collections
        names = [c.name for c in collections]

        if QDRANT_COLLECTION not in names:
            print(f"⚠️ [FILES] Collection '{QDRANT_COLLECTION}' not found in Qdrant, skipping.")
            return None

        visibility_filter = qmodels.Filter(
            must=[
                qmodels.FieldCondition(
                    key="metadata.document_code",
                    match=qmodels.MatchAny(any=doc_codes),
                )
            ]
        )

        # Count chunks by type (text / table / image) so the router knows
        # what kind of content is actually available in FILES - scoped to
        # this user's own/granted documents only, never the whole collection.
        chunk_type_counts = {"text": 0, "table": 0, "image": 0, "other": 0}
        points_count = 0
        next_offset = None
        while True:
            points, next_offset = client.scroll(
                collection_name=QDRANT_COLLECTION,
                scroll_filter=visibility_filter,
                limit=500,
                offset=next_offset,
                with_payload=True,
                with_vectors=False,
            )
            points_count += len(points)
            for point in points:
                payload = point.payload or {}
                chunk_type = payload.get("chunk_type")

                # Backward-compatible fallback for older points without chunk_type.
                if not chunk_type:
                    source = str(payload.get("source", "")).lower()
                    if "table" in source:
                        chunk_type = "table"
                    elif "image" in source:
                        chunk_type = "image"
                    else:
                        chunk_type = "text"

                chunk_type = str(chunk_type).lower()
                if chunk_type not in chunk_type_counts:
                    chunk_type = "other"
                chunk_type_counts[chunk_type] += 1

            if next_offset is None:
                break

        if points_count == 0:
            print(f"⚠️ [FILES] No indexed chunks visible to user {user_id}, skipping FILES datasource.")
            return None

        # metamind_summary for files is a content-aware topic summary set
        # once at Process time (see datasource_routes.process_unstructured_file
        # / llm_service.process_to_embeddings) - this function only ever sees
        # chunk counts, not text, and runs on every router config rebuild, so
        # it must never overwrite that summary with anything derived here. It
        # must, however, actually be *read* into the routing menu below - the
        # whole point of generating it was to give the router real content to
        # route on instead of a generic "Uploaded pdf file." placeholder.
        from app.models.file_resource import FileResource
        documents = []
        for r in FileResource.query.filter(FileResource.document_code.in_(doc_codes)).all():
            auto_description = r.metamind_summary or f"Uploaded {r.file_type or 'file'}."
            description = f"{r.description} — {auto_description}".strip(" —") if r.description else auto_description
            documents.append({
                "document_code": r.document_code,
                "name": r.file_name,
                "description": description,
                "status": r.status or "uploaded",
                # Attached in this very chat - see build_routing_menu's
                # rule about "this file"/"attached" questions.
                **({"attached_in_this_chat": True} if r.is_session_local else {}),
            })

        print(f"✅ [FILES] Qdrant collection '{QDRANT_COLLECTION}' has {points_count} points visible to user {user_id}: {chunk_type_counts}")
        return {
            "collection": QDRANT_COLLECTION,
            "points_count": points_count,
            "chunk_type_breakdown": chunk_type_counts,
            "documents": documents,
        }

    except Exception as e:
        print(f"⚠️ [FILES] Could not connect to Qdrant: {e}")
        return None


# ============================================================
# STEP 3.5: INTROSPECT spreadsheet-backed tables -> SPREADSHEET datasource
# ============================================================

def _sync_spreadsheet_connection_records(connections_by_id: dict, tables_by_connection: dict) -> None:
    """Keeps each visible Excel connection's own database row honest:
    - schema_metadata mirrors its tables' metadata (columns, original
      headers, types, units, roles, meanings, sample values, notes) -
      previously only a PostgreSQL connection ever had this filled in, and
      an Excel connection's schema lived solely in a JSON file on disk;
    - a connection with no table left behind it (its uploaded file/manifest
      entry is gone, e.g. the uploads volume wasn't kept across a rebuild)
      is marked status='error' with a re-upload message, instead of sitting
      there with an empty description/summary looking like it's fine.
    Only writes when something actually changed."""
    from app import db
    from app.services.spreadsheet_service import schema_metadata_for

    missing_message = "The uploaded file for this connection is missing. Please delete this connection and re-upload the file."
    changed = False
    for connection_id, connection in connections_by_id.items():
        if (connection.type or '').lower() != 'excel':
            continue
        tables = tables_by_connection.get(connection_id)
        if tables:
            metadata = schema_metadata_for(tables)
            if connection.schema_metadata != metadata:
                connection.schema_metadata = metadata
                changed = True
            if connection.status == 'error' and connection.error_message == missing_message:
                connection.status = 'connected'
                connection.error_message = None
                changed = True
        elif connection.status != 'error' or connection.error_message != missing_message:
            connection.status = 'error'
            connection.error_message = missing_message
            connection.metamind_summary = "No data available - the uploaded file is missing and needs to be re-uploaded."
            changed = True
    if changed:
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print(f"⚠️ [SPREADSHEET] Could not update spreadsheet connection records: {e}")


def introspect_spreadsheets(user_id, chat_session_id=None):
    """
    Reads the Parquet-backed table manifest (spreadsheet_service.py) - not
    a database - for Excel/CSV uploads that deliberately never got written
    into Postgres. Mirrors the DB datasource's shape closely enough that
    the router prompt and the SPREADSHEET query path can both work off it.
    Only tables from a database_connections row (Excel uploads create one
    per file) visible to this user - own or resource-mapped - are included.
    """
    try:
        from app.services.spreadsheet_service import list_all_tables
    except Exception as e:
        print(f"⚠️ [SPREADSHEET] Could not import spreadsheet_service: {e}")
        return None

    try:
        tables = list_all_tables()
    except Exception as e:
        print(f"⚠️ [SPREADSHEET] Could not read spreadsheet manifest: {e}")
        return None

    from app.models.database_connection import DatabaseConnection
    connections_by_id = {
        conn.id: conn for conn in DatabaseConnection.query.filter(
            _visible_filter(DatabaseConnection, user_id, 'database', chat_session_id)
        ).all()
    }
    visible_connection_ids = set(connections_by_id.keys())

    tables_out = {}
    summary_parts_by_connection = {}
    tables_by_connection = {}
    for table in tables or []:
        connection_id = table.get("connection_id")
        if connection_id not in visible_connection_ids:
            continue
        tables_by_connection.setdefault(connection_id, []).append(table)
        auto_description = table.get("description") or f"Spreadsheet table storing {table['table']} records."
        summary_parts_by_connection.setdefault(connection_id, []).append(
            f"{table['table']} ({table.get('row_count')} rows): {auto_description}"
        )

        description = auto_description
        custom_description = connections_by_id[connection_id].description
        if custom_description:
            description = f"{custom_description} — {description}".strip(" —")
        tables_out[table["table"]] = {
            "description": description,
            "row_count": table.get("row_count"),
            "columns": table.get("columns", []),
            **({"notes": table["notes"]} if table.get("notes") else {}),
            **({"attached_in_this_chat": True} if connections_by_id[connection_id].is_session_local else {}),
        }

    for connection_id, parts in summary_parts_by_connection.items():
        _persist_metamind_summary(connections_by_id[connection_id], "; ".join(parts))

    _sync_spreadsheet_connection_records(connections_by_id, tables_by_connection)

    if not tables_out:
        print(f"⚠️ [SPREADSHEET] No spreadsheet-backed tables visible to user {user_id}.")
        return None

    print(f"✅ [SPREADSHEET] Found {len(tables_out)} spreadsheet-backed table(s) visible to user {user_id}.")
    return tables_out


# ============================================================
# STEP 3.6: CROSS-REFERENCE DB columns against spreadsheet lookup tables
# ============================================================

# A spreadsheet column with more distinct values than this isn't a code/
# lookup column (e.g. free-text notes, IDs) - skip it so a huge accidental
# overlap never gets treated as a lookup relationship.
MAX_LOOKUP_COLUMN_VALUES = 200


def _attach_lookup_hints(db_tables: dict, spreadsheet_tables: dict) -> None:
    """
    Mutates db_tables in place: for every DB column that has sample_values,
    checks whether those values are actually a code column translated by
    one of this user's uploaded spreadsheet lookup tables (e.g. a
    products.group_code column's sample values ['RM01', 'RM02', ...]
    exactly matching an uploaded group_lookup sheet's group_code column).
    When found, records a "lookup_hint" on that column so
    data_source_finaliser.py can resolve a business term (e.g. "copper")
    against the matching spreadsheet table's other columns *before* a SQL
    question ever reaches the SQL-generating agents - instead of those
    agents inventing a column that was never in the DB schema (e.g. a
    "region" column that only ever existed as a spreadsheet lookup).

    Deliberately an exact-value-overlap check, not fuzzy or LLM-driven:
    a code like "RM03" is unambiguous, and guessing wrong here would
    silently point the finaliser at the wrong lookup table. Only runs
    against db_tables/spreadsheet_tables already scoped to one user by
    the caller (generate_router_config), never across users.
    """
    if not db_tables or not spreadsheet_tables:
        return

    from app.services import spreadsheet_service

    # table_name -> column_name -> set of every actual value in that
    # column, loaded once. These are small lookup tables (a handful to a
    # few hundred rows), so loading them whole is cheap and gives an exact
    # match instead of comparing against only a handful of samples.
    lookup_value_sets = {}
    for table_name in spreadsheet_tables.keys():
        try:
            df = spreadsheet_service.get_table_df(table_name)
        except Exception as e:
            print(f"⚠️ [LOOKUP] Could not load spreadsheet table '{table_name}' for lookup matching: {e}")
            continue
        lookup_value_sets[table_name] = {
            col: {str(v).strip().lower() for v in df[col].dropna().unique()}
            for col in df.columns
        }

    for table_name, table_info in db_tables.items():
        for column in table_info.get("columns", []):
            sample = column.get("sample_values") or []
            if not sample:
                continue
            sample_set = {str(v).strip().lower() for v in sample}

            for lookup_table, cols in lookup_value_sets.items():
                match = None
                for lookup_col, values in cols.items():
                    if not values or len(values) > MAX_LOOKUP_COLUMN_VALUES:
                        continue  # not a small code column - skip (e.g. free-text notes)
                    if sample_set <= values:  # every sampled DB value is a real code in this lookup column
                        match = lookup_col
                        break
                if match:
                    column["lookup_hint"] = {
                        "lookup_table": lookup_table,
                        "code_column": match,
                        "label_columns": [
                            c["name"] for c in spreadsheet_tables[lookup_table].get("columns", [])
                            if c["name"] != match
                        ],
                    }
                    break  # first matching lookup table wins - good enough, avoids ambiguous double-hints


# ============================================================
# STEP 4: BUILD THE ROUTING MENU JSON
# ============================================================

def build_routing_menu(db_tables, api_tools, files_info, spreadsheet_tables=None):
    """
    Assembles the contextual schema payload mapping active nodes.
    """
    datasources = {}

    if db_tables:
        datasources["DB"] = {
            "description": "Use when query needs structured data, row counts, calculations, filters, aggregations, or specific column values from business database tables.",
            "trigger_keywords": ["how many", "list", "show", "count", "total", "sum", "average", "top", "find", "fetch", "records", "entries"],
            "example_queries": [
                "Show top 5 materials",
                "How many customers are in Germany?",
                "Total invoice amount for last month",
                "List all sales orders"
            ],
            "tables": db_tables
        }

    if files_info:
        datasources["FILES"] = {
            "description": "Use when query asks for explanations, policies, summaries, company information, documentation content, or any textual knowledge stored in uploaded documents.",
            "trigger_keywords": ["what is", "explain", "describe", "tell me about", "who is", "where is", "what does", "summarize", "policy", "process", "company"],
            "example_queries": [
                "What is the company name?",
                "Explain the procurement process",
                "What does the company do?",
                "Where is the headquarters?",
                "Summarize the uploaded document"
            ],
            "vector_store_info": files_info
        }

    if api_tools:
        datasources["API"] = {
            "description": "Use when query needs real-time data, live statuses, or explicitly matches any available integration capabilities listed in registered_tools below.",
            "trigger_keywords": ["real-time", "live", "current status", "api", "endpoint", "connection", "integration", "latest", "lookup", "fetch external"],
            "example_queries": [
                "What is the current stock price?",
                "Check the API connection status",
                "Get live data from the endpoint",
                "What does the API return for this request?"
            ],
            "registered_tools": api_tools
        }

    if spreadsheet_tables:
        datasources["SPREADSHEET"] = {
            "description": "Use when query needs data from an uploaded Excel or CSV file (not the main business database). These tables live outside Postgres as separate spreadsheet-backed tables and are queried with a Python/pandas-based path, never SQL.",
            "trigger_keywords": ["excel", "csv", "spreadsheet", "sheet", "workbook", "uploaded file"],
            "example_queries": [
                "Show player performance from the uploaded sheet",
                "Total sales in the Q1 spreadsheet",
                "How many rows are in the excel file?"
            ],
            "tables": spreadsheet_tables
        }

    routing_rules = {
        "rule_1": "If query mentions table names or columns shown under DB.tables -> always choose DB",
        "rule_2": "If query has count/sum/list/show/how many -> prefer DB",
        "rule_3": "If query asks what/why/explain/describe and matches FILES content -> prefer FILES",
        "rule_4": "If query asks for live/real-time data or matches a registered_tools name/description under API -> always choose API",
        "rule_5": "If query could match more than one active datasource -> return all matching ones, e.g. [\"DB\", \"FILES\"]",
        "rule_6": "When in doubt between DB and FILES -> prefer FILES",
        "rule_7": "If query mentions table names or columns shown under SPREADSHEET.tables, or explicitly refers to an uploaded excel/csv/spreadsheet file -> always choose SPREADSHEET",
        "rule_8": "Entries marked attached_in_this_chat were attached by the user in this conversation - if the query says 'this file', 'the attached document/sheet', 'the file I uploaded' or similar, choose the datasource holding those entries (FILES for documents, SPREADSHEET for excel/csv) and prefer them over other entries",
        "output_format": "Return ONLY a JSON array. Example: [\"DB\"] or [\"FILES\"] or [\"API\"] or [\"SPREADSHEET\"] or [\"DB\", \"FILES\"]"
    }

    menu = {
        "routing_menu": {
            "instructions": "Analyze the user query carefully. Select ONE or MORE datasources from the list below. Return ONLY a valid JSON array like: [\"DB\"] or [\"FILES\"] or [\"API\"] or [\"DB\", \"FILES\"]",
            "datasources": datasources,
            "routing_rules": routing_rules,
            "generated_at": datetime.datetime.utcnow().isoformat() + "Z"
        }
    }
    return menu


# ============================================================
# MAIN ENTRYPOINT
# ============================================================

def build_routing_menu_summary(menu: dict) -> dict:
    """
    Strips the full routing menu down to names + descriptions only -
    no data_type, nullable, unique_values, null_count, sample_values,
    row_count, or constraints. Used as a smaller, faster-to-scan config
    for lightweight routing/UI purposes. Structure mirrors the full menu
    so downstream consumers can treat it the same way.
    """
    full_datasources = menu.get("routing_menu", {}).get("datasources", {})
    summary_datasources = {}

    if "DB" in full_datasources:
        summary_tables = {}
        for table_name, table_data in full_datasources["DB"].get("tables", {}).items():
            summary_tables[table_name] = {
                "description": table_data.get("description", ""),
                "columns": [col.get("name") for col in table_data.get("columns", [])]
            }
        summary_datasources["DB"] = {
            "description": full_datasources["DB"].get("description", ""),
            "tables": summary_tables
        }

    if "FILES" in full_datasources:
        vs_info = full_datasources["FILES"].get("vector_store_info", {})
        summary_datasources["FILES"] = {
            "description": full_datasources["FILES"].get("description", ""),
            "collection": vs_info.get("collection", ""),
            "points_count": vs_info.get("points_count", 0),
            "documents": [
                {"document_code": d.get("document_code"), "name": d.get("name"), "description": d.get("description")}
                for d in vs_info.get("documents", [])
            ]
        }

    if "API" in full_datasources:
        summary_datasources["API"] = {
            "description": full_datasources["API"].get("description", ""),
            "registered_tools": [
                {"name": t.get("name"), "description": t.get("description", "")}
                for t in full_datasources["API"].get("registered_tools", [])
            ]
        }

    if "SPREADSHEET" in full_datasources:
        summary_tables = {}
        for table_name, table_data in full_datasources["SPREADSHEET"].get("tables", {}).items():
            summary_tables[table_name] = {
                "description": table_data.get("description", ""),
                "columns": [col.get("name") for col in table_data.get("columns", [])]
            }
        summary_datasources["SPREADSHEET"] = {
            "description": full_datasources["SPREADSHEET"].get("description", ""),
            "tables": summary_tables
        }

    return {
        "routing_menu_summary": {
            "datasources": summary_datasources,
            "generated_at": menu.get("routing_menu", {}).get("generated_at")
        }
    }


def generate_router_config(user_id, sap_db_config=None, use_cached_metadata=False, chat_session_id=None):
    """
    Builds this specific user's router config - which datasources/tables/
    API tools/spreadsheets the smart router considers when answering their
    questions. Never cached in a shared table, so two users never see each
    other's private resources through routing, and every datasource here
    reflects only what this user created or was granted right now, not a
    stale snapshot of *which resources are visible*.

    use_cached_metadata controls how the DB datasource's *schema* (tables/
    columns/row counts) is obtained, not resource visibility:
    - False (default): live introspection - connects to each visible
      PostgreSQL connection and re-runs COUNT(*) plus per-column
      null/unique/sample profiling. Used by callers that just changed
      something about a connection and need router config to reflect it
      immediately (create/update/delete a connection, resource-mapping
      changes, the Process button, etc.).
    - True: reads each connection's last-captured schema_metadata (see
      _load_cached_visible_databases()) instead of re-scanning the live
      database. Used for routing an actual user question
      (router_service._load_router_config) - answering a query shouldn't
      pay for a full re-scan of every visible table every single time;
      the schema was already captured the last time the connection was
      actually introspected.
    Ignored when sap_db_config is given explicitly, since that's already
    an explicit request for a live scan of one specific connection.

    The external SAP-style database is resolved from this user's own
    PostgreSQL connections (own + resource-mapped) unless sap_db_config is
    given explicitly - see _introspect_visible_databases()'s docstring.
    Qdrant documents (introspect_qdrant) are scoped the same way, via
    visible_document_codes().

    chat_session_id: the chat this question is being asked in. When given,
    files and Excel/CSV uploads attached in that chat (scope
    'session_local', see app/models/resource_scope.py) are included too;
    without it - every caller that isn't answering a chat question - only
    shared resources are.

    Returns the routing menu dict (see build_routing_menu()'s shape), or
    None if this user has no visible datasources at all - callers that
    need the trimmed version call build_routing_menu_summary(menu)
    themselves. Note this still has real side effects beyond the returned
    value when use_cached_metadata is False: _introspect_visible_databases()/
    introspect_api_db() persist connection status/error_message and each
    resource's own metamind_summary as they go (see their own docstrings) -
    callers that only care about those side effects (e.g. after saving a
    connection) still need to call this even when they discard the return
    value. With use_cached_metadata=True, no such side effects occur - it's
    a pure read of already-persisted data.
    """
    from app.models.user import User

    user = User.query.get(user_id)
    if not user:
        print(f"❌ Unknown user_id={user_id}, cannot generate router config.")
        return None

    print("\n" + "=" * 60)
    print(f"🧠 METAMIND ROUTER CONFIG GENERATOR (user_id={user_id})")
    print("=" * 60)

    if use_cached_metadata and sap_db_config is None:
        db_tables = _load_cached_visible_databases(user_id)
    else:
        db_tables = _introspect_visible_databases(user_id, sap_db_config)
    api_tools = introspect_api_db(user_id, chat_session_id)
    files_info = introspect_qdrant(user_id, chat_session_id)
    spreadsheet_tables = introspect_spreadsheets(user_id, chat_session_id)
    _attach_lookup_hints(db_tables, spreadsheet_tables)
    inferred_relations = _infer_db_relations(db_tables)
    if inferred_relations:
        print(f"🔗 [DB] Inferred {len(inferred_relations)} undeclared join relation(s) "
              f"from column names/sample values: "
              + ", ".join(f"{r['from_table']}.{r['from_column']}<->{r['to_table']}.{r['to_column']} ({r['confidence']})"
                           for r in inferred_relations))

    if not db_tables and not api_tools and not files_info and not spreadsheet_tables:
        print(f"❌ No datasources visible to user {user_id}. Nothing to generate.")
        return None

    menu = build_routing_menu(db_tables, api_tools, files_info, spreadsheet_tables)
    if inferred_relations:
        menu["routing_menu"]["inferred_relations"] = inferred_relations

    print(f"✅ Router config computed for user {user_id}")
    print(f"   Active datasources: {list(menu['routing_menu']['datasources'].keys())}")
    return menu


if __name__ == "__main__":
    # Manual/dev use only - the live app always calls generate_router_config()
    # as a function, in-process, with a real Flask app context already active.
    import argparse
    parser = argparse.ArgumentParser(description="Compute a user's router config and print it.")
    parser.add_argument("--user-id", type=int, required=True)
    args = parser.parse_args()

    from app import create_app
    app = create_app()
    with app.app_context():
        result = generate_router_config(user_id=args.user_id)
        print(json.dumps(result, indent=2, default=str))
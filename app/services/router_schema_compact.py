"""
Compact, prompt-only rendering of the router's table metadata.

The router config (router_metamind) stores rich per-column metadata for
the downstream agents: profiling counts, roles, lookup hints, constraints.
The routing LLM only needs to know *which* source holds *what*, so sending
it all made each table so large that the token budget fitted just two
tables per source - the router then never saw the tables a question needed
(e.g. `suppliers`) and sent the question to whichever spreadsheet's
column names happened to match.

This module renders each table as a short description plus one line per
column ("name (type): meaning, e.g. a, b, c"). `detail` picks how much of
each column line to keep, so the budget ladder in router_service can drop
meanings and samples before it drops whole tables or columns.
"""
from typing import Optional

DETAIL_FULL = "full"      # name, type, meaning, sample values
DETAIL_NAMES = "names"    # name and type only

TABLE_DESCRIPTION_CHARS = 240
COLUMN_MEANING_CHARS = 70
SAMPLE_VALUE_CHARS = 30
SAMPLE_VALUE_COUNT = 3
DOCUMENT_DESCRIPTION_CHARS = 300

_SHORT_TYPES = (
    ("timestamp", "datetime"), ("date", "date"), ("time", "time"),
    ("bool", "bool"), ("int", "int"), ("serial", "int"),
    ("numeric", "number"), ("decimal", "number"), ("double", "number"),
    ("float", "number"), ("real", "number"), ("money", "number"),
    ("char", "text"), ("text", "text"), ("string", "text"), ("object", "text"),
    ("json", "json"), ("uuid", "id"),
)

# Sample values only help the router when they are words a question might
# use (status names, categories, codes) - not for numbers or dates.
_SAMPLE_TYPES = {"text"}


def short_type(data_type: Optional[str]) -> str:
    """'character varying' -> 'text', 'numeric(12,2)' -> 'number', ..."""
    raw = (data_type or "").lower()
    for needle, short in _SHORT_TYPES:
        if needle in raw:
            return short
    return raw or "?"


def _clip(text, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def compact_column(col: dict, detail: str = DETAIL_FULL) -> str:
    name = str(col.get("name") or "")
    col_type = short_type(col.get("data_type") or col.get("type") or col.get("dtype"))
    line = f"{name} ({col_type})"
    if detail != DETAIL_FULL:
        return line
    meaning = col.get("meaning") or col.get("label") or col.get("description")
    if meaning:
        line += f": {_clip(meaning, COLUMN_MEANING_CHARS)}"
    samples = col.get("sample_values") or []
    if col_type in _SAMPLE_TYPES and samples:
        shown = ", ".join(_clip(v, SAMPLE_VALUE_CHARS) for v in samples[:SAMPLE_VALUE_COUNT])
        line += f" - e.g. {shown}"
    return line


def compact_table(table_info: dict, columns: list, detail: str = DETAIL_FULL) -> dict:
    """`columns` is the already ranked and capped column list."""
    out = {"description": _clip(table_info.get("description", ""), TABLE_DESCRIPTION_CHARS)}
    if table_info.get("row_count") is not None:
        out["rows"] = table_info.get("row_count")
    out["columns"] = [compact_column(c, detail) for c in columns if isinstance(c, dict)]
    if table_info.get("attached_in_this_chat"):
        out["attached_in_this_chat"] = True
    return out


def compact_files_info(vector_store_info: dict) -> dict:
    """Keeps each document's code, name and a clipped description - the
    router needs those to pick document_codes, not the full summaries."""
    info = dict(vector_store_info or {})
    docs = info.get("documents")
    if isinstance(docs, list):
        info["documents"] = [
            {**{k: v for k, v in d.items() if k != "description"},
             "description": _clip(d.get("description", ""), DOCUMENT_DESCRIPTION_CHARS)}
            if isinstance(d, dict) else d
            for d in docs
        ]
    return info

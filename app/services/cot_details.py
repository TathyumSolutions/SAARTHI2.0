"""
Chain of Thought details: the data sources behind an answer, described.

The router's tool calls name *which* sources it will use (tables,
documents, an API tool, spreadsheet tables) and the sub-question each one
answers. This module turns them into readable cards - type, name,
description and a few key facts (columns, row count, file, endpoint) -
taken from the user's own router config (the same metadata MetaMind
builds for routing), so the Chain of Thought explains *what* was picked
and *why it fits*, not just that a step ran.

Each card is a plain dict, sent as the "details" list of a Chain of
Thought event (see stream_manager.push_step) and rendered by the chat UI:

    {"type": "Database table", "name": "loans",
     "description": "Disbursed loans by branch ...",
     "facts": ["18 columns: loan_id, branch_code, ...", "12,480 rows"],
     "question": "Total disbursed amount by branch in March"}

Nothing here can expose secrets: API endpoints in the router config are
already redacted (app/utils/redaction.py), and only metadata is read -
never data rows.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

MAX_DESCRIPTION = 240
MAX_COLUMNS = 8
MAX_CARDS = 12

TOOL_TYPES = {
    "query_database": "Database table",
    "search_documents": "Document",
    "call_external_api": "API integration",
    "query_spreadsheet_data": "Spreadsheet table",
    "answer_general_knowledge_tool": "General knowledge",
    "check_data_source_status": "Data source status",
}
TYPE_BY_SOURCE_LABEL = {
    "Database": "query_database",
    "Files": "search_documents",
    "API": "call_external_api",
    "Spreadsheet": "query_spreadsheet_data",
}


def _datasources(router_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    menu = (router_config or {}).get("routing_menu") or {}
    return menu.get("datasources") or {}


def _short(text: Any, limit: int = MAX_DESCRIPTION) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _columns_fact(columns: Iterable[Any]) -> Optional[str]:
    names = []
    for column in columns or []:
        name = column.get("name") if isinstance(column, dict) else column
        if name:
            names.append(str(name))
    if not names:
        return None
    shown = ", ".join(names[:MAX_COLUMNS])
    more = f", +{len(names) - MAX_COLUMNS} more" if len(names) > MAX_COLUMNS else ""
    return f"{len(names)} column{'s' if len(names) != 1 else ''}: {shown}{more}"


def _rows_fact(row_count: Any) -> Optional[str]:
    try:
        count = int(row_count)
    except (TypeError, ValueError):
        return None
    return f"{count:,} row{'s' if count != 1 else ''}"


def _table_card(kind: str, name: str, meta: Dict[str, Any], question: str) -> Dict[str, Any]:
    facts = [f for f in (_columns_fact(meta.get("columns")), _rows_fact(meta.get("row_count"))) if f]
    if meta.get("attached_in_this_chat"):
        facts.append("attached in this chat")
    return {"type": kind, "name": name, "description": _short(meta.get("description")),
            "facts": facts, "question": question}


def _lookup(mapping: Dict[str, Any], name: str) -> Optional[str]:
    """Key in `mapping` matching `name` exactly or case-insensitively."""
    if name in mapping:
        return name
    lowered = str(name).lower()
    return next((key for key in mapping if str(key).lower() == lowered), None)


def _cards_for_call(name: str, args: Dict[str, Any], sources: Dict[str, Any]) -> List[Dict[str, Any]]:
    question = _short(args.get("question"), 200)
    kind = TOOL_TYPES.get(name, "Data source")

    if name in ("query_database", "query_spreadsheet_data"):
        tables = (sources.get("DB" if name == "query_database" else "SPREADSHEET") or {}).get("tables") or {}
        requested = [t for t in args.get("tables") or [] if t]
        cards = []
        for table in requested:
            key = _lookup(tables, table)
            cards.append(_table_card(kind, key or table, tables.get(key) or {}, question))
        if cards:
            return cards
        label = "your database" if name == "query_database" else "your spreadsheets"
        return [{"type": kind, "name": f"Tables in {label}", "facts": [f"{len(tables)} table(s) available"],
                 "description": "The table(s) are picked in the next step.", "question": question}]

    if name == "search_documents":
        documents = ((sources.get("FILES") or {}).get("vector_store_info") or {}).get("documents") or []
        by_code = {d.get("document_code"): d for d in documents if isinstance(d, dict)}
        cards = []
        for code in args.get("document_codes") or []:
            doc = by_code.get(code)
            if not doc:
                continue
            facts = ["attached in this chat"] if doc.get("attached_in_this_chat") else []
            cards.append({"type": kind, "name": doc.get("name") or code, "description": _short(doc.get("description")),
                          "facts": facts, "question": question})
        if cards:
            return cards
        return [{"type": kind, "name": "All your documents", "facts": [f"{len(documents)} document(s) searched"],
                 "description": "Searched for the passages most relevant to the question.", "question": question}]

    if name == "call_external_api":
        tools = (sources.get("API") or {}).get("registered_tools") or []
        wanted = str(args.get("tool_name") or "").lower()
        tool = next((t for t in tools if str(t.get("name", "")).lower() == wanted), None)
        if tool:
            facts = [f"{tool.get('method', '')} {tool.get('endpoint', '')}".strip()] if tool.get("endpoint") else []
            return [{"type": kind, "name": tool.get("name"), "description": _short(tool.get("description")),
                     "facts": facts, "question": question}]
        return [{"type": kind, "name": args.get("tool_name") or "Connected API", "description": "",
                 "facts": [], "question": question}]

    if name == "answer_general_knowledge_tool":
        return [{"type": kind, "name": "General knowledge",
                 "description": "None of your connected data sources covers this, so it is answered from the model's general knowledge.",
                 "facts": [], "question": question}]

    if name == "check_data_source_status":
        return [{"type": kind, "name": "Connected data sources",
                 "description": "Checks which data sources are connected and ready.", "facts": [], "question": question}]

    return [{"type": kind, "name": name, "description": "", "facts": [], "question": question}]


def describe_planned_sources(tool_calls: Iterable[Dict[str, Any]],
                             router_config: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Cards for the sources the router chose, before they are queried."""
    sources = _datasources(router_config)
    cards: List[Dict[str, Any]] = []
    for call in tool_calls or []:
        try:
            cards.extend(_cards_for_call(call.get("name", ""), call.get("args") or {}, sources))
        except Exception as e:  # metadata quirks must never break the answer
            print(f"⚠️ [CoT] Could not describe tool call {call.get('name')}: {e}")
    return cards[:MAX_CARDS]


def describe_used_sources(tagged_sources: Iterable[str],
                          router_config: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Cards for the sources the tracks actually used, from their
    "name<Type>" tags (see router_service._tag_sources)."""
    sources = _datasources(router_config)
    cards = []
    for tagged in tagged_sources or []:
        match = re.match(r"^(.*)<([^>]+)>$", str(tagged))
        if not match:
            continue
        name, label = match.group(1), match.group(2)
        tool = TYPE_BY_SOURCE_LABEL.get(label)
        if not tool:
            continue
        if tool in ("query_database", "query_spreadsheet_data"):
            args = {"tables": [name]}
        elif tool == "search_documents":
            documents = ((sources.get("FILES") or {}).get("vector_store_info") or {}).get("documents") or []
            code = next((d.get("document_code") for d in documents if d.get("name") == name), None)
            args = {"document_codes": [code] if code else []}
            if not code:
                cards.append({"type": TOOL_TYPES[tool], "name": name, "description": "", "facts": [], "question": ""})
                continue
        else:
            args = {"tool_name": name}
        cards.extend(_cards_for_call(tool, args, sources))
    return cards[:MAX_CARDS]


def summary_line(cards: List[Dict[str, Any]]) -> str:
    """One-line text for the step (also used where details can't render)."""
    if not cards:
        return "No data source was needed."
    names = [f"{c['name']} ({c['type'].lower()})" for c in cards[:4]]
    more = f" and {len(cards) - 4} more" if len(cards) > 4 else ""
    return f"Using {len(cards)} data source{'s' if len(cards) != 1 else ''}: {', '.join(names)}{more}."


def same_sources(planned: List[Dict[str, Any]], used: List[Dict[str, Any]]) -> bool:
    key = lambda cards: sorted((c.get("type"), str(c.get("name")).lower()) for c in cards)  # noqa: E731
    return key(planned) == key(used)

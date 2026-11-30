"""Router context: compact schema rendering, budget ladder and balanced
static-data hints (router_schema_compact.py, router_service.py)."""
import json

from app.services import router_service as rs
from app.services.router_schema_compact import (
    DETAIL_FULL, DETAIL_NAMES, compact_column, compact_files_info, compact_table, short_type,
)


def _col(name, data_type="character varying", meaning="", samples=None, **extra):
    return {"name": name, "data_type": data_type, "meaning": meaning,
            "sample_values": samples or [], "unique_values": 5, "null_count": 0,
            "lookup_hint": {"lookup_table": "x", "code_column": "y", "label_columns": ["z"] * 5}, **extra}


def _db_table(name, n_cols=10):
    cols = [_col(f"{name}_id", "integer", f"Unique id of {name}", [1, 2, 3])]
    cols += [_col(f"{name}_attr_{i}", "character varying", f"Attribute {i} of {name}", ["A", "B", "C", "D"])
             for i in range(n_cols - 1)]
    return {"description": f"The {name} table. " * 30, "row_count": 100, "constraints": ["pk"] * 20, "columns": cols}


def _config(db_tables: dict, spreadsheet_tables: dict = None) -> dict:
    return {"routing_menu": {"instructions": "", "datasources": {
        "DB": {"description": "db", "tables": db_tables},
        "FILES": {"description": "files", "vector_store_info": {"documents": [
            {"document_code": "DOC-1", "name": "policy.docx", "description": "long " * 200}]}},
        "API": {"description": "api", "registered_tools": []},
        "SPREADSHEET": {"description": "sheets", "tables": spreadsheet_tables or {}},
    }}}


def test_short_type():
    assert short_type("character varying") == "text"
    assert short_type("numeric(12,2)") == "number"
    assert short_type("timestamp without time zone") == "datetime"
    assert short_type("integer") == "int"
    assert short_type(None) == "?"


def test_compact_column_full_and_names():
    col = _col("status", meaning="Current order status", samples=["Pending", "Paid", "Overdue", "X"])
    assert compact_column(col, DETAIL_FULL) == "status (text): Current order status - e.g. Pending, Paid, Overdue"
    assert compact_column(col, DETAIL_NAMES) == "status (text)"


def test_compact_column_skips_samples_for_numbers():
    col = _col("amount", "numeric", "Invoice amount", [10.5, 20.0])
    assert compact_column(col) == "amount (number): Invoice amount"


def test_compact_table_drops_profiling_and_clips_description():
    out = compact_table(_db_table("suppliers"), _db_table("suppliers")["columns"])
    assert set(out) == {"description", "rows", "columns"}
    assert len(out["description"]) <= 240
    assert all(isinstance(c, str) for c in out["columns"])
    assert "lookup_hint" not in json.dumps(out)


def test_compact_files_info_clips_document_descriptions():
    info = compact_files_info({"documents": [{"document_code": "D", "name": "n", "description": "x " * 500}]})
    assert info["documents"][0]["document_code"] == "D"
    assert len(info["documents"][0]["description"]) <= 300


def test_budget_fits_every_table_of_a_mid_size_schema():
    """16 tables of 10 columns: at the shipped budget the router used to see
    only 2 tables per source; now every table is shown."""
    config = _config({f"t{i}": _db_table(f"t{i}") for i in range(16)})
    text, label = rs._fit_router_config_to_budget(config, 8000, user_query="list t3 rows")
    shown = json.loads(text)["routing_menu"]["datasources"]["DB"]["tables"]
    assert len(shown) == 16 and "__truncated__" not in shown
    assert label.startswith("tables<=all")


def test_budget_ladder_drops_detail_before_tables():
    config = _config({f"t{i}": _db_table(f"t{i}", n_cols=12) for i in range(30)})
    full, _ = rs._fit_router_config_to_budget(config, 100_000)
    small_budget = rs._count_tokens(full) * 2 // 3
    text, label = rs._fit_router_config_to_budget(config, small_budget)
    assert "detail=names" in label and label.startswith("tables<=all")
    assert len(json.loads(text)["routing_menu"]["datasources"]["DB"]["tables"]) == 30


def test_budget_ladder_keeps_most_relevant_tables_when_cutting():
    tables = {f"t{i}": _db_table(f"t{i}", n_cols=12) for i in range(60)}
    tables["suppliers"] = _db_table("suppliers", n_cols=12)
    text, _ = rs._fit_router_config_to_budget(_config(tables), 2500, user_query="how many suppliers")
    assert "suppliers" in json.loads(text)["routing_menu"]["datasources"]["DB"]["tables"]


def test_static_hints_give_the_database_a_share():
    """A spreadsheet with many matching column names used to fill all six
    hint slots, so the database table holding the answer got none."""
    sheet_cols = [_col(f"plant_{w}") for w in ("code", "name", "type", "region", "city", "state", "manager")]
    config = _config(
        {"suppliers": {"columns": [_col("supplier_code", samples=["SUP1"]), _col("plant_id", "integer")]}},
        {"col_plant_master": {"columns": sheet_cols},
         "col_vendor_rating_card": {"columns": [_col("rating_band", samples=["Excellent", "Good"])]}},
    )
    hints = rs._find_static_data_hints("How many suppliers have plant PLT0009 rated Excellent?", config)
    assert any("DB table 'suppliers'" in h for h in hints)
    assert any("col_vendor_rating_card" in h for h in hints)
    assert sum("col_plant_master" in h for h in hints) <= 2


def test_interleave_hints_alternates_and_fills_leftover_slots():
    assert rs._interleave_hints(["d1", "d2"], ["s1", "s2", "s3", "s4"], limit=5) == ["d1", "s1", "d2", "s2", "s3"]
    assert rs._interleave_hints([], ["s1"], limit=3) == ["s1"]


def test_router_prompt_routes_company_data_away_from_general_knowledge():
    config = _config({"suppliers": _db_table("suppliers")})
    messages = rs._build_router_messages("What does the vendor rating card say?", [], config, "", "")
    assert "COMPANY DATA ALWAYS GOES TO A DATA TOOL" in messages[0].content

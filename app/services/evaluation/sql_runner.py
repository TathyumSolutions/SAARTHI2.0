"""Runs one SQL statement read-only against a company's PostgreSQL
connection - for reference snapshots and for replaying the Execution stage.

The regression executor's limits apply: one SELECT / WITH statement, a
read-only transaction, a statement timeout and a 5,000-row cap.
"""
from __future__ import annotations

import datetime
import decimal
from typing import Any, Dict, List, Optional

from .rules.sql import clean, read_only

MAX_ROWS = 5000
STATEMENT_TIMEOUT_MS = 30_000


class SqlRunError(Exception):
    pass


def _json_safe(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.date, datetime.datetime, datetime.time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "<binary>"
    return value


def connections_for(user_id: int) -> List[Dict[str, Any]]:
    """The PostgreSQL connections this user can see, for the picker."""
    from app.services.automated_metamind import _visible_postgresql_connections
    return [{"id": c.id, "name": c.name, "database": c.database} for c in _visible_postgresql_connections(user_id)]


def _db_config(user_id: int, connection_id: Optional[int]) -> Dict[str, Any]:
    from app.services.automated_metamind import (_connection_to_db_config, _visible_postgresql_connections,
                                                 resolve_query_execution_config)
    if connection_id:
        for c in _visible_postgresql_connections(user_id):
            if c.id == int(connection_id):
                return _connection_to_db_config(c)
        raise SqlRunError("That database connection is not available to this company.")
    config = resolve_query_execution_config(user_id)
    if not config:
        raise SqlRunError("No PostgreSQL connection is set up for this company.")
    return config


def run(sql: str, *, user_id: int, connection_id: Optional[int] = None) -> Dict[str, Any]:
    """{"columns", "rows", "row_count", "truncated", "duration_ms"}; raises SqlRunError."""
    import time

    import psycopg2

    statement = clean(sql)
    score, reason, _ = read_only({"sql": statement}, {})
    if not statement or score < 1:
        raise SqlRunError(f"Only one read-only SELECT statement can be run: {reason}.")
    cfg = _db_config(user_id, connection_id)
    started = time.monotonic()
    try:
        conn = psycopg2.connect(host=cfg["host"], port=cfg["port"], dbname=cfg["dbname"], user=cfg["user"],
                                password=cfg["password"], connect_timeout=10,
                                options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}")
    except Exception as e:
        raise SqlRunError(f"Could not connect: {str(e).splitlines()[0][:200]}")
    try:
        conn.set_session(readonly=True, autocommit=False)
        with conn.cursor() as cur:
            cur.execute(statement)
            columns = [d[0] for d in cur.description or []]
            fetched = cur.fetchmany(MAX_ROWS + 1)
        conn.rollback()
    except Exception as e:
        raise SqlRunError(f"{type(e).__name__}: {str(e).strip().splitlines()[0][:300]}")
    finally:
        conn.close()
    truncated = len(fetched) > MAX_ROWS
    rows = [[_json_safe(v) for v in r] for r in fetched[:MAX_ROWS]]
    return {"columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated,
            "duration_ms": int((time.monotonic() - started) * 1000)}

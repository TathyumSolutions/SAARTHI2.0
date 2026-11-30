"""Independent execution of the pipeline's SQL: only one read-only query
runs, and nothing it does can change the demo data."""
import psycopg2
import pytest

from regression.executor import clean_sql, execute_generated_sql
from regression.reference import run_sql
from regression.settings import demo_db_target

TARGET = demo_db_target("lending_demo_db")


def _reachable():
    try:
        psycopg2.connect(**TARGET.as_psycopg2(), connect_timeout=3).close()
        return True
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _reachable(), reason="lending_demo_db not reachable")


def test_clean_sql_strips_fences_and_semicolon():
    assert clean_sql("```sql\nSELECT 1;\n```") == "SELECT 1"


@pytest.mark.parametrize("sql,fragment", [
    (None, "no SQL"),
    ("-- No SQL Generated --", "no SQL"),
    ("DELETE FROM loans", "not a SELECT"),
    ("SELECT 1; DROP TABLE loans", "more than one statement"),
])
def test_refused_without_touching_the_database(sql, fragment):
    assert fragment in execute_generated_sql(sql, TARGET).error


@needs_db
def test_data_modifying_cte_is_blocked_by_the_read_only_transaction():
    before = run_sql(TARGET, "SELECT count(*) FROM agents").rows[0][0]
    run = execute_generated_sql("WITH d AS (DELETE FROM agents RETURNING *) SELECT count(*) FROM d", TARGET)
    assert run.error and "read-only" in run.error
    assert run_sql(TARGET, "SELECT count(*) FROM agents").rows[0][0] == before


@needs_db
def test_flags_rows_that_differ_from_what_the_pipeline_returned():
    run = execute_generated_sql("SELECT region FROM branches GROUP BY region", TARGET, pipeline_rows=[["North"]])
    assert run.matches_pipeline_rows is False and run.notes

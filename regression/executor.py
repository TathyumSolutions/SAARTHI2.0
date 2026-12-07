"""Runs the SQL the pipeline generated, independently of the pipeline.

The pipeline executes its own SQL and returns rows, but grading those rows
trusts its formatter (row caps, dropped columns, a stale retry). Here the
generated SQL is run again, read-only, against the same demo database, and
those rows are what get graded.
"""
import re
from dataclasses import dataclass, field
from typing import Optional

from regression.reference import ResultSet, run_sql
from regression.settings import DbTarget

MAX_ROWS = 5000
_FENCE = re.compile(r"^\s*```(?:sql)?\s*|\s*```\s*$", re.IGNORECASE)
_STARTS_READ_ONLY = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)


@dataclass
class Execution:
    sql: Optional[str] = None           # the statement actually run
    result: Optional[ResultSet] = None
    error: Optional[str] = None
    truncated: bool = False
    matches_pipeline_rows: Optional[bool] = None
    notes: list = field(default_factory=list)

    def to_json(self) -> dict:
        return {"sql": self.sql, "error": self.error, "truncated": self.truncated,
                "matches_pipeline_rows": self.matches_pipeline_rows, "notes": self.notes,
                "columns": self.result.columns if self.result else None,
                "row_count": self.result.row_count if self.result else None,
                "rows_sample": self.result.rows[:20] if self.result else None}


def clean_sql(sql: str) -> str:
    """Strips Markdown fences and trailing semicolons."""
    text = _FENCE.sub("", (sql or "").strip())
    return text.strip().rstrip(";").strip()


def execute_generated_sql(sql: Optional[str], target: DbTarget, pipeline_rows: list = None) -> Execution:
    run = Execution()
    statement = clean_sql(sql)
    if not statement or statement.startswith("--"):
        run.error = "the pipeline produced no SQL"
        return run
    if ";" in statement:
        run.error = "more than one statement; only a single SELECT is executed"
        return run
    if not _STARTS_READ_ONLY.match(statement):
        run.error = "not a SELECT/WITH query; not executed"
        return run
    run.sql = statement
    try:
        result = run_sql(target, statement, max_rows=MAX_ROWS + 1)
    except Exception as e:
        run.error = f"{type(e).__name__}: {str(e).strip().splitlines()[0][:300]}"
        return run
    if result.row_count > MAX_ROWS:
        result.rows = result.rows[:MAX_ROWS]
        run.truncated = True
        run.notes.append(f"more than {MAX_ROWS} rows; graded on the first {MAX_ROWS}")
    run.result = result
    if pipeline_rows is not None:
        run.matches_pipeline_rows = len(pipeline_rows) == result.row_count
        if not run.matches_pipeline_rows:
            run.notes.append(f"pipeline returned {len(pipeline_rows)} rows; its SQL returns {result.row_count}")
    return run

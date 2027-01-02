"""Known-answer tests: how often a model gets a step right.

One test asks the real question through the real pipeline, with only the
tested step switched to the tested model, and checks the final answer. The
page runs them one at a time, so no request is long enough to time out.
"""
from __future__ import annotations

import csv
import io
import re

from app import db
from app.models.model_routing import RoutingTestCase, RoutingTestResult
from app.models.user_model_pipeline import UserModelPipeline
from app.services import model_routing_runtime as runtime
from app.services import model_routing_service as routing

_NUMBER = re.compile(r'(?<![\w.])-?\d[\d,]*(?:\.\d+)?')
MAX_TABLE_ROWS = 20   # in a longer table some number matches by chance


def _number(text):
    try:
        return float(str(text).replace(',', '').strip())
    except ValueError:
        return None


def matches_expected(result: dict, expected: str) -> bool:
    """True when every line of `expected` is in the answer text or the
    result table. Numbers match within 0.1%, text ignores case."""
    if not isinstance(result, dict) or result.get('error'):
        return False
    rows = result.get('table') or []
    cells = [v for row in rows for v in row.values()] if 0 < len(rows) <= MAX_TABLE_ROWS else []
    answer = str(result.get('answer') or '')
    numbers = [n for n in (_number(v) for v in cells) if n is not None]
    numbers += [n for n in (_number(m) for m in _NUMBER.findall(answer)) if n is not None]
    text = ' '.join([answer, *map(str, cells)]).lower()

    wanted_values = [line.strip() for line in expected.splitlines() if line.strip()]
    for wanted in wanted_values:
        number = _number(wanted)
        if number is None:
            if wanted.lower() not in text:
                return False
        elif not any(abs(n - number) <= max(abs(number) * 0.001, 1e-9) for n in numbers):
            return False
    return bool(wanted_values)


class TestSetupError(ValueError):
    """The test itself is wrong (not the model). The message is for the admin."""


MAX_REFERENCE_ROWS = 200


def check_reference_sql(sql: str) -> str:
    sql = (sql or '').strip().rstrip(';').strip()
    if not re.match(r'(select|with)\b', sql, re.I) or ';' in sql:
        raise TestSetupError('Reference SQL must be a single SELECT statement.')
    return sql


def reference_rows(sql: str, user_id) -> list:
    """Runs the reference query on the user's own connected database, in a
    read-only transaction with a time limit."""
    import psycopg2
    from app.services.automated_metamind import resolve_query_execution_config
    config = resolve_query_execution_config(user_id)
    if not config:
        raise TestSetupError('This question has reference SQL, but you have no PostgreSQL connection to run it on.')
    connection = None
    try:
        connection = psycopg2.connect(**config, connect_timeout=10, options='-c statement_timeout=60000')
        connection.set_session(readonly=True)
        with connection.cursor() as cursor:
            cursor.execute(check_reference_sql(sql))
            rows = cursor.fetchmany(MAX_REFERENCE_ROWS + 1)
    except psycopg2.Error as exc:
        raise TestSetupError(f'The reference SQL failed: {str(exc).strip().splitlines()[0]}') from exc
    finally:
        if connection:
            connection.close()
    if not rows:
        raise TestSetupError('The reference SQL returned no rows, so there is no answer to compare with.')
    if len(rows) > MAX_REFERENCE_ROWS:
        raise TestSetupError(f'The reference SQL returned more than {MAX_REFERENCE_ROWS} rows. Ask a narrower question.')
    return rows


def _same(actual, wanted) -> bool:
    if actual is None or wanted is None:
        return actual is None and wanted is None
    a, w = _number(actual), _number(wanted)
    if a is not None and w is not None:
        return abs(a - w) <= max(abs(w) * 0.001, 0.005 if w % 1 else 1e-9)
    return str(actual).strip().lower() == str(wanted).strip().lower()


def matches_rows(result: dict, wanted: list) -> bool:
    """True when the answer holds exactly the reference rows: same number of
    rows, any order, any column names, extra columns allowed. An answer
    given only in words must mention every value."""
    if not isinstance(result, dict) or result.get('error'):
        return False
    rows = [list(r.values()) for r in (result.get('table') or [])]
    if not rows:
        return matches_expected(result, '\n'.join(str(v) for row in wanted for v in row if v is not None))
    if len(rows) != len(wanted):
        return False
    remaining = list(rows)
    for want in wanted:
        def holds(row):
            cells = list(row)
            for value in want:
                hit = next((i for i, cell in enumerate(cells) if _same(cell, value)), None)
                if hit is None:
                    return False
                cells.pop(hit)
            return True
        found = next((i for i, row in enumerate(remaining) if holds(row)), None)
        if found is None:
            return False
        remaining.pop(found)
    return True


def parse_csv(text: str) -> list:
    """[{question, expected, reference_sql}] from a CSV with those columns."""
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    columns = {(c or '').strip().lower(): c for c in (reader.fieldnames or [])}
    if 'question' not in columns or not ({'expected', 'reference_sql'} & set(columns)):
        raise TestSetupError('The CSV needs a "question" column, and "expected" or "reference_sql".')
    cases = []
    for number, row in enumerate(reader, start=2):
        case = {f: (row.get(columns.get(f)) or '').strip() for f in ('question', 'expected', 'reference_sql')}
        if not any(case.values()):
            continue
        if not case['question'] or not (case['expected'] or case['reference_sql']):
            raise TestSetupError(f'Row {number} needs a question and either an expected answer or reference SQL.')
        if case['reference_sql']:
            try:
                case['reference_sql'] = check_reference_sql(case['reference_sql'])
            except TestSetupError as exc:
                raise TestSetupError(f'Row {number}: {exc}') from exc
        cases.append(case)
    if not cases:
        raise TestSetupError('The CSV has no questions.')
    return cases


def _base_model(user, cfg: dict):
    """Model for every step that is not being tested."""
    if cfg.get('primary_model'):
        return cfg['primary_model']
    pipeline = UserModelPipeline.query.filter_by(user_id=user.id).first()
    if pipeline and pipeline.main_model:
        return routing.runtime_name(pipeline.main_model)
    from app.services.model_selection_service import get_global_default_config
    default = get_global_default_config(user_id=user.id)
    return routing.runtime_name(default.model) if default else 'ollama://llama2:7b'


def run_test(user, case: RoutingTestCase, step: str, model: str) -> dict:
    org_key, user_id, company = case.org_key, user.id, user.company_code
    case_id, question, expected = case.id, case.question, case.expected
    base = _base_model(user, routing.to_config(routing.get_settings(org_key)))
    base_key, _ = routing.model_credentials(org_key, base, user_id)
    instructions = user.effective_query_instructions('')
    # Before the model runs, so a broken test costs no tokens.
    wanted = reference_rows(case.reference_sql, user_id) if case.reference_sql else None

    from app.routes.chat_routes import router_service
    from app.services.guardrails.context import GuardContext, guard_scope
    from app.services.guardrails.policy import load_policy, scope_for
    scope = scope_for(company, user_id)
    guard = GuardContext(scope, load_policy(scope), role=user.role)
    with guard_scope(guard), runtime.request_scope(user_id, company, test_step=step, test_model=model) as state:
        result = router_service.get_smart_response(
            question, model_name=base, session_id=f'routing-test-{user_id}', custom_key=base_key,
            system_instructions=instructions, company_code=company, user_id=user_id,
        )
    used = step in state.step_ms
    correct = matches_expected(result, expected) if wanted is None else matches_rows(result, wanted)
    status = 'not_used' if not used else 'passed' if correct else 'failed'

    key = routing.model_key(model)
    row = RoutingTestResult.query.filter_by(case_id=case_id, step=step, model_key=key).first()
    if not row:
        row = RoutingTestResult(org_key=org_key, case_id=case_id, step=step, model_key=key)
        db.session.add(row)
    row.status, row.step_latency_ms = status, state.step_ms.get(step) or None
    routing.invalidate_metrics(org_key)
    db.session.commit()
    return {'case_id': case_id, 'status': status,
            'answer': str((result or {}).get('answer') or '')[:500]}

"""Model Routing: settings, decisions, approval enforcement, backups, tests."""
import pathlib
import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests
from flask_jwt_extended import create_access_token

from app import create_app, db, limiter
from app.models.audit_log import AuditLog
from app.models.company import Company
from app.models.llm_call_log import LLMCallLog
from app.models.model_config import ModelConfiguration
from app.models.model_routing import ApprovedModel, RoutingTestCase, RoutingTestResult
from app.models.user import User
from app.services import model_routing_runtime as runtime
from app.services import model_routing_service as routing
from app.services.databridge_services import langgraph_agent
from app.services.llm_call_logger import tracked_invoke
from app.services.model_routing_tests import matches_expected

BIG, SMALL, LOCAL = 'api://gpt-big', 'api://claude-small', 'ollama://llama2:7b'


@pytest.fixture
def app(monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    app = create_app('testing')
    limiter.enabled = False
    with app.app_context():
        db.create_all()
        db.session.add_all([Company(company_code='ACME', company_name='Acme'),
                            Company(company_code='OTHER', company_name='Other')])
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


@pytest.fixture
def client(app):
    return app.test_client()


def _user(name, company='ACME', role='admin'):
    user = User(name=name, email=f'{name}@x.com', password_hash='x', role=role, status='active', company_code=company)
    db.session.add(user)
    db.session.commit()
    return user


def _configure(user, model, key='k'):
    db.session.add(ModelConfiguration(name=model, model=model, provider='p', user_id=user.id,
                                      company_code=user.company_code, settings={'custom_key': key}))
    db.session.commit()


@pytest.fixture
def admin(app):
    user = _user('admin')
    _configure(user, BIG, 'key-big')
    _configure(user, SMALL, 'key-small')
    return user


def _h(user):
    return {'Authorization': f'Bearer {create_access_token(identity=str(user.id))}'}


def _cfg(**changes):
    return {'enabled': True, 'method': 'fixed', 'priority': 'balanced', 'on_failure': 'stop',
            'primary_model': BIG, 'backup_model': None, 'min_accuracy': {}, 'step_overrides': {}, **changes}


def _save(client, admin, expect=200, **changes):
    res = client.put('/api/model-routing', json=_cfg(**changes), headers=_h(admin))
    assert res.status_code == expect, res.json
    return res.json


def _metric(accuracy, cost, latency, tools=True):
    return {'accuracy': accuracy, 'tests': 20, 'cost': cost, 'latency_ms': latency, 'supports_tools': tools}


class _Fail(Exception):
    def __init__(self, status):
        super().__init__(f'HTTP {status}')
        self.status_code = status


def _llm(content='ok', error=None):
    llm = MagicMock(spec=['invoke', 'temperature'])
    llm.temperature = 0
    llm.invoke = MagicMock(side_effect=error) if error else MagicMock(return_value=SimpleNamespace(
        content=content, usage_metadata={'input_tokens': 10, 'output_tokens': 5, 'total_tokens': 15}))
    return llm


# ------------------------------------------------------- routing off / access

def test_off_by_default_and_existing_selection_is_unchanged(admin):
    org = routing.org_key_for(admin.id)
    assert routing.get_settings(org).enabled is False
    state = {'requested_model_name': SMALL, 'requested_custom_key': 'mine', 'user_id': admin.id}
    with runtime.request_scope(admin.id, 'ACME'):
        assert langgraph_agent._use_step_model(state, 'sql_generator') == SMALL
    assert state['custom_key'] == 'mine'


def test_every_endpoint_is_admin_only(client, admin):
    employee = _user('emp', role='user')
    calls = [('get', ''), ('put', ''), ('post', '/preview'), ('post', '/approved'), ('patch', '/approved/1'),
             ('delete', '/approved/1'), ('get', '/tests'), ('post', '/tests'), ('delete', '/tests/1'),
             ('post', '/tests/1/run'), ('get', '/usage')]
    for method, path in calls:
        call = getattr(client, method)
        assert call('/api/model-routing' + path, json={}, headers=_h(employee)).status_code == 403, path
        assert call('/api/model-routing' + path, json={}).status_code == 401, path
    assert client.get('/api/model-routing/access', headers=_h(employee)).json == {'admin': False}


def test_first_use_approves_only_this_companys_models(app, admin):
    outsider = _user('out', company='OTHER')
    _configure(outsider, 'api://deepseek-secret')
    approved = set(routing.approved_models(routing.org_key_for(admin.id)))
    assert {BIG, SMALL, LOCAL} <= approved
    assert 'api://deepseek-secret' not in approved


def test_another_company_cannot_change_our_list(client, admin):
    routing.approved_models(routing.org_key_for(admin.id))
    row = ApprovedModel.query.filter_by(model_key=BIG).first()
    outsider = _user('out', company='OTHER')
    assert client.delete(f'/api/model-routing/approved/{row.id}', headers=_h(outsider)).status_code == 404


# ------------------------------------------------------------- fixed rules

def test_overall_applies_and_step_override_wins(client, admin):
    data = _save(client, admin, step_overrides={'sql_generator': {'primary_model': SMALL}})
    rows = {r['step']: r for r in data['selection']}
    assert (rows['sql_generator']['model'], rows['sql_generator']['overridden']) == (SMALL, True)
    assert (rows['query_sense']['model'], rows['query_sense']['overridden']) == (BIG, False)

    state = {'requested_model_name': LOCAL, 'requested_custom_key': '', 'user_id': admin.id}
    with runtime.request_scope(admin.id, 'ACME'):
        assert langgraph_agent._use_step_model(state, 'sql_generator') == SMALL
        assert state['custom_key'] == 'key-small'      # that model's own key
        langgraph_agent._use_step_model(state, 'query_sense')
        assert (state['model_name'], state['custom_key']) == (BIG, 'key-big')


def test_invalid_settings_are_rejected(client, admin):
    _save(client, admin, 400, primary_model=None)
    _save(client, admin, 400, primary_model='api://not-approved')
    _save(client, admin, 400, on_failure='backup')
    _save(client, admin, 400, on_failure='backup', backup_model=BIG)
    _save(client, admin, 400, method='magic')
    _save(client, admin, 400, min_accuracy={'sql_generator': 101})
    _save(client, admin, 400, step_overrides={'nope': {'method': 'fixed'}})
    assert routing.get_settings(routing.org_key_for(admin.id)).enabled is False


def test_preview_saves_nothing_and_changes_are_audited(client, admin):
    res = client.post('/api/model-routing/preview', json=_cfg(), headers=_h(admin))
    assert res.json['selection'][0]['model'] == BIG
    assert routing.get_settings(routing.org_key_for(admin.id)).enabled is False
    _save(client, admin)
    entry = AuditLog.query.filter_by(action='model_routing_updated').one()
    assert entry.user_id == admin.id and entry.details['enabled'] == {'from': False, 'to': True}


# --------------------------------------------------------------- automatic

APPROVED = {k: SimpleNamespace(model=k, model_key=k, supports_tools=not k.startswith('ollama'))
            for k in (BIG, SMALL, LOCAL)}
METRICS = {s['key']: {BIG: _metric(99, 0.02, 3000), SMALL: _metric(96, 0.002, 2000),
                      LOCAL: _metric(95.5, None, 900)} for s in routing.STEPS}


@pytest.mark.parametrize('priority,expected', [
    ('accuracy', BIG), ('cost', SMALL), ('latency', LOCAL), ('balanced', SMALL)])
def test_each_priority(priority, expected):
    # LOCAL has no cost entered, so it must not win on cost as if it were free.
    cfg = _cfg(method='automatic', priority=priority, primary_model=None)
    assert routing.select(cfg, 'sql_generator', METRICS, APPROVED).model == expected


def test_accuracy_minimum_beats_price():
    cfg = _cfg(method='automatic', priority='cost', min_accuracy={'sql_generator': 98})
    assert routing.select(cfg, 'sql_generator', METRICS, APPROVED).model == BIG


def test_untested_models_and_missing_tool_support_are_excluded():
    metrics = {'router': {BIG: _metric(None, 0.01, 10), SMALL: _metric(92, 0.02, 20), LOCAL: _metric(100, 0, 1)}}
    cfg = _cfg(method='automatic', priority='cost')
    eligible, excluded = routing.candidates_for(cfg, 'router', metrics, APPROVED)
    assert [m['model'] for m in eligible] == [SMALL]
    assert {m['model'] for m in excluded} == {BIG, LOCAL}


def test_nothing_eligible_uses_primary_with_warning_or_stops():
    cfg = _cfg(method='automatic')
    route = routing.select(cfg, 'sql_generator', {}, APPROVED)
    assert route.model == BIG and route.warning
    with pytest.raises(routing.RoutingError):
        routing.select({**cfg, 'primary_model': None}, 'sql_generator', {}, APPROVED)
    with pytest.raises(routing.RoutingError):      # primary no longer approved
        routing.select(cfg, 'sql_generator', {}, {SMALL: APPROVED[SMALL]})


def test_second_ranked_model_is_backup_only_when_allowed():
    cfg = _cfg(method='automatic', priority='accuracy')
    assert routing.select(cfg, 'query_sense', METRICS, APPROVED).backup is None
    assert routing.select({**cfg, 'on_failure': 'backup'}, 'query_sense', METRICS, APPROVED).backup == SMALL


def test_metrics_need_ten_tests_and_refresh_after_price_change(client, admin):
    org = routing.org_key_for(admin.id)
    routing.approved_models(org)
    def add(count, start, status):
        db.session.add_all([RoutingTestResult(org_key=org, case_id=start + i, step='sql_generator',
                                              model_key=BIG, status=status) for i in range(count)])
        db.session.commit()
    add(9, 0, 'passed')
    assert routing.compute_metrics(org)['sql_generator'][BIG]['accuracy'] is None
    add(1, 50, 'failed')
    add(3, 90, 'not_used')     # says nothing about accuracy
    assert routing.compute_metrics(org)['sql_generator'][BIG]['accuracy'] == 90.0

    assert routing.get_metrics(org)['sql_generator'][BIG]['cost'] is None    # unknown price, not free
    row = ApprovedModel.query.filter_by(org_key=org, model_key=BIG).one()
    client.patch(f'/api/model-routing/approved/{row.id}', json={'input_per_1m': 4, 'output_per_1m': 20}, headers=_h(admin))
    assert routing.get_metrics(org)['sql_generator'][BIG]['cost'] == pytest.approx((2000 * 4 + 300 * 20) / 1e6)


# ---------------------------------------------------------------- approval

def test_unapproved_model_is_blocked_with_routing_off(admin):
    llm = _llm()
    with runtime.request_scope(admin.id, 'ACME') as state, pytest.raises(runtime.ModelNotApprovedError):
        tracked_invoke(llm, 'secret', purpose='rag.answer', model_name='gpt-unknown', user_id=admin.id)
    llm.invoke.assert_not_called()
    result = runtime._finalise(state, {'answer': 'generic error', 'table': [1]})
    assert 'not approved' in result['answer'] and result['table'] == []


def test_unapproved_local_model_is_blocked(admin):
    with patch('requests.post') as post, pytest.raises(runtime.ModelNotApprovedError):
        runtime.ollama_post('http://o', json={'model': 'mystery', 'prompt': 'x'}, timeout=1,
                            purpose='rag.answer', user_id=admin.id)
    post.assert_not_called()


def test_cloud_and_local_copies_of_a_model_are_separate_approvals(admin):
    org = routing.org_key_for(admin.id)
    routing.approve_model(org, 'ollama://deepseek-r1')
    assert routing.is_approved(org, 'ollama://deepseek-r1:latest')
    assert not routing.is_approved(org, 'api://deepseek-r1')


def test_model_in_use_cannot_be_unapproved(client, admin):
    _save(client, admin)
    row = ApprovedModel.query.filter_by(model_key=BIG).one()
    res = client.delete(f'/api/model-routing/approved/{row.id}', headers=_h(admin))
    assert res.status_code == 409 and 'overall primary' in res.json['message']


def test_admins_new_model_is_approved_but_employees_waits(client, admin):
    org = routing.org_key_for(admin.id)
    routing.get_settings(org)
    employee = _user('emp', role='user')
    body = {'name': 'n', 'provider': 'openai'}
    assert client.post('/api/model-config/configurations', json={**body, 'model': 'api://gpt-a'}, headers=_h(admin)).status_code == 201
    assert client.post('/api/model-config/configurations', json={**body, 'model': 'api://gpt-e'}, headers=_h(employee)).status_code == 201
    assert routing.is_approved(org, 'api://gpt-a') and not routing.is_approved(org, 'api://gpt-e')
    assert client.get('/api/model-routing', headers=_h(admin)).json['waiting_models'] == ['api://gpt-e']


def test_no_model_call_bypasses_the_two_doors():
    """Every LLM call must go through tracked_invoke or ollama_post."""
    root = pathlib.Path(__file__).resolve().parents[1] / 'app'
    # Not imported anywhere: superseded by router_service.py.
    unused = {'router_services.py'}
    allowed = {('llm_call_logger.py', 'llm.invoke(messages)'), ('warehouse_generator.py', 'structured_llm.invoke(['),
               ('base.py', 'requests.post(url, json=json_body'),              # cloud guardrail engines
               ('model_routing_runtime.py', ').invoke(messages)'), ('model_routing_runtime.py', 'requests.post('),
               ('api_services.py', 'requests.post(url=full_target_url'),       # the customer's own API tool
               ('warehouse_generator.py', 'structured_llm.invoke(['),         # calls ensure_allowed itself
               ('llm_call_logger.py', 'resp = requests.post(url, json=payload')}  # docstring example
    found = []
    for path in root.rglob('*.py'):
        if path.name in unused:
            continue
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.lstrip().startswith('#') or not re.search(r'\.invoke\(|requests\.post\(', line):
                continue
            if '`' in line or any(path.name == n and text in line for n, text in allowed):
                continue
            found.append(f'{path.name}: {line.strip()}')
    assert [f for f in found if 'email_service' not in f] == []


# ----------------------------------------------------------------- backups

def _run(admin, llm, model=BIG, purpose='sql_generator.generate_sql'):
    runtime.activate_step('sql_generator', admin.id)
    return tracked_invoke(llm, 'q', purpose=purpose, model_name=routing.display_name(model), user_id=admin.id)


def test_backup_is_used_once_on_outage_and_logged(client, admin):
    _save(client, admin, on_failure='backup', backup_model=SMALL)
    backup = _llm('from backup')
    with runtime.request_scope(admin.id, 'ACME') as state, \
            patch.object(runtime, 'build_chat_model', return_value=backup) as build:
        assert _run(admin, _llm(error=_Fail(503))).content == 'from backup'
    assert build.call_args.args[:2] == (SMALL, 'key-small')
    backup.invoke.assert_called_once()
    assert state.problems == []
    failed, ok = LLMCallLog.query.order_by(LLMCallLog.id).all()
    assert (failed.model, failed.status, failed.routing_backup_used) == ('gpt-big', 'error', False)
    assert (ok.model, ok.routing_backup_used, ok.routing_method, ok.routing_step) == ('claude-small', True, 'fixed', 'sql_generator')
    assert failed.request_id == ok.request_id

    data = client.get('/api/model-routing/usage', headers=_h(admin)).json['questions'][0]
    assert data['backup_used'] is True and len(data['calls']) == 2
    assert 'prompt_preview' not in data['calls'][0]


def test_failing_backup_is_not_retried(client, admin):
    _save(client, admin, on_failure='backup', backup_model=SMALL)
    backup = _llm(error=_Fail(503))
    with runtime.request_scope(admin.id, 'ACME') as state, \
            patch.object(runtime, 'build_chat_model', return_value=backup), pytest.raises(_Fail):
        _run(admin, _llm(error=_Fail(429)))
    backup.invoke.assert_called_once()
    assert 'unavailable' in state.problems[0][1]


@pytest.mark.parametrize('status', [400, 401, 403])
def test_bad_key_or_request_does_not_use_backup(client, admin, status):
    _save(client, admin, on_failure='backup', backup_model=SMALL)
    with runtime.request_scope(admin.id, 'ACME'), patch.object(runtime, 'build_chat_model') as build, \
            pytest.raises(_Fail):
        _run(admin, _llm(error=_Fail(status)))
    build.assert_not_called()


def test_stop_is_the_default_and_ends_the_pipeline(client, admin):
    _save(client, admin)
    with runtime.request_scope(admin.id, 'ACME'), patch.object(runtime, 'build_chat_model') as build:
        with pytest.raises(_Fail):
            _run(admin, _llm(error=_Fail(503)))
        with pytest.raises(routing.RoutingError):
            runtime.raise_if_stopped('sql_generator')
    build.assert_not_called()


def test_failed_narration_does_not_stop_a_good_answer(client, admin):
    _save(client, admin)
    with runtime.request_scope(admin.id, 'ACME') as state:
        with pytest.raises(_Fail):
            _run(admin, _llm(error=_Fail(503)), purpose='sql_generator.narration')
        runtime.raise_if_stopped('sql_generator')
    assert runtime._finalise(state, {'answer': '42', 'table': []})['answer'] == '42'


def test_local_model_backs_up_to_cloud_in_ollama_shape(client, admin):
    _save(client, admin, primary_model=LOCAL, on_failure='backup', backup_model=SMALL)
    with runtime.request_scope(admin.id, 'ACME'), patch('requests.post', side_effect=requests.ConnectionError('down')), \
            patch.object(runtime, 'build_chat_model', return_value=_llm('SELECT 1')):
        runtime.activate_step('sql_generator', admin.id)
        from app.services.databridge_services.ollama_client import ollama_generate
        text, _ = ollama_generate('http://o', 'llama2:7b', 'q', purpose='sql_generator.generate_sql', user_id=admin.id)
    assert text == 'SELECT 1'
    last = LLMCallLog.query.order_by(LLMCallLog.id.desc()).first()
    assert (last.model, last.provider, last.routing_backup_used) == ('claude-small', 'api', True)


# ----------------------------------------------------- pipeline + tests

def test_pipeline_ends_with_the_clear_message(client, admin):
    _save(client, admin)
    ApprovedModel.query.filter_by(model_key=BIG).delete()    # removed behind the API's back
    db.session.commit()
    with runtime.request_scope(admin.id, 'ACME'), patch.object(langgraph_agent.time, 'sleep'), \
            patch.object(langgraph_agent, '_build_schema_for_user', return_value={'tables': {}}), \
            patch.object(langgraph_agent, '_build_db_config_for_user', return_value=None):
        out = langgraph_agent.run_data_bridge_agent('q', session_id='s', model_name=SMALL, user_id=admin.id)
    assert out['chat_ui']['error'] is True
    assert 'no longer approved' in out['chat_ui']['answer']


def test_matches_expected():
    assert matches_expected({'answer': 'Total is 1,234.5 for North', 'table': []}, '1234.5\nnorth')
    assert matches_expected({'answer': '', 'table': [{'n': 7}]}, '7')
    assert not matches_expected({'answer': 'Total is 1300', 'table': []}, '1234.5')
    assert not matches_expected({'answer': '7', 'error': True}, '7')
    assert not matches_expected({'answer': 'done', 'table': [{'n': i} for i in range(500)]}, '7')


def test_known_answer_run_switches_only_the_tested_step(client, admin):
    _save(client, admin)
    client.post('/api/model-routing/tests', json={'question': 'How many?', 'expected': '42'}, headers=_h(admin))
    case = RoutingTestCase.query.one()
    seen = {}

    def answer(question, **kw):
        for step in ('query_sense', 'sql_generator'):
            route = runtime.activate_step(step, kw['user_id'])
            seen[step] = route.model
            tracked_invoke(_llm(), 'q', purpose=f'{step}.x', model_name=routing.display_name(route.model),
                           user_id=kw['user_id'])
        return {'answer': 'There are 42.', 'table': []}

    def run(step):
        with patch('app.routes.chat_routes.router_service.get_smart_response', side_effect=answer):
            return client.post(f'/api/model-routing/tests/{case.id}/run', json={'step': step, 'model': SMALL},
                               headers=_h(admin)).json['result']['status']
    assert run('sql_generator') == 'passed'
    assert seen == {'query_sense': BIG, 'sql_generator': SMALL}
    assert run('document_answer') == 'not_used'     # the question never reached that step


def test_real_router_entry_reports_blocked_model(admin):
    """End to end through get_smart_response's fast path."""
    from app.services.router_service import RouterService
    with patch('app.services.router_service.classify_query_heuristic', return_value='GENERAL'), \
            patch('time.sleep'):
        out = RouterService().get_smart_response('hi', model_name='api://gpt-unapproved', custom_key='k',
                                                 company_code='ACME', user_id=admin.id)
    assert out['error'] is True and 'not approved' in out['answer']


# ----------------------------------------------------- reference SQL + CSV

def test_matches_rows():
    from decimal import Decimal
    from app.services.model_routing_tests import matches_rows
    wanted = [('North', Decimal('10')), ('South', Decimal('20.5'))]
    good = [{'region': 'south', 'n': 20.5, 'extra': 'x'}, {'region': 'North', 'n': 10}]
    assert matches_rows({'table': good}, wanted)
    assert not matches_rows({'table': good + [{'region': 'East', 'n': 1}]}, wanted)          # too many rows
    assert not matches_rows({'table': [{'region': 'South', 'n': 10}, {'region': 'North', 'n': 20.5}]}, wanted)
    assert not matches_rows({'table': good, 'error': True}, wanted)
    assert matches_rows({'table': [], 'answer': 'North has 10 and South has 20.5.'}, wanted)
    assert not matches_rows({'table': [], 'answer': 'North has 10.'}, wanted)


@pytest.mark.parametrize('sql', ['DELETE FROM loans', 'SELECT 1; DROP TABLE loans', '', 'EXPLAIN SELECT 1'])
def test_reference_sql_must_be_one_select(client, admin, sql):
    res = client.post('/api/model-routing/tests', json={'question': 'q', 'reference_sql': sql}, headers=_h(admin))
    assert res.status_code == 400


def test_import_csv_skips_duplicates_and_explains_errors(client, admin):
    def load(text):
        return client.post('/api/model-routing/tests/import', json={'csv': text}, headers=_h(admin))
    text = '\ufeffQuestion,expected,reference_sql\r\n"How many, total?",42,\r\nTotals?,,SELECT 1;\r\n'
    first = load(text)
    assert (first.status_code, first.json['added'], first.json['skipped']) == (201, 2, 0)
    assert first.json['cases'][1]['reference_sql'] == 'SELECT 1'
    assert load(text).json['skipped'] == 2
    assert 'Row 2' in load('question,expected\nno answer,\n').json['message']
    assert load('a,b\n1,2\n').status_code == 400


@pytest.mark.parametrize('folder', ['demo_lending', 'demo_manufacturing'])
def test_shipped_question_files_are_valid(folder):
    from app.services.model_routing_tests import parse_csv
    path = pathlib.Path(__file__).resolve().parents[1] / folder / 'test_questions.csv'
    cases = parse_csv(path.read_text(encoding='utf-8'))
    assert len(cases) == 25 and len({c['question'] for c in cases}) == 25


def test_reference_sql_without_a_database_is_a_clear_error(client, admin):
    client.post('/api/model-routing/tests', json={'question': 'q', 'reference_sql': 'SELECT 1'}, headers=_h(admin))
    case = RoutingTestCase.query.one()
    res = client.post(f'/api/model-routing/tests/{case.id}/run', json={'step': 'sql_generator', 'model': SMALL},
                      headers=_h(admin))
    assert res.status_code == 400 and 'no PostgreSQL connection' in res.json['message']
    assert RoutingTestResult.query.count() == 0


# ------------------------------------------- local-to-cloud fallback, guardrails

def _local_down(admin, chat_model, key='k'):
    from app.services.databridge_services.ollama_client import ollama_generate
    from app.services.ollama_fallback import request_context
    cloud = _llm('SELECT 1')
    with runtime.request_scope(admin.id, 'ACME'), request_context(chat_model, key, user_id=admin.id), \
            patch('requests.post', side_effect=requests.ConnectionError('down')), \
            patch('app.services.llm_providers.resolve_dynamic_llm', return_value=cloud):
        runtime.activate_step('sql_generator', admin.id)
        try:
            return ollama_generate('http://o', 'llama2:7b', 'q', purpose='sql_generator.generate_sql', user_id=admin.id)[0], cloud
        except Exception as exc:
            return exc, cloud


def test_automatic_cloud_fallback_only_uses_approved_models(admin):
    routing.get_settings(routing.org_key_for(admin.id))
    assert _local_down(admin, BIG)[0] == 'SELECT 1'
    result, cloud = _local_down(admin, 'api://gpt-unapproved')
    assert isinstance(result, requests.ConnectionError)
    cloud.invoke.assert_not_called()


def test_with_routing_on_stop_means_no_automatic_fallback(client, admin):
    _save(client, admin, primary_model=LOCAL)
    result, cloud = _local_down(admin, BIG)
    assert isinstance(result, requests.ConnectionError)
    cloud.invoke.assert_not_called()


def test_unapproved_local_model_is_not_answered_by_another(admin):
    routing.get_settings(routing.org_key_for(admin.id))
    ApprovedModel.query.filter_by(model_key=LOCAL).delete()
    db.session.commit()
    result, cloud = _local_down(admin, BIG)
    assert isinstance(result, runtime.ModelNotApprovedError)
    cloud.invoke.assert_not_called()


def _enforced():
    import copy
    from app.services.guardrails.context import GuardContext, guard_scope
    from app.services.guardrails.policy import DEFAULT_POLICY
    policy = copy.deepcopy(DEFAULT_POLICY)
    policy['general']['monitor_mode'] = False
    return guard_scope(GuardContext('t', policy))


def test_local_model_gets_real_values_and_its_cloud_backup_gets_tokens(client, admin):
    from app.services.guardrails.context import protect_rows
    _save(client, admin, primary_model=LOCAL, on_failure='backup', backup_model=SMALL)
    cloud = _llm('Top: [[PERSON_NAME_1]]')
    with _enforced(), runtime.request_scope(admin.id, 'ACME'), patch.object(runtime, 'build_chat_model', return_value=cloud), \
            patch('requests.post', side_effect=requests.ConnectionError('down')) as post:
        runtime.activate_step('general_answer', admin.id)
        prompt = str(protect_rows([{'customer_name': 'Asha Verma'}]))
        out = runtime.ollama_post('http://o', json={'model': 'llama2:7b', 'prompt': prompt}, timeout=1,
                                  purpose='general.answer', user_id=admin.id)
    assert 'Asha Verma' in post.call_args.kwargs['json']['prompt']
    assert 'Asha' not in str(cloud.invoke.call_args)


def test_accuracy_tests_apply_the_guardrails(client, admin):
    from app.services.guardrails import context
    client.post('/api/model-routing/tests', json={'question': 'q', 'expected': '1'}, headers=_h(admin))
    seen = []

    def answer(question, **kw):
        seen.append(context.current())
        return {'answer': '1', 'table': []}
    with patch('app.routes.chat_routes.router_service.get_smart_response', side_effect=answer):
        client.post(f'/api/model-routing/tests/{RoutingTestCase.query.one().id}/run',
                    json={'step': 'sql_generator', 'model': SMALL}, headers=_h(admin))
    assert seen[0] is not None and context.current() is None

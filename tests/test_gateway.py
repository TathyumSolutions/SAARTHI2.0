"""
Saarthi Gateway (docs/SAARTHI_GATEWAY_DESIGN.md):

  1. API keys: shown once, stored hashed, refused when revoked, expired,
     wrongly scoped, or when the owner has the Gateway turned off.
  2. Settings > Saarthi Gateway routes: login token only, own keys only.
  3. REST API (/api/v1/*): key or login token, scopes enforced, answers
     tagged in Query Logs with their channel.
  4. MCP server: a real Streamable HTTP server (uvicorn) read by Saarthi's
     own MCP client - so the outbound server and the inbound MCP Servers
     data source are tested against each other, end to end.
"""
import socket
import threading
import time
from datetime import datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token

from app import create_app, db, limiter
from app.models.gateway_api_key import GatewayApiKey
from app.models.mcp_connector import AUTH_BEARER, McpConnector
from app.models.query_log import QueryLog
from app.models.user import User
from app.services import mcp_client_service
from app.services.gateway import keys as gateway_keys
from app.services.gateway import service as gateway_service

FAKE_ANSWER = {
    "answer": "Revenue is 42.", "sql": "SELECT 42", "table": [{"region": "N", "revenue": 20}, {"region": "S", "revenue": 22}],
    "chart": {}, "insights": ["up"], "steps": ["s1"], "guardrails": None, "query_code": "QUERY00001",
}


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app('testing')
    app.instance_path = str(tmp_path / "instance")
    limiter.enabled = False
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def fake_router(monkeypatch):
    """Stands in for the router/LLM stack: records the call, writes the
    QueryLog row the real router would, and returns a fixed answer."""
    calls = []

    def run_guarded(router, query, **kwargs):
        calls.append({"query": query, **kwargs})
        db.session.add(QueryLog(query_code=FAKE_ANSWER["query_code"], user_id=kwargs["user_id"],
                                question=query, answer=FAKE_ANSWER["answer"], router_decision="DB"))
        db.session.commit()
        return dict(FAKE_ANSWER)

    import app.routes.chat_routes as chat_routes
    import app.services.guardrails.pipeline as pipeline
    import app.services.model_selection_service as model_selection
    import app.services.visual_bundle as visual_bundle
    monkeypatch.setattr(pipeline, "run_guarded", run_guarded)
    monkeypatch.setattr(model_selection, "get_user_main_model", lambda user_id: "api://gpt-test")
    monkeypatch.setattr(chat_routes, "resolve_model_credentials", lambda model, company, *a, **k: ("", ""))
    monkeypatch.setattr(visual_bundle, "attach_visual_bundle", lambda *a, **k: None)
    monkeypatch.setattr(gateway_service, "_router", lambda: object())
    return calls


def _user(email, gateway_enabled=True, role='admin'):
    user = User(name=email.split('@')[0], email=email, password_hash='x', role=role, status='active',
                email_verified=True, gateway_enabled=gateway_enabled)
    db.session.add(user)
    db.session.commit()
    return user


def _login(user):
    return {'Authorization': f'Bearer {create_access_token(identity=str(user.id))}'}


def _key_headers(raw):
    return {'Authorization': f'Bearer {raw}'}


# ---------------------------------------------------------------- 1. keys

def test_key_is_shown_once_and_stored_hashed(app):
    user = _user('a@x.com')
    row, raw = gateway_keys.create_key(user, 'BI refresh')
    assert raw.startswith('sg_') and len(raw) > 40
    assert row.key_hash == gateway_keys.hash_key(raw) and raw not in (row.key_hash, row.key_prefix)
    assert raw.startswith(row.key_prefix)
    assert 'secret' not in row.to_dict() and raw not in str(row.to_dict())
    assert set(row.scopes) == {'query', 'read', 'export'}


def test_verify_key_accepts_only_live_keys_of_enabled_users(app):
    user = _user('a@x.com')
    row, raw = gateway_keys.create_key(user, 'k')

    principal = gateway_keys.verify_key(raw, channel='API')
    assert principal.user.id == user.id and principal.api_key.id == row.id
    assert row.last_used_at is not None and row.last_used_channel == 'API'

    assert gateway_keys.verify_key(raw[:-2] + 'xx', channel='API') is None
    assert gateway_keys.verify_key('not-a-key', channel='API') is None

    user.gateway_enabled = False
    db.session.commit()
    assert gateway_keys.verify_key(raw, channel='API') is None
    user.gateway_enabled = True
    db.session.commit()

    row.expires_at = datetime.utcnow() - timedelta(seconds=1)
    db.session.commit()
    assert gateway_keys.verify_key(raw, channel='API') is None
    row.expires_at = None
    db.session.commit()

    gateway_keys.revoke_key(user, row.id)
    assert gateway_keys.verify_key(raw, channel='API') is None


def test_key_input_is_validated(app):
    user = _user('a@x.com')
    with pytest.raises(gateway_keys.GatewayKeyError):
        gateway_keys.create_key(user, '  ')
    with pytest.raises(gateway_keys.GatewayKeyError):
        gateway_keys.create_key(user, 'k', scopes=['admin'])
    with pytest.raises(gateway_keys.GatewayKeyError):
        gateway_keys.create_key(user, 'k', expires_in_days=0.5)
    row, _ = gateway_keys.create_key(user, 'k', scopes=['read'], expires_in_days=30)
    assert row.scopes == ['read'] and row.expires_at > datetime.utcnow() + timedelta(days=29)


# ------------------------------------------------------- 2. settings routes

def test_settings_routes_manage_only_own_keys(client):
    alice, bob = _user('alice@x.com', gateway_enabled=False), _user('bob@x.com')

    state = client.get('/api/gateway', headers=_login(alice)).get_json()
    assert state['enabled'] is False and state['keys'] == []
    assert state['rest_base_url'].endswith('/api/v1') and state['mcp_url'].endswith('/mcp')

    assert client.put('/api/gateway/settings', json={'enabled': 'yes'}, headers=_login(alice)).status_code == 400
    assert client.put('/api/gateway/settings', json={'enabled': True}, headers=_login(alice)).get_json() == {'enabled': True}

    created = client.post('/api/gateway/keys', json={'name': 'Agent', 'scopes': ['query']}, headers=_login(alice))
    assert created.status_code == 201
    secret, key_id = created.get_json()['secret'], created.get_json()['key']['id']
    listed = client.get('/api/gateway', headers=_login(alice)).get_json()['keys']
    assert [k['id'] for k in listed] == [key_id] and secret not in str(listed)

    # Bob can't see or revoke Alice's key; a key can't manage keys.
    assert client.get('/api/gateway', headers=_login(bob)).get_json()['keys'] == []
    assert client.delete(f'/api/gateway/keys/{key_id}', headers=_login(bob)).status_code == 404
    # (flask-jwt-extended answers 422: an API key is not a login token)
    assert client.get('/api/gateway', headers=_key_headers(secret)).status_code in (401, 422)

    assert client.delete(f'/api/gateway/keys/{key_id}', headers=_login(alice)).get_json()['key']['status'] == 'revoked'


# -------------------------------------------------------------- 3. REST API

def test_rest_chat_with_key_answers_and_tags_query_log(client, fake_router):
    user = _user('a@x.com')
    row, raw = gateway_keys.create_key(user, 'k')

    res = client.post('/api/v1/chat', json={'query': 'Revenue by region?'}, headers=_key_headers(raw))
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body['answer'] == 'Revenue is 42.' and body['model'] == 'api://gpt-test'
    assert body['query_code'] == 'QUERY00001' and body['session_id'].startswith('gw-')
    assert body['result_id'] and body['result_row_count'] == 2

    call = fake_router[0]
    assert call['user'].id == user.id and call['channel'] == 'api' and call['company_code'] == user.company_code

    log = QueryLog.query.filter_by(query_code='QUERY00001').one()
    assert log.channel == 'API' and log.api_key_id == row.id

    rows = client.get(f"/api/v1/results/{body['result_id']}/rows?limit=1", headers=_key_headers(raw)).get_json()
    assert rows['row_count'] == 2 and len(rows['rows']) == 1 and rows['has_more'] is True
    export = client.get(f"/api/v1/results/{body['result_id']}/export", headers=_key_headers(raw))
    assert export.status_code == 200 and export.data[:2] == b'PK'


def test_rest_rejects_bad_keys_and_missing_scopes(client, fake_router):
    user = _user('a@x.com')
    _, read_only = gateway_keys.create_key(user, 'reader', scopes=['read'])

    assert client.post('/api/v1/chat', json={'query': 'q'}).status_code == 401
    assert client.post('/api/v1/chat', json={'query': 'q'}, headers=_key_headers('sg_wrong')).status_code == 401
    res = client.post('/api/v1/chat', json={'query': 'q'}, headers=_key_headers(read_only))
    assert res.status_code == 403 and 'query' in res.get_json()['error']
    assert client.get('/api/v1/results/abc/export', headers=_key_headers(read_only)).status_code == 403
    assert client.get('/api/v1/datasources', headers=_key_headers(read_only)).status_code == 200
    assert fake_router == []


def test_rest_chat_still_accepts_login_token(client, fake_router):
    user = _user('a@x.com', gateway_enabled=False)
    res = client.post('/api/v1/chat', json={'query': 'q'}, headers=_login(user))
    assert res.status_code == 200 and res.get_json()['answer'] == 'Revenue is 42.'
    assert client.post('/api/v1/chat', json={}, headers=_login(user)).status_code == 400


def test_results_are_private_to_their_owner(client, fake_router):
    alice, bob = _user('alice@x.com'), _user('bob@x.com')
    _, alice_key = gateway_keys.create_key(alice, 'k')
    _, bob_key = gateway_keys.create_key(bob, 'k')
    result_id = client.post('/api/v1/chat', json={'query': 'q'}, headers=_key_headers(alice_key)).get_json()['result_id']
    assert client.get(f'/api/v1/results/{result_id}/rows', headers=_key_headers(bob_key)).status_code == 404


def test_datasources_lists_only_visible_ones(client):
    alice, bob = _user('alice@x.com'), _user('bob@x.com')
    _, alice_key = gateway_keys.create_key(alice, 'k')
    db.session.add(McpConnector(name='Inventory', server_url='https://mcp.example.com/mcp', description='Stock levels',
                                tools_snapshot=[{'name': 'stock', 'description': 'Stock by SKU', 'input_schema': {}}],
                                enabled_tools=['stock'], created_by_user_id=alice.id))
    db.session.add(McpConnector(name='Bob private', server_url='https://b.example.com/mcp', description='x',
                                created_by_user_id=bob.id))
    db.session.commit()

    items = client.get('/api/v1/datasources?type=mcp', headers=_key_headers(alice_key)).get_json()['datasources']
    assert [d['name'] for d in items] == ['Inventory'] and items[0]['tool_count'] == 1
    inventory_id = items[0]['id']
    detail = client.get(f'/api/v1/datasources/mcp/{inventory_id}', headers=_key_headers(alice_key)).get_json()
    assert detail['summary']['tools'] == [{'name': 'stock', 'description': 'Stock by SKU'}]
    bob_id = McpConnector.query.filter_by(name='Bob private').one().id
    assert client.get(f'/api/v1/datasources/mcp/{bob_id}', headers=_key_headers(alice_key)).status_code == 404
    assert client.get('/api/v1/datasources?type=nope', headers=_key_headers(alice_key)).status_code == 400


def test_old_api_mode_url_redirects_to_settings(client):
    res = client.get('/api_mode')
    assert res.status_code == 302 and res.headers['Location'].endswith('/settings#gateway')


# ------------------------------------------------------- 4. MCP end to end

def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@pytest.fixture
def mcp_server(app, monkeypatch):
    """Saarthi's MCP server on a real port, served by uvicorn."""
    import uvicorn
    from app.services.gateway.mcp_server import build_asgi_app

    # The test server is on localhost, which the SSRF guard (rightly) blocks.
    monkeypatch.setattr(mcp_client_service, "is_safe_url", lambda url: (True, ""))
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(build_asgi_app(app), host='127.0.0.1', port=port, log_level='warning'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "MCP test server did not start"
    yield f'http://127.0.0.1:{port}/mcp'
    server.should_exit = True
    thread.join(timeout=10)


def _connector(url, raw_key, tools):
    return McpConnector(name='Saarthi itself', server_url=url, auth_type=AUTH_BEARER,
                        auth_token=raw_key, enabled_tools=tools, created_by_user_id=0)


def test_mcp_server_lists_tools_to_saarthis_own_client(app, mcp_server):
    user = _user('a@x.com')
    _, raw = gateway_keys.create_key(user, 'mcp')

    discovered = mcp_client_service.discover(mcp_server, AUTH_BEARER, None, raw)
    names = {t['name'] for t in discovered['tools']}
    assert names == {'ask_question', 'list_data_sources', 'describe_data_source', 'get_result_rows'}
    assert discovered['server_info']['name'] == 'saarthi'
    ask = next(t for t in discovered['tools'] if t['name'] == 'ask_question')
    assert 'question' in ask['input_schema']['properties']


def test_mcp_tools_act_as_the_keys_owner(app, mcp_server, fake_router):
    user = _user('a@x.com')
    row, raw = gateway_keys.create_key(user, 'mcp')
    db.session.add(McpConnector(name='Inventory', server_url='https://mcp.example.com/mcp', description='Stock',
                                created_by_user_id=user.id))
    db.session.commit()
    connector = _connector(mcp_server, raw, ['list_data_sources', 'ask_question'])

    listed = mcp_client_service.call_tool(connector, 'list_data_sources', {'type': 'mcp'})
    assert not listed.is_error and listed.structured['count'] == 1
    assert listed.structured['datasources'][0]['name'] == 'Inventory'

    answer = mcp_client_service.call_tool(connector, 'ask_question', {'question': 'Revenue by region?'})
    assert not answer.is_error, answer.text
    assert answer.structured['answer'] == 'Revenue is 42.' and 'steps' not in answer.structured
    assert fake_router[0]['user'].id == user.id
    db.session.expire_all()
    log = QueryLog.query.filter_by(query_code='QUERY00001').one()
    assert log.channel == 'MCP' and log.api_key_id == row.id


def test_mcp_server_refuses_bad_or_disabled_keys(app, mcp_server):
    user = _user('a@x.com')
    row, raw = gateway_keys.create_key(user, 'mcp', scopes=['read'])

    with pytest.raises(mcp_client_service.McpClientError):
        mcp_client_service.discover(mcp_server, AUTH_BEARER, None, 'sg_wrong')
    with pytest.raises(mcp_client_service.McpClientError):
        mcp_client_service.discover(mcp_server, None, None, None)

    # Missing scope: a tool error the model can read, not a crash.
    connector = _connector(mcp_server, raw, ['ask_question'])
    result = mcp_client_service.call_tool(connector, 'ask_question', {'question': 'q'})
    assert result.is_error and "'query' scope" in result.text

    # Revoked between requests: refused at once.
    gateway_keys.revoke_key(user, row.id)
    with pytest.raises(mcp_client_service.McpClientError):
        mcp_client_service.discover(mcp_server, AUTH_BEARER, None, raw)


# ------------------------------------------- inbound MCP servers (unit level)

def test_llm_tool_names_are_valid_and_resolve_back(app):
    connector = McpConnector(name='Inventory System (EU)', server_url='https://x', created_by_user_id=1,
                             tools_snapshot=[{'name': 'get.stock', 'description': 'Stock', 'input_schema': {
                                 'type': 'object', 'properties': {'sku': {'type': 'string'}}}},
                                             {'name': 'off_tool', 'description': 'x', 'input_schema': {}}],
                             enabled_tools=['get.stock'])
    tools = mcp_client_service.llm_tools_for([connector])
    assert len(tools) == 1
    fn = tools[0]['function']
    assert fn['name'] == 'mcp_Inventory_System_EU_get_stock'
    assert fn['parameters']['properties'] == {'sku': {'type': 'string'}}
    assert mcp_client_service.resolve_llm_tool([connector], fn['name']) == (connector, 'get.stock')
    assert mcp_client_service.resolve_llm_tool([connector], 'mcp_Inventory_System_EU_off_tool') == (None, None)
    assert len(mcp_client_service.llm_tool_name('x' * 80, 'y')) == 64


def test_call_tool_refuses_disabled_tools(app):
    connector = McpConnector(name='S', server_url='https://mcp.example.com/mcp', enabled_tools=['a'], created_by_user_id=1)
    with pytest.raises(mcp_client_service.McpClientError):
        mcp_client_service.call_tool(connector, 'b', {})


def test_ssrf_guard_blocks_internal_mcp_urls(app):
    with pytest.raises(mcp_client_service.McpClientError):
        mcp_client_service.discover('http://127.0.0.1:9/mcp')
    with pytest.raises(mcp_client_service.McpClientError):
        mcp_client_service.discover('file:///etc/passwd')


def test_connector_save_and_sync_keep_tool_choices(app, monkeypatch):
    from app.services import mcp_connector_service as service
    user, other = _user('a@x.com'), _user('b@x.com', role='user')
    tools_v1 = [{'name': 'a', 'title': None, 'description': '', 'input_schema': {}},
                {'name': 'b', 'title': None, 'description': '', 'input_schema': {}}]
    tools_v2 = tools_v1 + [{'name': 'c', 'title': None, 'description': '', 'input_schema': {}}]
    discovery = {'server_info': {'name': 'srv', 'version': '1', 'protocol_version': '2025-11-25'}, 'tools': tools_v1}
    monkeypatch.setattr(mcp_client_service, 'discover', lambda *a, **k: discovery)

    base = {'name': 'Srv', 'server_url': 'https://mcp.example.com/mcp', 'description': 'Data',
            'auth_type': 'Bearer Token', 'auth_token': 'secret'}
    with pytest.raises(service.McpConnectorError):
        service.save(user, {**base, 'description': ''})
    connector = service.save(user, {**base, 'enabled_tools': ['b']})
    assert connector.enabled_tools == ['b'] and connector.auth_token

    discovery['tools'] = tools_v2
    connector = service.sync(user, connector.id)
    assert connector.enabled_tools == ['b', 'c']  # 'a' stays off as chosen; new tool 'c' is turned on

    with pytest.raises(service.McpConnectorError):
        service.sync(other, connector.id)
    with pytest.raises(service.McpConnectorError):
        service.save(other, {**base, 'name': 'Srv'})  # name taken
    assert service.visible_connectors(other.id) == []
    service.delete(user, connector.id)
    assert McpConnector.query.count() == 0


def test_router_api_track_calls_an_mcp_server_tool(app, monkeypatch):
    """The router offers the user's enabled MCP tools next to REST
    connectors; when the model picks one, it is called over MCP and its
    result answers the question."""
    from types import SimpleNamespace

    from app.services import api_services

    user = _user('a@x.com')
    other = _user('b@x.com')
    db.session.add(McpConnector(
        name='Inventory', server_url='https://mcp.example.com/mcp', description='Stock levels', created_by_user_id=user.id,
        tools_snapshot=[{'name': 'get_stock', 'description': 'Stock for a SKU',
                         'input_schema': {'type': 'object', 'properties': {'sku': {'type': 'string'}}}}],
        enabled_tools=['get_stock']))
    db.session.commit()

    tools = api_services.fetch_and_translate_tools(user_id=user.id)
    assert [t['function']['name'] for t in tools] == ['mcp_Inventory_get_stock']
    assert api_services.fetch_and_translate_tools(user_id=other.id) == []
    assert api_services.fetch_and_translate_tools() == []  # no user: REST connectors only, as before

    called = {}

    def fake_call_tool(connector, tool_name, arguments):
        called.update(connector=connector.name, tool=tool_name, args=arguments)
        return mcp_client_service.McpToolResult(text='{"sku": "A1", "on_hand": 17}',
                                                structured={'sku': 'A1', 'on_hand': 17}, is_error=False)

    monkeypatch.setenv('OPENAI_API_KEY', 'sk-test')
    monkeypatch.setattr(api_services.time, 'sleep', lambda s: None)
    replies = {
        'api_tool.selection': SimpleNamespace(
            tool_calls=[{'name': 'mcp_Inventory_get_stock', 'args': {'sku': 'A1'}}], content=''),
        'api_tool.answer_refinement': SimpleNamespace(content='17 units of A1 on hand.'),
    }
    monkeypatch.setattr(api_services, 'tracked_invoke', lambda *a, purpose, **k: replies[purpose])
    monkeypatch.setattr(mcp_client_service, 'call_tool', fake_call_tool)

    result = api_services.ask_dynamic_model_with_tools('How many A1 do we have?', tools, 'api://gpt-test', session_id='t1')
    assert called == {'connector': 'Inventory', 'tool': 'get_stock', 'args': {'sku': 'A1'}}
    assert result['answer'] == '17 units of A1 on hand.' and not result['error']
    assert result['tool_call']['method'] == 'MCP' and result['tool_call']['tool_name'] == 'Inventory / get_stock'
    assert "on_hand" in result['grounding_context']

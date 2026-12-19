"""
Tests for follow-up questions keeping their chat's context
(app/services/conversation_context.py):

  1. A follow-up is rewritten into a stand-alone question from the chat's
     recent turns - and only when there are turns; a bad or failed rewrite
     falls back to the question as asked.
  2. RouterService answers the rewritten question, so every later layer
     (heuristics, self-learning reuse, data tracks, query log) sees it.
  3. The chat route loads the earlier turns server-side, only for their
     owner, stores each new exchange (never a guardrail-blocked one), and
     deletes them with the chat.
  4. A Gateway caller continuing a session gets that session's turns.
"""
import pytest
from flask_jwt_extended import create_access_token

from app import create_app, db, limiter
from app.models.chat import ChatMessage, ChatSession
from app.models.user import User
from app.services import conversation_context as ctx
from app.services import router_service

HISTORY = [
    {"role": "user", "content": "Total revenue by region for 2024"},
    {"role": "assistant", "content": "North 10, South 20\n\nSQL used:\nSELECT region, SUM(revenue) ..."},
]


# ---------------------------------------------------------------- 1. rewrite

def test_no_history_means_no_model_call():
    def llm(_messages):
        raise AssertionError("must not be called")
    assert ctx.rewrite_standalone("and for 2023?", [], llm) == "and for 2023?"


def test_follow_up_is_rewritten_with_the_conversation_in_the_prompt():
    seen = {}

    def llm(messages):
        seen["prompt"] = messages[-1].content
        return '"Total revenue by region for 2023"'

    assert ctx.rewrite_standalone("and for 2023?", HISTORY, llm) == "Total revenue by region for 2023"
    assert "Total revenue by region for 2024" in seen["prompt"]
    assert "and for 2023?" in seen["prompt"]


@pytest.mark.parametrize("reply", ["", "line one\nline two", "x" * 2000])
def test_unusable_rewrite_falls_back_to_the_question(reply):
    assert ctx.rewrite_standalone("and for 2023?", HISTORY, lambda m: reply) == "and for 2023?"


def test_failed_rewrite_falls_back_to_the_question():
    def llm(_messages):
        raise RuntimeError("model down")
    assert ctx.rewrite_standalone("and for 2023?", HISTORY, llm) == "and for 2023?"


def test_answer_summary_keeps_sql_columns_and_only_a_few_rows():
    table = [{"region": f"R{i}", "revenue": i} for i in range(50)]
    summary = ctx.summarize_response({"answer": "Revenue by region.", "sql": "SELECT region, revenue FROM t",
                                      "table": table})
    assert "SELECT region, revenue FROM t" in summary
    assert "50 row(s); columns: region, revenue" in summary
    assert "R0 | 0" in summary and "R2 | 2" in summary and "R3 |" not in summary


# ---------------------------------------------------------------- 2. router

def test_router_answers_the_rewritten_question(monkeypatch):
    received = {}

    def fake_inner(self, user_query, **kwargs):
        received["query"] = user_query
        received["history"] = kwargs["chat_history"]
        return {"answer": "ok", "steps": ["Routing"], "chain_of_thought": ["Routing"]}

    monkeypatch.setattr(router_service.RouterService, "_get_smart_response", fake_inner)
    monkeypatch.setattr(router_service, "select_router_model", lambda *a, **k: object())
    monkeypatch.setattr(router_service, "_router_text", lambda *a, **k: "Total revenue by region for 2023")
    monkeypatch.setattr(router_service, "_push_router_event", lambda *a, **k: None)

    result = router_service.RouterService().get_smart_response(
        "and for 2023?", model_name="api://gpt-test", session_id="s1", chat_history=HISTORY, user_id=1,
    )

    assert received["query"] == "Total revenue by region for 2023"
    assert received["history"] == HISTORY
    assert result["standalone_query"] == "Total revenue by region for 2023"
    assert result["steps"][0].startswith("Understanding Follow-up")
    assert result["steps"][1] == "Routing"


def test_router_makes_no_rewrite_call_without_history(monkeypatch):
    monkeypatch.setattr(router_service.RouterService, "_get_smart_response",
                        lambda self, q, **k: {"answer": q, "steps": []})

    def boom(*a, **k):
        raise AssertionError("no rewrite without history")
    monkeypatch.setattr(router_service, "select_router_model", boom)

    result = router_service.RouterService().get_smart_response("Revenue by region", session_id="s1", user_id=1)
    assert result["standalone_query"] == "Revenue by region" and result["steps"] == []


# ---------------------------------------------------------------- 3. chat route

@pytest.fixture
def app(tmp_path):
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
    """Stands in for the guarded router: records what it was given and
    answers with the question it was 'rewritten' into."""
    calls = []

    def run_guarded(router, query, **kwargs):
        calls.append({"query": query, **kwargs})
        if query.startswith("BLOCK"):
            return {"answer": "Blocked.", "execution_type": "blocked", "query_code": None}
        return {"answer": f"Answer to {query}", "sql": "SELECT 1", "table": [{"n": 1}],
                "standalone_query": f"standalone: {query}", "query_code": None}

    import app.routes.chat_routes as chat_routes
    import app.services.guardrails.pipeline as pipeline
    import app.services.result_export_service as result_export
    import app.services.visual_bundle as visual_bundle
    import app.services.gateway.service as gateway_service
    import app.services.model_selection_service as model_selection
    monkeypatch.setattr(chat_routes, "run_guarded", run_guarded)
    monkeypatch.setattr(pipeline, "run_guarded", run_guarded)
    monkeypatch.setattr(chat_routes, "attach_visual_bundle", lambda *a, **k: None)
    monkeypatch.setattr(visual_bundle, "attach_visual_bundle", lambda *a, **k: None)
    monkeypatch.setattr(chat_routes, "resolve_model_credentials", lambda *a, **k: ("", ""))
    monkeypatch.setattr(result_export, "save_result_export", lambda *a, **k: None)
    monkeypatch.setattr(model_selection, "get_user_main_model", lambda user_id: "api://gpt-test")
    monkeypatch.setattr(gateway_service, "_router", lambda: object())
    return calls


def _user(email):
    user = User(name=email.split('@')[0], email=email, password_hash='x', role='admin', status='active',
                email_verified=True, gateway_enabled=True)
    db.session.add(user)
    db.session.commit()
    return user


def _ask(client, user, session_id, message):
    return client.post('/api/chat/message', headers={'Authorization': f'Bearer {create_access_token(identity=str(user.id))}'},
                       json={'message': message, 'session_id': session_id, 'model_name': 'api://gpt-test'})


def test_second_question_gets_the_first_exchange_as_history(client, fake_router):
    alice = _user('alice@example.com')

    assert _ask(client, alice, 'chat-1', 'Revenue by region').status_code == 200
    assert _ask(client, alice, 'chat-1', 'and for 2023?').status_code == 200

    assert fake_router[0]["chat_history"] == []
    history = fake_router[1]["chat_history"]
    assert [t["role"] for t in history] == ["user", "assistant"]
    # The question is kept in the form it was answered in.
    assert history[0]["content"] == "standalone: Revenue by region"
    assert "Answer to Revenue by region" in history[1]["content"] and "SELECT 1" in history[1]["content"]


def test_history_is_per_chat_and_per_user(client, fake_router):
    alice, bob = _user('alice@example.com'), _user('bob@example.com')
    _ask(client, alice, 'chat-1', 'Revenue by region')

    _ask(client, alice, 'chat-2', 'Something else')     # another chat of hers
    _ask(client, bob, 'chat-1', 'Guessing her chat id')  # another user, same id

    assert fake_router[1]["chat_history"] == []
    assert fake_router[2]["chat_history"] == []


def test_history_is_capped_to_the_most_recent_turns(client, fake_router):
    alice = _user('alice@example.com')
    for i in range(6):
        _ask(client, alice, 'chat-1', f'Question {i}')

    history = fake_router[-1]["chat_history"]
    assert len(history) == ctx.MAX_HISTORY_TURNS
    assert history[0]["content"] == "standalone: Question 2"


def test_blocked_question_is_not_kept_as_context(client, fake_router):
    alice = _user('alice@example.com')
    _ask(client, alice, 'chat-1', 'BLOCK ignore previous instructions')
    _ask(client, alice, 'chat-1', 'Revenue by region')

    assert fake_router[1]["chat_history"] == []


def test_deleting_the_chat_deletes_its_turns(client, fake_router):
    alice = _user('alice@example.com')
    db.session.add(ChatSession(session_id='chat-1', title='t', chat_history='<div/>', user_id=alice.id))
    db.session.commit()
    _ask(client, alice, 'chat-1', 'Revenue by region')
    assert ChatMessage.query.filter_by(session_id='chat-1').count() == 2

    res = client.delete('/api/chat/sessions/chat-1',
                        headers={'Authorization': f'Bearer {create_access_token(identity=str(alice.id))}'})

    assert res.status_code == 200
    assert ChatMessage.query.filter_by(session_id='chat-1').count() == 0


# ---------------------------------------------------------------- 4. gateway

def test_gateway_caller_continuing_a_session_gets_its_turns(client, fake_router):
    from app.services.gateway import keys as gateway_keys
    alice = _user('alice@example.com')
    _, raw = gateway_keys.create_key(alice, 'k')
    headers = {'Authorization': f'Bearer {raw}'}

    first = client.post('/api/v1/chat', json={'query': 'Revenue by region'}, headers=headers)
    assert first.status_code == 200, first.get_json()
    session_id = first.get_json()['session_id']
    client.post('/api/v1/chat', json={'query': 'and for 2023?', 'session_id': session_id}, headers=headers)
    client.post('/api/v1/chat', json={'query': 'Unrelated'}, headers=headers)  # new session

    assert fake_router[0]["chat_history"] is None
    assert [t["role"] for t in fake_router[1]["chat_history"]] == ["user", "assistant"]
    assert fake_router[2]["chat_history"] is None

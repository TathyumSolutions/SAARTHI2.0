"""
Budgets (F06), source descriptions (F14), models (F37-F39), query logs and
AI call logs (F40, F41), the audit log (F42), query instructions (F45),
document-search settings (F46) and platform safety (F48), through the real
API. No AI is called: where a chat question is needed, the answer pipeline
is replaced by a recorder.
"""
import io
import logging
import os
import shutil
from datetime import datetime
from types import SimpleNamespace

import pytest
import yaml

from app import db, limiter
from app.models.audit_log import AuditLog
from app.models.llm_call_log import LLMCallLog
from app.models.model_config import ModelConfiguration
from app.models.query_log import QueryLog
from app.models.resource_mapping import ResourceMapping
from app.models.user_model_pipeline import UserModelPipeline
from app.services import automated_metamind, llm_call_logger
from tests.world import (app, auth, client, make_api, make_database, make_file,  # noqa: F401
                         make_model, people)


@pytest.fixture(autouse=True)
def no_router_refresh(monkeypatch):
    monkeypatch.setattr(automated_metamind, "generate_router_config", lambda user_id, **k: None)


@pytest.fixture
def fake_pipeline(monkeypatch):
    """The chat's answer pipeline, replaced by a recorder."""
    import app.routes.chat_routes as chat_routes
    calls = []

    def run_guarded(router, query, **kwargs):
        calls.append({"query": query, **kwargs})
        return {"answer": "42", "router_decision": "GENERAL"}
    monkeypatch.setattr(chat_routes, "run_guarded", run_guarded)
    monkeypatch.setattr(chat_routes, "attach_visual_bundle", lambda *a, **k: None)
    return calls


def _log_call(user, cost=0.02, model="gpt-4o-mini", **fields):
    row = LLMCallLog(call_code=f"C{LLMCallLog.query.count():06d}", user_id=user.id, company_code=user.company_code,
                     purpose=fields.pop("purpose", "router.decision"), provider="openai", model=model,
                     prompt_tokens=100, completion_tokens=50, total_tokens=150, cost=cost, **fields)
    db.session.add(row)
    db.session.commit()
    return row


# ---------------------------------------------------------------- F06
def test_daily_budget_stops_further_ai_calls(client, people, auth, fake_pipeline):
    """Was a bug (fixed 30 Dec 2026): the daily budget was saved but never checked."""
    admin, bob = people["admin"], people["bob"]
    model = make_model(admin)
    client.post("/api/resource-mapping", headers=auth(admin),
                json={"user_id": bob.id, "resource_type": "llm", "resource_id": model.id, "daily_budget": "0.01"})
    assert ResourceMapping.query.one().daily_budget is not None
    _log_call(bob, cost=0.05, model_configuration_id=model.id)     # already over budget today
    r = client.post("/api/chat/message", headers=auth(bob), json={"message": "Total loans?", "model_name": model.model})
    assert fake_pipeline == [], f"question still sent to the AI after the budget was spent (HTTP {r.status_code})"
    assert "budget" in str(r.json).lower()


def test_spend_is_recorded_per_model_configuration(app, people):
    """Was a bug (fixed 30 Dec 2026): no AI call passed its model configuration, so cost rows
    are never linked to one."""
    bob = people["bob"]
    config = make_model(bob, model="gpt-4o-mini")
    llm = SimpleNamespace(invoke=lambda messages: SimpleNamespace(
        content="ok", usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}))
    llm_call_logger.tracked_invoke(llm, [], purpose="router.decision", model_name="gpt-4o-mini",
                                   provider="openai", user_id=bob.id, company_code=bob.company_code)
    row = LLMCallLog.query.one()
    assert row.cost is not None and row.user_id == bob.id
    assert row.model_configuration_id == config.id, "cost row is not linked to the user's model configuration"


# ---------------------------------------------------------------- F14
def test_edit_a_source_description(client, people, auth):
    asha = people["asha"]
    conn = make_database(asha)
    r = client.put(f"/api/datasources/database/{conn.id}/description", headers=auth(asha),
                   json={"description": "Loan book for retail branches"})
    assert r.status_code == 200, r.json
    listed = client.get("/api/datasources/", headers=auth(asha)).json["datasources"]
    assert "Loan book for retail branches" in str(listed)
    # The router reads the new description when it describes this connection.
    conn.schema_metadata = {"loans": {"description": "loan rows", "columns": [], "row_count": 3}}
    db.session.commit()
    cached = automated_metamind._load_cached_visible_databases(asha.id) or {}
    assert "Loan book for retail branches" in str(cached)
    # Only the owner or a company admin may edit it.
    r = client.put(f"/api/datasources/database/{conn.id}/description", headers=auth(people["bob"]),
                   json={"description": "x"})
    assert r.status_code in (403, 404)


# ---------------------------------------------------------------- F37
def test_create_edit_and_delete_a_model(client, people, auth):
    h = auth(people["asha"])
    r = client.post("/api/model-config/configurations", headers=h,
                    json={"name": "My GPT", "model": "gpt-4o-mini", "provider": "openai",
                          "settings": {"temperature": 0.2, "custom_key": "sk-private"}})
    assert r.status_code == 201, r.json
    cid = r.json["configuration"]["id"]
    assert "sk-private" not in str(r.json)
    r = client.put(f"/api/model-config/configurations/{cid}", headers=h,
                   json={"name": "My GPT v2", "settings": {"temperature": 0.5}})
    assert r.status_code == 200, r.json
    got = client.get(f"/api/model-config/configurations/{cid}", headers=h).json
    assert "My GPT v2" in str(got)
    # Another user cannot read, change or delete it.
    other = auth(people["olga"])
    assert client.get(f"/api/model-config/configurations/{cid}", headers=other).status_code == 404
    assert client.delete(f"/api/model-config/configurations/{cid}", headers=other).status_code == 404
    assert client.delete(f"/api/model-config/configurations/{cid}", headers=h).status_code == 200
    assert db.session.get(ModelConfiguration, cid) is None


def test_global_default_selection_is_used_when_no_model_is_named(client, people, auth):
    from app.services.model_selection_service import get_user_main_model
    h = auth(people["asha"])
    r = client.post("/api/model-config/global-selection", headers=h, json={"main_model": "gpt-4o-mini"})
    assert r.status_code in (200, 201), r.json
    assert client.get("/api/model-config/global-selection", headers=h).json
    assert get_user_main_model(people["asha"].id).endswith("gpt-4o-mini")
    r = client.post("/api/model-config/global-selection", headers=h, json={})
    assert r.status_code == 400


# ---------------------------------------------------------------- F38
def test_auto_fill_and_recommendations_give_every_step_a_model(client, people, auth):
    from app.services.model_registry_service import PIPELINE_STEPS
    rec = client.get("/api/models/recommendations?type=api").json
    assert set(rec["recommendations"]) == set(PIPELINE_STEPS) and all(rec["recommendations"].values())
    h = auth(people["asha"])
    r = client.post("/api/user/model-pipeline/auto-fill", headers=h, json={"action": "use_preset", "preset_type": "oss"})
    assert r.status_code == 200, r.json
    steps = UserModelPipeline.query.filter_by(user_id=people["asha"].id).one().step_models
    assert set(steps) == set(PIPELINE_STEPS) and all(steps.values())
    assert client.post("/api/user/model-pipeline/auto-fill", headers=h,
                       json={"action": "use_preset", "preset_type": "nope"}).status_code == 400


def test_auto_fill_without_signing_in_is_refused(client, people):
    """Without a login token these routes act as user id 1 and overwrite
    that user's model choices."""
    r = client.post("/api/user/model-pipeline/auto-fill", json={"action": "use_preset", "preset_type": "oss"})
    assert r.status_code == 401, f"HTTP {r.status_code}; pipeline saved for user 1: " \
        f"{UserModelPipeline.query.filter_by(user_id=1).first() is not None}"


# ---------------------------------------------------------------- F39
def test_user_without_a_grant_cannot_use_the_company_model(app, people):
    """Expected: a company model is used only by people it is granted to.
    Before the 30 Dec 2026 fix the saved key was used for anyone in the same company."""
    from app.routes.chat_routes import resolve_model_credentials
    make_model(people["admin"], model="gpt-4o", settings={"custom_key": "sk-company-key"})
    key, _ = resolve_model_credentials("gpt-4o", "ACME", user_id=people["bob"].id)
    assert key != "sk-company-key", "Bob's question would run on the company key without a grant"
    # Another company never gets it.
    key, _ = resolve_model_credentials("gpt-4o", "OTHER", user_id=people["olga"].id)
    assert key != "sk-company-key"


# ---------------------------------------------------------------- F40
def test_query_logs_admin_sees_company_user_sees_own(client, people, auth):
    for i, who in enumerate(("asha", "bob", "olga")):
        u = people[who]
        db.session.add(QueryLog(query_code=f"Q{i:07d}", user_id=u.id, company_code=u.company_code,
                                question=f"question from {who}", answer="a", router_decision="DB"))
    db.session.commit()

    def asked_by(user):
        return sorted(q["question"] for q in client.get("/api/query-logs/", headers=auth(user)).json["queries"])
    assert asked_by(people["admin"]) == ["question from asha", "question from bob"]
    assert asked_by(people["bob"]) == ["question from bob"], "Bob can read his colleagues' questions and answers"


# ---------------------------------------------------------------- F41
def test_each_ai_call_is_logged_with_tokens_and_cost(app, people):
    asha = people["asha"]
    llm = SimpleNamespace(invoke=lambda messages: SimpleNamespace(
        content="DB", usage_metadata={"input_tokens": 1200, "output_tokens": 300, "total_tokens": 1500}))
    for purpose in ("router.decision", "sql.generate"):
        llm_call_logger.tracked_invoke(llm, [], purpose=purpose, model_name="gpt-4o-mini", provider="openai",
                                       user_id=asha.id, company_code=asha.company_code)
    rows = LLMCallLog.query.order_by(LLMCallLog.id).all()
    assert [r.purpose for r in rows] == ["router.decision", "sql.generate"]
    for r in rows:
        assert (r.prompt_tokens, r.completion_tokens, r.total_tokens) == (1200, 300, 1500)
        assert r.cost == pytest.approx(llm_call_logger.compute_cost("gpt-4o-mini", 1200, 300)) and r.cost > 0


def test_ai_call_summary_totals_equal_the_rows(client, people, auth):
    for cost in (0.01, 0.02, 0.03):
        _log_call(people["asha"], cost=cost)
    _log_call(people["bob"], cost=0.5, status="error", purpose="sql.generate")
    _log_call(people["olga"], cost=9.0)                      # another company
    s = client.get("/api/llm-calls/summary", headers=auth(people["admin"])).json
    assert s["totals"]["calls"] == 4
    assert s["totals"]["cost"] == pytest.approx(0.56)
    assert s["totals"]["total_tokens"] == 600 and s["totals"]["errors"] == 1
    assert sum(p["calls"] for p in s["by_purpose"]) == 4


# ---------------------------------------------------------------- F42
def test_important_actions_write_one_audit_row_each(client, people, auth):
    admin = people["admin"]
    client.post("/api/auth/login", json={"email": "admin@acme.test", "password": "Passw0rd!"})
    client.post(f"/api/auth/approve/{people['pending'].id}", headers=auth(admin))
    conn = make_database(admin)
    client.post("/api/resource-mapping", headers=auth(admin),
                json={"user_id": people["bob"].id, "resource_type": "database", "resource_id": conn.id})
    client.delete(f"/api/databases/{conn.id}", headers=auth(admin))
    client.post("/api/model-config/global-selection", headers=auth(admin), json={"main_model": "gpt-4o-mini"})
    actions = [a.action for a in AuditLog.query.order_by(AuditLog.id).all()]
    for expected in ("login_success", "employee_approved", "resource_mapping_grant", "database_connection_deleted"):
        assert actions.count(expected) == 1, (expected, actions)
    for row in AuditLog.query.all():
        assert row.user_id and row.created_at
    shown = client.get("/api/history/audit", headers=auth(admin)).json["logs"]
    assert len(shown) == len(actions)
    assert any("model" in a for a in actions), f"changing the model is not audited: {actions}"


# ---------------------------------------------------------------- F45
def test_save_and_read_query_instructions(client, people, auth):
    h = auth(people["asha"])
    text = "For top N questions, rank by total sales amount unless told otherwise."
    assert client.post("/api/settings/query-instructions", headers=h, json={"instructions": text}).status_code == 200
    assert client.get("/api/settings/query-instructions", headers=h).json["instructions"] == text
    assert client.get("/api/settings/query-instructions", headers=auth(people["bob"])).json["instructions"] == ""
    assert client.post("/api/settings/query-instructions", headers=h, json={"instructions": 5}).status_code == 400


# ---------------------------------------------------------------- F46
@pytest.fixture
def rag_yaml(tmp_path, monkeypatch):
    from app.routes import settings_routes
    copy = tmp_path / "rag_config.yaml"
    shutil.copy(settings_routes.RAG_CONFIG_PATH, copy)
    monkeypatch.setattr(settings_routes, "RAG_CONFIG_PATH", str(copy))
    return copy


def test_saving_writes_the_yaml_file(client, people, auth, rag_yaml):
    r = client.post("/api/settings/rag-config", headers=auth(people["admin"]), json={"chunking": {"chunk_size": 777}})
    assert r.status_code == 200
    saved = yaml.safe_load(rag_yaml.read_text())
    assert saved["chunking"]["chunk_size"] == 777
    assert saved["vector_store"]                     # the rest is kept
    assert client.get("/api/settings/rag-config", headers=auth(people["admin"])).json["chunking"]["chunk_size"] == 777


def test_invalid_document_search_values_are_rejected(client, people, auth, rag_yaml):
    r = client.post("/api/settings/rag-config", headers=auth(people["admin"]), json={"chunking": {"chunk_size": -1}})
    assert r.status_code == 400, f"chunk size -1 accepted (HTTP {r.status_code})"


def test_normal_user_cannot_change_the_shared_document_search_settings(client, people, auth, rag_yaml):
    """The settings file is shared by every company on the server."""
    before = rag_yaml.read_text()
    r = client.post("/api/settings/rag-config", headers=auth(people["olga"]), json={"chunking": {"chunk_size": 5}})
    assert r.status_code == 403, f"a normal user of another company changed the shared settings (HTTP {r.status_code})"
    assert rag_yaml.read_text() == before


# ---------------------------------------------------------------- F48
def test_chat_rate_limit_returns_429(client, people, auth, fake_pipeline, monkeypatch):
    # In-memory counts for this app, whatever an earlier test set the limiter to.
    monkeypatch.setitem(client.application.config, "RATELIMIT_ENABLED", True)
    monkeypatch.setitem(client.application.config, "RATELIMIT_STORAGE_URI", "memory://")
    limiter.init_app(client.application)
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    h = auth(people["asha"])
    codes = [client.post("/api/chat/message", headers=h, json={"message": "hi", "model_name": "gpt-4o-mini"}).status_code
             for _ in range(21)]
    assert codes[:20] == [200] * 20 and codes[20] == 429


def test_no_secrets_in_logs(client, people, auth, capsys, caplog, monkeypatch):
    """Sign in, and ask a question whose model has a saved key: neither the
    key nor the password is printed or logged on the way. Then scan every
    print/log call in app/ for a key, password, secret or token value."""
    import ast
    import pathlib
    import re
    import app.routes.chat_routes as chat_routes
    asha = people["asha"]
    make_model(asha, model="gpt-4o-mini", settings={"custom_key": "sk-SECRET-123456"})
    seen = {}
    monkeypatch.setattr(chat_routes, "run_guarded", lambda router, query, **kw: seen.update(kw) or {"answer": "ok"})
    monkeypatch.setattr(chat_routes, "attach_visual_bundle", lambda *a, **k: None)
    caplog.set_level(logging.DEBUG)
    client.post("/api/auth/login", json={"email": "asha@acme.test", "password": "Passw0rd!"})
    client.post("/api/chat/message", headers=auth(asha), json={"message": "Total loans?", "model_name": "gpt-4o-mini"})
    out = capsys.readouterr()
    printed = out.out + out.err + caplog.text
    assert seen.get("custom_key") == "sk-SECRET-123456"          # the key did reach the pipeline
    assert "sk-SECRET-123456" not in printed and "Passw0rd!" not in printed

    secret = re.compile(r"(api_?key|custom_key|password|passwd|secret|token)$", re.I)
    harmless = re.compile(r"(tokens|_tokens|token_type|token_count|_expires)$", re.I)
    found = []
    for path in pathlib.Path(os.path.dirname(chat_routes.__file__)).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name not in ("print", "debug", "info", "warning", "error", "exception", "critical"):
                continue
            for arg in list(node.args) + [k.value for k in node.keywords]:
                for sub in ast.walk(arg):
                    # "(set)" if key else "(not set)" and bool(key) only test the value.
                    if isinstance(sub, ast.IfExp):
                        for t in ast.walk(sub.test):
                            t._tested = True
                    if isinstance(sub, ast.Call) and getattr(sub.func, "id", "") in ("bool", "len"):
                        for t in ast.walk(sub):
                            t._tested = True
                    nm = sub.id if isinstance(sub, ast.Name) else getattr(sub, "attr", None) \
                        if isinstance(sub, ast.Attribute) else None
                    if nm and secret.search(nm) and not harmless.search(nm) and not getattr(sub, "_tested", False):
                        found.append(f"{path.name}:{node.lineno} prints {nm}")
    assert not found, "; ".join(found)


def test_company_data_isolation(client, people, auth, tmp_path, monkeypatch):
    """A user of company OTHER calls company ACME's resource ids on every
    read/change endpoint: each answers 403 or 404. (/schema, /tables and
    /columns are left out: they are unfinished stubs that return no data.)"""
    from app.routes import upload_routes
    monkeypatch.setattr(upload_routes, "UPLOAD_FOLDER", str(tmp_path))
    asha, olga = people["asha"], people["olga"]
    conn, api = make_database(asha), make_api(asha)
    doc_path = tmp_path / "policy.txt"
    doc_path.write_text("secret policy")
    doc = make_file(asha)
    doc.file_path = str(doc_path)
    model = make_model(asha)
    client.post("/api/chat/sessions", headers=auth(asha), json={"session_id": "acme-chat", "title": "t"})
    db.session.commit()
    h = auth(olga)
    calls = [
        ("get", f"/api/databases/{conn.id}"), ("put", f"/api/databases/{conn.id}"),
        ("delete", f"/api/databases/{conn.id}"), ("post", f"/api/databases/{conn.id}/process"),
        ("post", f"/api/databases/{conn.id}/test"),
        ("get", f"/api/datasources/database/{conn.id}/metadata"),
        ("put", f"/api/datasources/database/{conn.id}/description"),
        ("get", f"/api/files/view/{doc.document_code}"), ("get", f"/api/files/download/{doc.document_code}"),
        ("delete", f"/api/files/{doc.document_code}"),
        ("delete", f"/api/datasources/unstructured/{doc.document_code}"),
        ("post", f"/api/datasources/unstructured/{doc.document_code}/process"),
        ("delete", f"/api_connectors/delete_tool/{api.integration_name}"),
        ("get", f"/api/model-config/configurations/{model.id}"),
        ("delete", f"/api/model-config/configurations/{model.id}"),
        ("get", "/api/chat/sessions/acme-chat"), ("delete", "/api/chat/sessions/acme-chat"),
    ]
    leaks = []
    for method, path in calls:
        r = getattr(client, method)(path, headers=h, json={"description": "x", "name": "x"})
        if r.status_code not in (403, 404):
            leaks.append(f"{method.upper()} {path} -> {r.status_code}")
    assert not leaks, "Company OTHER reached company ACME's data: " + "; ".join(leaks)

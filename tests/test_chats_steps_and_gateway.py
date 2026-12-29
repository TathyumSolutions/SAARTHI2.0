"""
Live steps (F24), result downloads (F26), chat history (F27), suggestions
(F29) and Saarthi Gateway errors and limits (F33), through the real API.
"""
import json
import threading

import pytest

from app import db, limiter
from app.models.chat import ChatSession
from app.services import result_export_service
from app.services.stream_manager import StepStreamManager
from tests.world import app, auth, client, people  # noqa: F401


# ---------------------------------------------------------------- F24
def test_steps_arrive_in_pipeline_order_then_finish(client, people, auth, app):
    from app.services.stream_manager import stream_manager
    steps = ["Your Question", "Choosing Sources", "Writing SQL", "Running Query", "Writing Answer"]

    def pipeline():
        for s in steps:
            stream_manager.push_step("chat-42", s)
        stream_manager.push_step("chat-42", "DONE")

    token = auth(people["asha"])["Authorization"].split()[1]
    response = client.get(f"/api/chat/stream_steps?session_id=chat-42&token={token}", buffered=False)
    assert response.status_code == 200
    stream = response.response
    first = json.loads(next(stream).decode().removeprefix("data: "))
    assert first == {"connected": True}
    threading.Thread(target=pipeline).start()
    got = []
    for chunk in stream:
        payload = json.loads(chunk.decode().removeprefix("data: "))
        if "step" in payload:
            got.append(payload["step"])
        if payload.get("step") == "DONE":
            break
    response.close()
    assert got == steps + ["DONE"]


def test_parallel_tracks_finish_only_after_the_last_track():
    manager = StepStreamManager()
    manager.start_new_query("s")
    manager.begin_tracks("s", 2)
    q = manager.listen("s")
    manager.push_step("s", "DB track done")
    manager.push_step("s", "DONE")          # first track: swallowed
    manager.push_step("s", "FILES track done")
    manager.push_step("s", "DONE")          # last track: delivered
    got = [q.get_nowait()["step"] for _ in range(q.qsize())]
    assert got == ["DB track done", "FILES track done", "DONE"]


def test_steps_are_not_lost_with_several_workers():
    """Known bug: steps live in one process's memory. With several gunicorn
    workers, the browser's step stream and the question can land on
    different workers, and the steps never arrive. Two managers stand in
    for two workers here."""
    worker_a, worker_b = StepStreamManager(), StepStreamManager()
    browser = worker_a.listen("chat-7")      # the stream opened on worker A
    worker_b.start_new_query("chat-7")       # the question answered on worker B
    worker_b.push_step("chat-7", "Writing SQL")
    worker_b.push_step("chat-7", "DONE")
    assert browser.qsize() == 2, "steps pushed on another worker never reached the browser"


# ---------------------------------------------------------------- F26
def test_another_user_cannot_download_your_export(client, people, auth, app, monkeypatch, tmp_path):
    monkeypatch.setattr(result_export_service, "_export_dir", lambda: str(tmp_path))
    rows = [{"region": "North", "sales": 10}, {"region": "South", "sales": 20}]
    export = result_export_service.save_result_export(rows, people["asha"].id, "Sales by region")
    export_id = export["export_id"] if "export_id" in export else export["id"]
    assert client.get(f"/api/export/results/{export_id}", headers=auth(people["asha"])).status_code == 200
    for who in ("bob", "olga", "admin"):
        for path in (f"/api/export/results/{export_id}", f"/api/export/results/{export_id}/rows"):
            assert client.get(path, headers=auth(people[who])).status_code in (403, 404), (who, path)


# ---------------------------------------------------------------- F27
def _save_chat(client, headers, sid="chat-1", title="Sales questions"):
    return client.post("/api/chat/sessions", headers=headers,
                       json={"session_id": sid, "title": title, "chat_history": "<div>hi</div>"})


def test_rename_and_delete_a_chat(client, people, auth):
    h = auth(people["asha"])
    assert _save_chat(client, h).status_code == 200
    assert _save_chat(client, h, title="Renamed chat").status_code == 200
    sessions = client.get("/api/chat/sessions", headers=h).json["sessions"]
    assert [(s["session_id"], s["title"]) for s in sessions] == [("chat-1", "Renamed chat")]
    assert client.delete("/api/chat/sessions/chat-1", headers=h).status_code == 200
    assert client.get("/api/chat/sessions", headers=h).json["sessions"] == []
    assert ChatSession.query.count() == 0


def test_user_a_cannot_read_user_b_chats(client, people, auth):
    _save_chat(client, auth(people["asha"]))
    for who in ("bob", "olga", "admin"):
        h = auth(people[who])
        assert client.get("/api/chat/sessions/chat-1", headers=h).status_code == 404
        assert client.delete("/api/chat/sessions/chat-1", headers=h).status_code == 404
        # Saving over it with the same id is refused too.
        assert _save_chat(client, h, title="hijack").status_code == 404
        assert client.get("/api/chat/sessions", headers=h).json["sessions"] == []
    assert ChatSession.query.one().title == "Sales questions"


# ---------------------------------------------------------------- F29
def test_suggestions_endpoint_returns_questions(client, people, auth):
    """Known bug: the endpoint is a stub (returns nothing)."""
    r = client.post("/api/chat/suggestions", json={"partial_query": "Show me"}, headers=auth(people["asha"]))
    assert r.status_code == 200, f"HTTP {r.status_code}"
    assert isinstance(r.json.get("suggestions"), list) and r.json["suggestions"]


# ---------------------------------------------------------------- F33
@pytest.fixture
def gateway_user(people, auth, client):
    user = people["asha"]
    user.gateway_enabled = True
    db.session.commit()
    return user


def test_gateway_errors_and_missing_query(client, gateway_user, auth):
    h = auth(gateway_user)
    for body, message in [({}, "query is required"), ({"query": "   "}, "query is required"),
                          ({"query": "x" * 5000}, "characters or fewer"),
                          ({"query": "hi", "chat_history": "not a list"}, "must be a list")]:
        r = client.post("/api/v1/chat", json=body, headers=h)
        assert r.status_code == 400, (body, r.status_code)
        assert message in r.json["error"]
    assert client.post("/api/v1/chat", json={"query": "hi"}).status_code == 401
    bad = {"Authorization": "Bearer sg_not_a_real_key"}
    assert client.post("/api/v1/chat", json={"query": "hi"}, headers=bad).status_code == 401


def test_gateway_rate_limit_is_20_per_minute(client, gateway_user, auth, monkeypatch):
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    h = auth(gateway_user)
    codes = [client.post("/api/v1/chat", json={}, headers=h).status_code for _ in range(21)]
    assert codes[:20] == [400] * 20
    assert codes[20] == 429

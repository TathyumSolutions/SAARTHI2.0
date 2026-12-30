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
    """Was a bug (fixed 30 Dec 2026): steps lived in one process's memory. With several gunicorn
    workers, the browser's step stream and the question can land on
    different workers, and the steps never arrive. Two managers stand in
    for two workers here."""
    worker_a, worker_b = StepStreamManager(), StepStreamManager()
    browser = worker_a.listen("chat-7")      # the stream opened on worker A
    worker_b.start_new_query("chat-7")       # the question answered on worker B
    worker_b.push_step("chat-7", "Writing SQL")
    worker_b.push_step("chat-7", "DONE")
    assert browser.qsize() == 2, "steps pushed on another worker never reached the browser"


def _free_port():
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _redis_ok(url):
    try:
        import redis
        return bool(redis.Redis.from_url(url, socket_connect_timeout=1).ping())
    except Exception:
        return False


@pytest.fixture
def redis_url(tmp_path):
    """A Redis server for the test: REDIS_URL when it answers (the Docker
    test service has one), else a throw-away local redis-server."""
    import os
    import shutil
    import subprocess
    import time
    url = os.getenv("REDIS_URL") or ""
    if url and _redis_ok(url):
        yield url
        return
    if not shutil.which("redis-server"):
        pytest.skip("CANNOT TEST: no Redis server (set REDIS_URL or install redis-server)")
    port = _free_port()
    server = subprocess.Popen(["redis-server", "--port", str(port), "--save", "", "--appendonly", "no"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=tmp_path)
    url = f"redis://127.0.0.1:{port}/0"
    for _ in range(50):
        if _redis_ok(url):
            break
        time.sleep(0.1)
    yield url
    server.terminate()
    server.wait(timeout=10)


def test_steps_reach_a_browser_on_another_server_process(monkeypatch, redis_url):
    """Two real processes sharing a Redis server: the step stream is open in
    this one, the question is answered in a child process."""
    import os
    import subprocess
    import sys
    import time
    import uuid
    from app.services import stream_manager as sm
    session = f"chat-{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("STEPS_REDIS_URL", redis_url)
    monkeypatch.delenv("SAARTHI_STEPS_BUS", raising=False)
    monkeypatch.setitem(sm._bus, "pid", None)       # this process joins the bus
    try:
        browser_side = StepStreamManager()
        browser = browser_side.listen(session)
        time.sleep(0.3)                              # subscription is live
        other_worker = (
            "from app.services.stream_manager import stream_manager as m\n"
            f"m.start_new_query({session!r}); m.push_step({session!r}, 'Writing SQL'); m.push_step({session!r}, 'DONE')\n"
        )
        subprocess.run([sys.executable, "-c", other_worker], check=True, timeout=60,
                       env={**os.environ, "STEPS_REDIS_URL": redis_url})
        got = [browser.get(timeout=5)["step"], browser.get(timeout=5)["step"]]
        assert got == ["Writing SQL", "DONE"]
    finally:
        sm._bus.update(pid=None, client=None)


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
    """Was a bug (fixed 30 Dec 2026): the endpoint was a stub that returned nothing."""
    r = client.post("/api/chat/suggestions", json={"partial_query": "Show me"}, headers=auth(people["asha"]))
    assert r.status_code == 200, f"HTTP {r.status_code}"
    assert isinstance(r.json.get("suggestions"), list) and r.json["suggestions"]


def test_suggestions_use_your_questions_and_data_never_a_colleagues(client, people, auth):
    from app.models.query_log import QueryLog
    from tests.world import make_database
    asha, bob = people["asha"], people["bob"]
    db.session.add(QueryLog(query_code="Q0000001", user_id=asha.id, company_code=asha.company_code,
                            question="Show me loans by branch", answer="a", router_decision="DB"))
    db.session.add(QueryLog(query_code="Q0000002", user_id=bob.id, company_code=bob.company_code,
                            question="Show me salaries of the board", answer="a", router_decision="DB"))
    conn = make_database(asha)
    conn.schema_metadata = {"loan_accounts": {"columns": []}}
    db.session.commit()
    got = client.post("/api/chat/suggestions", json={"partial_query": "show me"}, headers=auth(asha)).json["suggestions"]
    assert got[0] == "Show me loans by branch"
    assert "Show me the top 10 loan accounts" in got
    assert not any("salaries" in g for g in got)
    assert all("show me" in g.lower() for g in got)
    assert client.post("/api/chat/suggestions", json={}).status_code == 401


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

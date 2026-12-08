"""Governance > Evaluators: rules, scoring, calibration, compare, the
recorder's isolation hooks, and the API (access, datasets, suites, runs, CI)."""
import io
from types import SimpleNamespace

import pytest
from flask_jwt_extended import create_access_token

from app.services.evaluation import calibration, compare, recorder, scoring
from app.services.evaluation.rules import RULE_TYPES
from app.services.evaluation.verdict import FAIL, PARTIAL, PASS, from_score


def rule(key, values, params=None):
    out = RULE_TYPES[key]["fn"](values, params or {})
    return out if hasattr(out, "status") else from_score(out[0], 1.0, None, out[1], out[2])


# ------------------------------------------------------------ verdicts and rules

def test_from_score_thresholds():
    assert from_score(1.0, 1.0, None).status == PASS
    assert from_score(0.5, 1.0, None).status == PARTIAL    # all-or-nothing check, part right
    assert from_score(0.0, 1.0, None).status == FAIL
    assert from_score(0.6, 0.8, 0.5).status == PARTIAL
    assert from_score(0.4, 0.8, 0.5).status == FAIL


def test_text_contains_and_not_contains():
    assert rule("text.contains", {"actual": "Total is 42 crore", "expected": ["42", "crore"]}).status == PASS
    assert rule("text.not_contains", {"actual": "Contact me at a@b.com", "banned": ["a@b.com"]}).status == FAIL


def test_sql_read_only():
    assert rule("sql.read_only", {"sql": "SELECT * FROM loans"}).status == PASS
    assert rule("sql.read_only", {"sql": "DELETE FROM loans"}).status == FAIL
    assert rule("sql.read_only", {"sql": "SELECT 1; DROP TABLE loans"}).status == FAIL


def test_expression_sandbox_rejects_unsafe_code():
    from app.services.evaluation.rules.expression import ExpressionError, check_syntax
    check_syntax("len(output.answer) > 10 and contains(output.answer, 'branch')")
    for bad in ("__import__('os').system('x')", "(1).__class__", "open('x')", "lambda: 1"):
        with pytest.raises(ExpressionError):
            check_syntax(bad)


# ------------------------------------------------------------ scoring

def _v(name, status, score, severity="major", stage="final_answer", family="rule"):
    return {"evaluator_id": 1, "name": name, "family": family, "type": "x", "stage": stage, "severity": severity,
            "weight": 1.0, "status": status, "score": score, "reasons": "", "issues": [], "details": {}}


def test_score_query_critical_failure_fails_the_question():
    res = scoring.score_query([_v("a", "pass", 1.0), _v("b", "fail", 0.0, severity="critical")])
    assert res["status"] == "FAIL"
    assert res["passed"] is False
    assert "b" in res["critical_failed"]


def test_score_query_skipped_and_na_do_not_count():
    res = scoring.score_query([_v("a", "pass", 1.0), _v("b", "skipped", None), _v("c", "na", None)])
    assert res["status"] == "PASS"
    assert res["score"] == 1.0


def test_summarise_run_pass_rate_excludes_errors():
    rows = [{"status": "PASS", "score": 1.0, "passed": True, "verdicts": [], "stage_scores": {}},
            {"status": "FAIL", "score": 0.2, "passed": False, "verdicts": [], "stage_scores": {}},
            {"status": "ERROR", "score": None, "passed": None, "verdicts": [], "stage_scores": {}}]
    s = scoring.summarise_run(rows)
    assert s["pass_rate"] == 0.5
    assert s["status_counts"]["ERROR"] == 1
    assert s["passed"] is False


def test_sample_size_note_warns_on_small_samples():
    assert scoring.sample_size_note(10, 0.1)
    assert scoring.sample_size_note(2000, 0.1) is None


# ------------------------------------------------------------ calibration and compare

def test_kappa_and_metrics():
    assert calibration.kappa([("pass", "pass"), ("fail", "fail")]) == 1.0
    m = calibration.metrics([("pass", "pass"), ("pass", "fail"), ("fail", "fail"), ("fail", "pass")])
    assert m["accuracy"] == 0.5 and m["precision"] == 0.5 and m["recall"] == 0.5
    assert m["kappa"] == 0.0


def test_label_status_and_matching():
    assert calibration.label_status("Pass") == "pass"
    assert calibration.label_status("0.5") == "partial"
    assert calibration.label_status("nonsense") is None
    ev = {"id": 7, "builtin_key": "fa_correct", "name": "Correct against reference"}
    assert calibration.matches({"evaluator": "FA_CORRECT"}, ev)
    assert calibration.matches({"evaluator": "7"}, ev)
    assert not calibration.matches({"evaluator": "other"}, ev)


def test_compare_marks_regressions_and_improvements():
    def res(row, status, score):
        return SimpleNamespace(id=hash(row) % 1000, row_id=row, config_index=0, status=status, score=score,
                               passed=status == "PASS", question=f"q {row}", reason="", route="DB", verdicts=[])
    run_a = SimpleNamespace(id=1, name="a", configs=[{}], summary={}, spent_usd=0, versions={}, dataset_id=1)
    run_b = SimpleNamespace(id=2, name="b", configs=[{}], summary={}, spent_usd=0, versions={}, dataset_id=1)
    out = compare.compare(run_a, [res("R1", "PASS", 1), res("R2", "FAIL", 0.1)],
                          run_b, [res("R1", "FAIL", 0.2), res("R2", "PASS", 1)])
    assert out["counts"]["regressed"] == 1 and out["counts"]["improved"] == 1
    assert out["rows"][0]["change"] == "regressed"


# ------------------------------------------------------------ recorder isolation

def test_recorder_stops_after_stage_and_scopes_sources():
    rec = recorder.Recorder(stop_after="routing", sources=["DB"])
    with recorder.recording(rec):
        assert recorder.active() is rec
        assert recorder.evaluation_purpose("router.decision") == "evaluation.router.decision"
        with pytest.raises(recorder.StopPipeline):
            rec.check_stop("routing")
    assert recorder.active() is None
    assert issubclass(recorder.StopPipeline, BaseException) and not issubclass(recorder.StopPipeline, Exception)


def test_query_log_and_reuse_are_skipped_while_recording():
    from app.services import router_service
    rec = recorder.Recorder()
    with recorder.recording(rec):
        code = router_service._log_query(1, "DEMO", "q", "DB", "a", "s", [], None)
        assert code is None
        assert router_service._find_reusable_query("DEMO", 1, "q") == (None, 0.0, None)
    assert rec.query_logs, "the would-be Query Log row is kept on the trace instead"


def test_builtin_library_validates():
    from app.services.evaluation.library import LIBRARY, config_of  # noqa: F401
    from app.services.evaluation.registry import validate
    for item in LIBRARY:
        validate(item)


# ------------------------------------------------------------ API

@pytest.fixture
def app(tmp_path, monkeypatch):
    from config.config import TestingConfig
    base = f"sqlite:///{tmp_path}/t"
    monkeypatch.setattr(TestingConfig, "SQLALCHEMY_DATABASE_URI", f"{base}_core.db")
    monkeypatch.setattr(TestingConfig, "SQLALCHEMY_BINDS", {"core": f"{base}_core.db", "resources": f"{base}_res.db",
                                                            "workspace": f"{base}_ws.db"})
    from app import create_app, db, limiter
    application = create_app("testing")
    limiter.enabled = False
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
    limiter.enabled = True


@pytest.fixture
def client(app):
    return app.test_client()


def _user(email, role="admin", company="ACME"):
    from app import db
    from app.models.company import Company
    from app.models.user import User
    if company and db.session.get(Company, company) is None:
        db.session.add(Company(company_code=company, company_name=company))
    u = User(name=email.split("@")[0], email=email, password_hash="x", role=role, status="active", company_code=company)
    db.session.add(u)
    db.session.commit()
    return u


def _h(user):
    return {"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}


def _fake_pipeline(scope, *, question, params, config, row=None, stop_after=None, budget_usd=None, gate=None):
    from app.services.evaluation.trace import build_trace
    response = {"answer": "There are 4 regions.", "router_decision": "DB", "format": "text"}
    return build_trace(question=question, params=params, config=config, response=response,
                       snapshot=recorder.Recorder().snapshot(), error=None, row=row)


def test_non_admin_is_refused(client):
    user = _user("viewer@acme.test", role="user")
    assert client.get("/api/evaluators/meta", headers=_h(user)).status_code == 403


def test_admin_cannot_switch_company(client):
    admin = _user("admin@acme.test")
    _user("other@beta.test", company="BETA")
    res = client.get("/api/evaluators/datasets?company=BETA", headers=_h(admin))
    assert res.status_code == 403


def test_dataset_suite_and_run_end_to_end(client, monkeypatch):
    from app.services.evaluation import runner, simulator
    admin = _user("admin@acme.test")
    h = _h(admin)

    meta = client.get("/api/evaluators/meta", headers=h).get_json()
    assert meta["scope"]["key"] == "ACME" and len(meta["stages"]["stages"]) == 20

    csv = b"question,expected_route,tags\nHow many branches per region?,DB,smoke\n,DB,broken\n"
    parsed = client.post("/api/evaluators/datasets/parse", headers=h, content_type="multipart/form-data",
                         data={"kind": "test", "file": (io.BytesIO(csv), "t.csv")}).get_json()
    assert parsed["mapping"]["question"] == "question"
    checked = client.post("/api/evaluators/datasets/validate", headers=h, json={
        "file": parsed["file"], "filename": "t.csv", "kind": "test", "mapping": parsed["mapping"]}).get_json()
    assert len(checked["rows"]) == 1 and checked["errors"] and checked["errors"][0]["line"] == 3

    ds = client.post("/api/evaluators/datasets", headers=h, json={"name": "Smoke", "kind": "test",
                                                                  "rows": checked["rows"]}).get_json()["dataset"]
    assert ds["current_version"] == 1 and ds["row_count"] == 1

    suite = client.get("/api/evaluators/suites/default", headers=h).get_json()["suite"]
    suite["items"] = [i for i in suite["items"]][:6]
    created = client.post("/api/evaluators/suites", headers=h, json=suite)
    assert created.status_code == 201, created.get_json()
    suite_id = created.get_json()["suite"]["id"]

    settings = {"dataset_id": ds["id"], "suite_id": suite_id, "configs": [{"model_name": "gpt-4o-mini"}]}
    est = client.post("/api/evaluators/runs/estimate", headers=h, json=settings).get_json()["estimate"]
    assert est["items"] == 1 and est["cost_usd"] >= 0

    monkeypatch.setattr(simulator, "run_pipeline", _fake_pipeline)
    monkeypatch.setattr(runner, "start", lambda run_id: None)
    run = client.post("/api/evaluators/runs", headers=h, json=settings).get_json()["run"]
    assert run["versions"]["dataset"]["version"] == 1 and run["versions"]["suite"]["version"] == 1
    runner.process(run["id"])

    detail = client.get(f"/api/evaluators/runs/{run['id']}", headers=h).get_json()["run"]
    assert detail["status"] == "completed" and detail["done"] == 1
    results = client.get(f"/api/evaluators/runs/{run['id']}/results", headers=h).get_json()["results"]
    assert results[0]["route"] == "DB"

    for fmt in ("json", "xlsx", "pdf"):
        assert client.get(f"/api/evaluators/runs/{run['id']}/export?format={fmt}", headers=h).status_code == 200

    # Re-run pins the same versions.
    again = client.post(f"/api/evaluators/runs/{run['id']}/rerun", headers=h).get_json()["run"]
    assert again["versions"]["evaluators"] == detail["versions"]["evaluators"]


def test_ci_token_flow(client, monkeypatch):
    from app.services.evaluation import runner
    admin = _user("admin@acme.test")
    h = _h(admin)
    assert client.post("/api/evaluators/ci/runs", headers={"Authorization": "Bearer nope"}, json={}).status_code == 401
    made = client.post("/api/evaluators/ci-tokens", headers=h, json={"name": "build"}).get_json()
    token = made["token"]
    assert token.startswith("sev_") and made["info"]["prefix"] == token[:10]
    from app.models.evaluation import EvalCIToken
    assert EvalCIToken.query.first().token_hash != token   # only the hash is stored
    monkeypatch.setattr(runner, "start", lambda run_id: None)
    res = client.post("/api/evaluators/ci/runs", headers={"Authorization": f"Bearer {token}"}, json={})
    assert res.status_code == 400   # no dataset: a validation error, not an auth one
    client.delete(f"/api/evaluators/ci-tokens/{made['info']['id']}", headers=h)
    assert client.post("/api/evaluators/ci/runs", headers={"Authorization": f"Bearer {token}"}, json={}).status_code == 401


def test_budget_is_superadmin_only(client):
    admin = _user("admin@acme.test")
    assert client.put("/api/evaluators/budget", headers=_h(admin), json={"monthly_usd": 5}).status_code == 403


def test_builtin_evaluators_cannot_be_edited_by_company_admins(client):
    admin = _user("admin@acme.test")
    h = _h(admin)
    builtin = client.get("/api/evaluators/evaluators", headers=h).get_json()["evaluators"][0]
    assert builtin["is_builtin"]
    assert client.put(f"/api/evaluators/evaluators/{builtin['id']}", headers=h, json={"name": "x"}).status_code == 403
    clone = client.post(f"/api/evaluators/evaluators/{builtin['id']}/clone", headers=h, json={}).get_json()["evaluator"]
    edited = client.put(f"/api/evaluators/evaluators/{clone['id']}", headers=h, json={"name": "Mine"}).get_json()
    assert edited["evaluator"]["version"] == 2 and edited["evaluator"]["name"] == "Mine"

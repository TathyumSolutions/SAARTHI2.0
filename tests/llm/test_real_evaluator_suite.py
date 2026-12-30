"""Governance > Evaluators with a real model: a dataset, a suite and a run,
processed the way the Run button does it, with nothing faked."""
import io

from flask_jwt_extended import create_access_token


def test_a_suite_runs_with_a_real_model(app, model_name):
    from app import db
    from app.models.company import Company
    from app.models.user import User
    from app.services.evaluation import runner

    db.session.add(Company(company_code="EVALCO", company_name="Eval Co"))
    admin = User(name="Eval admin", email="admin@evalco.test", password_hash="x", role="admin",
                 status="active", company_code="EVALCO", email_verified=True)
    db.session.add(admin)
    db.session.commit()
    client = app.test_client()
    h = {"Authorization": f"Bearer {create_access_token(identity=str(admin.id))}"}

    csv = b"question,expected_route,tags\nWhat is 15 multiplied by 4?,GENERAL,smoke\n"
    parsed = client.post("/api/evaluators/datasets/parse", headers=h, content_type="multipart/form-data",
                         data={"kind": "test", "file": (io.BytesIO(csv), "smoke.csv")}).get_json()
    checked = client.post("/api/evaluators/datasets/validate", headers=h, json={
        "file": parsed["file"], "filename": "smoke.csv", "kind": "test", "mapping": parsed["mapping"]}).get_json()
    ds = client.post("/api/evaluators/datasets", headers=h, json={"name": "Smoke", "kind": "test",
                                                                  "rows": checked["rows"]}).get_json()["dataset"]
    suite = client.get("/api/evaluators/suites/default", headers=h).get_json()["suite"]
    created = client.post("/api/evaluators/suites", headers=h, json=suite)
    assert created.status_code == 201, created.get_json()

    settings = {"dataset_id": ds["id"], "suite_id": created.get_json()["suite"]["id"],
                "configs": [{"model_name": model_name}],
                "judge_model": model_name}      # the LLM evaluators need a judge
    original_start = runner.start
    runner.start = lambda run_id: None          # process below, in this test, instead of a thread
    try:
        run = client.post("/api/evaluators/runs", headers=h, json=settings).get_json()["run"]
    finally:
        runner.start = original_start
    runner.process(run["id"])

    detail = client.get(f"/api/evaluators/runs/{run['id']}", headers=h).get_json()["run"]
    assert detail["status"] == "completed" and detail["done"] == 1, detail
    result = client.get(f"/api/evaluators/runs/{run['id']}/results", headers=h).get_json()["results"][0]
    assert result["route"] == "GENERAL", result
    assert result["status"] != "ERROR" and result["passed"] is True, result
    trace = client.get(f"/api/evaluators/runs/{run['id']}/results/{result['id']}", headers=h).get_json()
    assert "60" in str(trace), "the answer to 15 x 4 is not in the run's trace"

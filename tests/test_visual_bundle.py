"""
Tests for the visual bundle behind the interactive visual pane
(app/services/visual_bundle/): column roles, view choice and ranking,
plain-words tab names, coverage notes, PII safety, the response hook,
the visualizer agent integration and the filtered-export endpoints.
"""
import io
import json
import os
import random
import sys
from datetime import date, timedelta

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from openpyxl import load_workbook

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.services.visual_bundle import build_visual_bundle, attach_visual_bundle  # noqa: E402
from app.services.visual_bundle.column_profiler import profile_columns  # noqa: E402
from app.services.visual_bundle.question_intent import read_intent  # noqa: E402
from app.services.visual_bundle import time_utils  # noqa: E402

TODAY = date(2026, 12, 1)
REGIONS = ["South", "West", "North"]
CATEGORIES = ["Vehicle", "Housing", "Business", "Education", "Consumer", "Microfinance", "Secured", "Personal", "Gold"]
MONTHLY_Q = ("By branch region and product category, what were the monthly loan count and "
             "disbursed amount over the last 6 complete months?")


def _monthly_rows():
    """The shape from the reported question: month x region x category,
    two measures, only 3 of the 6 requested months present."""
    rng = random.Random(1)
    rows = []
    for month in ("2026-06-01 00:00:00+00:00", "2026-07-01 00:00:00+00:00", "2026-08-01 00:00:00+00:00"):
        for region in REGIONS:
            for cat in CATEGORIES:
                count = rng.randint(1, 12)
                rows.append({"month": month, "region": region, "category": cat,
                             "loan_count": count, "total_disbursed_amount": count * rng.randint(40000, 600000)})
    return rows


def _roles(bundle):
    return {c["name"]: c["role"] for c in bundle["columns"]}


# ---------------- the reported question ----------------

def test_monthly_region_category_question_gets_trend_breakdown_and_data_tabs():
    b = build_visual_bundle(_monthly_rows(), question=MONTHLY_Q, today=TODAY)
    assert _roles(b) == {"month": "time", "region": "dimension", "category": "dimension",
                         "loan_count": "measure", "total_disbursed_amount": "measure"}
    views = b["views"]
    # Time comes first for a "monthly" question, coloured by the first-named dimension.
    assert views[0]["kind"] == "trend" and views[0]["series"] == "region"
    assert views[0]["chart"] == "bar"                     # 3 periods -> grouped bars, not a line
    assert views[0]["tab"] == "Monthly trend · Region"
    kinds = [v["kind"] for v in views]
    assert "breakdown" in kinds and kinds[-1] == "data"
    heat = next(v for v in views if v["kind"] == "breakdown" and v["cols"] == "region")
    assert heat["chart"] == "heatmap" and heat["rows"] == "category"
    # Both measures, in the order the question names them - one shown at a time.
    assert b["measures"] == ["loan_count", "total_disbursed_amount"]
    assert {f["column"] for f in b["filters"]} == {"month", "region", "category"}


def test_coverage_note_when_fewer_periods_than_asked():
    b = build_visual_bundle(_monthly_rows(), question=MONTHLY_Q, today=TODAY)
    assert b["coverage"]["requested"] == 6 and b["coverage"]["covered"] == 3
    assert any("last 6 months" in n and "No rows for Mar 2026 – May 2026" in n for n in b["notes"])


def test_bundle_holds_no_cell_values():
    """Values may be PII-masked after the bundle is built - so the bundle
    must never carry any; the browser reads the (masked) table."""
    rows = [{"customer_name": f"Secret Person {i % 4}", "city": f"Town{i % 3}", "amount": 1000 + i} for i in range(30)]
    bundle = build_visual_bundle(rows, question="amount by customer")
    assert bundle and len(bundle["views"]) > 1
    text = json.dumps(bundle)
    assert "Secret Person" not in text and "Town" not in text and "1001" not in text


# ---------------- column profiling ----------------

def test_profiler_formats_and_aggregations():
    rows = [{"loan_id": f"L{i}", "branch_id": i, "interest_rate": 9.5 + i % 3, "npa_ratio": 0.02 * (i % 4),
             "number_of_loans": i % 5 + 1, "outstanding_balance": 1000.5 * i, "remarks": "x" * 80,
             "fiscal_year": 2020 + i % 4} for i in range(20)]
    p = {c.name: c for c in profile_columns(rows)}
    assert p["loan_id"].role == "identifier" and p["branch_id"].role == "identifier"
    assert (p["interest_rate"].format, p["interest_rate"].aggregation) == ("percent", "avg")
    assert (p["npa_ratio"].format, p["npa_ratio"].percent_scale) == ("percent", 1)
    assert (p["number_of_loans"].role, p["number_of_loans"].format) == ("measure", "count")
    assert (p["outstanding_balance"].format, p["outstanding_balance"].aggregation) == ("currency", "sum")
    assert p["remarks"].role == "text"
    assert (p["fiscal_year"].role, p["fiscal_year"].grain) == ("time", "year")


@pytest.mark.parametrize("values,name,grain", [
    (["2026-01-01", "2026-04-01", "2026-07-01"], "period_start", "quarter"),
    (["2026 Q1", "2026 Q2"], "quarter", "quarter"),
    (["Mon, 01 Jun 2026 00:00:00 GMT", "Wed, 01 Jul 2026 00:00:00 GMT"], "month", "month"),
    (["Jun 2026", "Jul 2026", "Aug 2026"], "month_name", "month"),
    (["2026-06-03", "2026-06-04", "2026-06-09"], "txn_date", "day"),
])
def test_time_grain_detection(values, name, grain):
    rows = [{name: v, "amount": 10 * i} for i, v in enumerate(values, start=1)]
    col = next(c for c in profile_columns(rows) if c.name == name)
    assert col.role == "time" and col.grain == grain


def test_long_daily_series_is_charted_by_month_with_partial_period_note():
    start = date(2025, 9, 1)
    rows = [{"disbursal_date": (start + timedelta(days=i)).isoformat(), "disbursed_amount": 1000 + i}
            for i in range(400)]  # ends 5 Oct 2026
    b = build_visual_bundle(rows, question="disbursal trend", today=TODAY)
    time_col = next(c for c in b["columns"] if c["role"] == "time")
    assert time_col["grain"] == "day" and time_col["bucket"] == "month"
    assert b["coverage"]["partial_last"] == "2026-10"
    assert any("Oct 2026 only has data up to 5 Oct 2026" in n for n in b["notes"])


def test_gap_in_series_is_called_out():
    rows = [{"month": m, "amount": 10} for m in ("2026-01-01", "2026-02-01", "2026-05-01")]
    b = build_visual_bundle(rows, question="amount by month", today=TODAY)
    assert b["coverage"]["gaps"] == ["2026-03", "2026-04"]
    assert any("Mar 2026 – Apr 2026" in n for n in b["notes"])


def test_period_helpers_round_trip():
    assert time_utils.periods_between("2025-11", "2026-02", "month") == ["2025-11", "2025-12", "2026-01", "2026-02"]
    assert time_utils.step_period("2026-Q4", "quarter") == "2027-Q1"
    assert time_utils.period_bounds("2026-02", "month") == (date(2026, 2, 1), date(2026, 2, 28))
    assert time_utils.period_label("2026-W07", "week") == "Week 7, 2026"


# ---------------- view choice & ranking ----------------

def _status_rows(n=60):
    rng = random.Random(3)
    return [{"branch_name": f"Branch {i % 12}", "loan_status": rng.choice(["Active", "Closed", "NPA"]),
             "disbursed_amount": rng.randint(1000, 9000)} for i in range(n)]


def test_share_question_puts_donut_first():
    b = build_visual_bundle(_status_rows(), question="What share of disbursed amount does each loan status contribute?")
    assert b["views"][0]["chart"] == "donut" and b["views"][0]["tab"] == "Share · Loan Status"


def test_rank_question_puts_ranking_first():
    b = build_visual_bundle(_status_rows(), question="Top branches by disbursed amount")
    assert b["views"][0]["kind"] == "ranking" and b["views"][0]["x"] == "branch_name"


def test_relationship_question_gets_scatter_with_fixed_measures():
    rows = [{"branch_name": f"B{i}", "total_disbursed_amount": 1000 * i + 7, "avg_interest_rate": 8 + i % 5} for i in range(10)]
    b = build_visual_bundle(rows, question="Is interest rate related to disbursed amount?")
    first = b["views"][0]
    assert first["chart"] == "scatter" and first["measure_mode"] == "fixed"
    assert (first["x_measure"], first["y_measure"], first["label"]) == ("total_disbursed_amount", "avg_interest_rate", "branch_name")


def test_many_valued_dimension_never_coloured_beyond_palette():
    rows = [{"month": f"2026-{m:02d}-01", "branch_name": f"Branch {b}", "amount": m * b}
            for m in range(1, 7) for b in range(1, 16)]
    b = build_visual_bundle(rows, question="monthly amount by branch")
    trend = next(v for v in b["views"] if v["kind"] == "trend")
    assert trend["chart"] == "line"
    # 15 branches can't each get a colour: the pane folds past 8 into "Others"
    # and also offers a branch x month heatmap.
    assert b["max_series"] == 8
    assert any(v["id"] == "time-heatmap-branch_name" for v in b["views"])


def test_two_measures_never_share_a_view():
    b = build_visual_bundle(_monthly_rows(), question=MONTHLY_Q, today=TODAY)
    for v in b["views"]:
        assert "y2" not in v and v["measure_mode"] in ("selectable", "fixed")


def test_list_without_measure_counts_records_by_repeated_labels_only():
    rows = [{"loan_id": f"L{i:03d}", "customer_name": f"Cust {i}", "loan_status": ["Active", "Closed", "NPA"][i % 3]}
            for i in range(30)]
    b = build_visual_bundle(rows, question="List loans with status")
    assert b["measures"] == ["__records__"]
    assert b["dimensions"] == ["loan_status"]           # not the unique customer names
    assert {v["chart"] for v in b["views"]} == {"hbar", "donut", "table"}


def test_lookup_mapping_and_single_row_get_no_bundle():
    lookup = [{"sales_document": 100 + i, "customer_name": f"Cust {i}"} for i in range(30)]
    assert build_visual_bundle(lookup, question="which customer is on which document") is None
    assert build_visual_bundle([{"total": 5}], question="total") is None


def test_few_rows_open_on_the_data_tab():
    rows = [{"region": r, "amount": i * 10} for i, r in enumerate(REGIONS, start=1)]
    assert build_visual_bundle(rows, question="amount by region")["default_view"] == "data"


def test_top_n_is_carried_from_caller():
    assert build_visual_bundle(_status_rows(), question="x", top_n=10)["top_n"] == 10


def test_intent_reads_requested_periods():
    i = read_intent("loans over the last six complete months")
    assert (i.trend, i.requested_periods, i.requested_grain) == (True, 6, "month")


# ---------------- response hook ----------------

def test_attach_builds_bundle_for_any_track_and_keeps_legacy_chart():
    response = {"table": _monthly_rows(), "chart": {"bar": {"type": "bar"}, "recommended": "bar"}}
    attach_visual_bundle(response, MONTHLY_Q)
    assert response["chart"]["bar"] == {"type": "bar"}
    assert response["chart"]["bundle"]["views"][0]["kind"] == "trend"


def test_attach_keeps_a_matching_pipeline_bundle():
    rows = _monthly_rows()
    existing = build_visual_bundle(rows, question=MONTHLY_Q, preferred_measure="total_disbursed_amount")
    response = {"table": rows, "chart": {"bundle": existing}}
    attach_visual_bundle(response, MONTHLY_Q)
    assert response["chart"]["bundle"] is existing


def test_attach_rebuilds_after_guardrails_cleared_chart():
    rows = _monthly_rows()
    response = {"table": rows, "chart": {}}       # guardrails drop a chart built from unmasked rows
    attach_visual_bundle(response, MONTHLY_Q)
    assert response["chart"]["bundle"]["row_count"] == len(rows)


def test_attach_drops_bundle_when_table_no_longer_matches():
    rows = _monthly_rows()
    stale = build_visual_bundle(rows, question=MONTHLY_Q)
    response = {"table": rows[:1], "chart": {"bundle": stale}}
    attach_visual_bundle(response, MONTHLY_Q)
    assert "bundle" not in response["chart"]
    assert attach_visual_bundle("plain text", "q") == "plain text"


def test_attach_reads_top_n_from_instructions():
    response = {"table": _status_rows(), "chart": {}}
    attach_visual_bundle(response, "x", system_instructions="Show top 10 in charts.")
    assert response["chart"]["bundle"]["top_n"] == 10


def test_visualizer_agent_adds_bundle_and_names_tabs_in_steps():
    from app.services.databridge_services.agents.data_visualizer_agent import DataVisualizerAgent
    rows = _monthly_rows()
    state = DataVisualizerAgent().execute({"data": rows, "columns": list(rows[0].keys()), "user_query": MONTHLY_Q})
    assert state["chart_configs"]["bundle"]["views"][0]["tab"] == "Monthly trend · Region"
    assert "Monthly trend · Region" in state["steps"][-1]
    # The single-chart configs are still there for older consumers.
    assert state["chart_configs"]["recommended"] in ("line", "bar")


# ---------------- export endpoints ----------------

USER_ID = 9


@pytest.fixture
def client(tmp_path):
    from app.routes import export_routes
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config.update(TESTING=True, JWT_SECRET_KEY="test-secret-key-that-is-long-enough-for-hs256")
    JWTManager(app)
    app.register_blueprint(export_routes.bp)
    with app.app_context():
        c = app.test_client()
        c.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {create_access_token(identity=str(USER_ID))}"
        yield c


def _save(rows, user_id=USER_ID):
    from app.services.result_export_service import save_result_export
    return save_result_export(rows, user_id, MONTHLY_Q)["id"]


def test_rows_endpoint_returns_saved_rows(client):
    rows = _monthly_rows()
    res = client.get(f"/api/export/results/{_save(rows)}/rows")
    assert res.status_code == 200
    body = res.get_json()
    assert body["row_count"] == len(rows) and body["rows"][0]["region"] == rows[0]["region"]


def test_rows_endpoint_is_private(client):
    export_id = _save(_monthly_rows(), user_id=USER_ID + 1)
    assert client.get(f"/api/export/results/{export_id}/rows").status_code == 404


def test_filtered_export_contains_only_selected_rows_and_filters(client):
    rows = _monthly_rows()
    export_id = _save(rows)
    res = client.post(f"/api/export/results/{export_id}/filtered",
                      json={"row_indices": [5, 1, 1, 999, -2], "filter_summary": "=Region: West"})
    assert res.status_code == 200
    assert "filtered" in res.headers["Content-Disposition"]
    wb = load_workbook(io.BytesIO(res.data))
    data = list(wb["Results"].values)
    assert len(data) == 3                                   # header + rows 1 and 5, in order
    assert data[1][1] == rows[1]["region"] and data[2][1] == rows[5]["region"]
    about = {r[0]: r[1] for r in wb["About"].values}
    assert about["Rows"] == 2 and about["Filters"] == "=Region: West"   # stored as text, not a formula


def test_filtered_export_rejects_bad_indices(client):
    export_id = _save(_monthly_rows())
    assert client.post(f"/api/export/results/{export_id}/filtered", json={"row_indices": "1,2"}).status_code == 400
    assert client.post(f"/api/export/results/{export_id}/filtered", json={"row_indices": [True]}).status_code == 400


# ---------------- numeric period parts & date anchoring ----------------

def test_numeric_year_and_month_become_one_time_axis_not_a_measure():
    """EXTRACT(YEAR ...), EXTRACT(MONTH ...) next to a rate: month must never
    be summed as a measure, and 2025-12 must sort before 2026-01."""
    rows = [{"region": r, "year": y, "month": m, "rejection_rate": 0.05 + 0.01 * i}
            for i, (y, m) in enumerate([(2025, 11), (2025, 12), (2026, 1), (2026, 2), (2026, 3)])
            for r in REGIONS]
    b = build_visual_bundle(rows, question="monthly rejection rate by region")
    roles = _roles(b)
    assert roles["month"] == "time_part" and roles["year"] == "time_part"
    assert b["measures"] == ["rejection_rate"]
    period = next(c for c in b["columns"] if c["name"] == b["time"])
    assert period["virtual"] and period["grain"] == "month" and period["parts"] == {"month": "month", "year": "year"}
    trend = b["views"][0]
    assert trend["kind"] == "trend" and trend["x"] == b["time"] and trend["tab"] == "Monthly trend · Region"
    rate = next(c for c in b["columns"] if c["name"] == "rejection_rate")
    assert rate["aggregation"] == "avg" and rate["format"] == "percent"


def test_month_number_without_year_and_yyyymm():
    from app.services.visual_bundle.period_parts import composite_key
    alone = [{"month": m, "amount": m * 10} for m in range(1, 7)]
    b = build_visual_bundle(alone, question="amount by month")
    period = next(c for c in b["columns"] if c["name"] == b["time"])
    assert period["grain"] == "month_of_year" and b["coverage"] == {}
    ym = [{"yyyymm": 202600 + m, "amount": m} for m in range(1, 5)]
    b2 = build_visual_bundle(ym, question="amount by month")
    assert next(c for c in b2["columns"] if c["name"] == b2["time"])["parts"] == {"yyyymm": "yyyymm"}
    assert composite_key({"yyyymm": 202604}, {"yyyymm": "yyyymm"}) == "2026-04"
    assert composite_key({"year": 2026, "quarter": 2}, {"year": "year", "quarter": "quarter"}) == "2026-Q2"


def test_attach_keeps_pipeline_bundle_with_virtual_period_column():
    rows = [{"year": 2026, "month": m, "amount": m} for m in range(1, 6)]
    existing = build_visual_bundle(rows, question="amount by month")
    response = {"table": rows, "chart": {"bundle": existing}}
    attach_visual_bundle(response, "amount by month")
    assert response["chart"]["bundle"] is existing


def test_coverage_counts_back_from_newest_data_by_default():
    """Relative periods anchor to the data's newest date (the SQL step's
    rule), so data ending in Aug is not reported as missing Sep-Nov."""
    rows = [{"month": f"2026-{m:02d}-01", "amount": 1} for m in (6, 7, 8)]
    b = build_visual_bundle(rows, question="amount over the last 6 complete months", today=TODAY)
    assert b["coverage"]["anchor"] == "data"
    note = next(n for n in b["notes"] if "last 6 months" in n)
    assert "counting back from the newest data (Aug 2026)" in note and "No rows for Mar 2026 – May 2026" in note


def test_coverage_counts_back_from_today_when_instructed(monkeypatch):
    from app.services.visual_bundle import coverage

    class FixedDate(date):
        @classmethod
        def today(cls):
            return TODAY

    monkeypatch.setattr(coverage, "date", FixedDate)
    rows = [{"month": f"2026-{m:02d}-01", "amount": 1} for m in (6, 7, 8)]
    response = {"table": rows, "chart": {}}
    attach_visual_bundle(response, "amount over the last 6 complete months",
                         system_instructions="Use today's date as the current date for relative periods.")
    cov = response["chart"]["bundle"]["coverage"]
    assert cov["anchor"] == "today"
    assert any("Sep 2026 – Nov 2026" in n for n in response["chart"]["bundle"]["notes"])

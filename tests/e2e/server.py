"""
A real Saarthi server for browser tests, with nothing outside this process.

- Databases: SQLite files in a temp folder (no PostgreSQL).
- Rate limits: off (the tests sign in more often than the login limit allows).
- AI: RouterService.get_smart_response is replaced by `fake_smart_response`,
  which answers a few known questions with fixed data and writes a Query Log
  row the way the real router does. Nothing calls OpenAI, Ollama or Qdrant.
- Uploads, spreadsheets and Excel exports go to the temp folder.
- Verification emails are kept in `OUTBOX` instead of being sent.

Seeded data (see `seed`):
  ACME company, admin  alice@acme.test / Passw0rd!
                user   bob@acme.test   / Passw0rd!
  solo admins          carol@, dave@, erin@solo.test / Passw0rd!  (no company)
  a "Test Model" configuration per user; everyone but Dave has it saved as
  their chat-bar model.

Run it by hand to click around:  python -m tests.e2e.server  (prints the URL)
"""
from __future__ import annotations

import datetime as _dt
import os
import sys
import tempfile
import threading

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

PASSWORD = "Passw0rd!"
ALICE = "alice@acme.test"
BOB = "bob@acme.test"
CAROL = "carol@solo.test"
DAVE = "dave@solo.test"  # has not chosen a model yet
ERIN = "erin@solo.test"  # page checks only: never has any data
COMPANY = "ACME"
TEST_MODEL = "gpt-4o-mini"

# Verification emails "sent" by the server: (to_email, name, link).
OUTBOX: list = []

SALES_ROWS = [
    {"region": "North", "sales_amount": 520000},
    {"region": "South", "sales_amount": 410000},
    {"region": "East", "sales_amount": 380000},
    {"region": "West", "sales_amount": 300000},
    {"region": "Central", "sales_amount": 260000},
    {"region": "North-East", "sales_amount": 120000},
    {"region": "Islands", "sales_amount": 40000},
]
SALES_QUESTION = "What are total sales by region?"
COUNT_QUESTION = "How many active loans are there?"
SALES_ANSWER = "North has the highest sales at 520,000, followed by South at 410,000."
COUNT_ANSWER = "There are 1,284 active loans."
TREND_QUESTION = "Show the monthly sales trend for 2024"
TREND_ANSWER = "Sales rose through 2024, peaking in December."
TREND_ROWS = [{"month": f"2024-{m:02d}-01", "sales_amount": 100000 + m * 8000} for m in range(1, 13)]
SHARE_QUESTION = "What share of sales does each product have?"
SHARE_ANSWER = "Product A has the largest share of sales."
SHARE_ROWS = [{"product": p, "sales_amount": v} for p, v in
              [("A", 450000), ("B", 300000), ("C", 150000), ("D", 100000)]]


def _stub_offline_modules():
    """llm_service builds a HuggingFace embeddings client at import time;
    stub it like tests/conftest.py does so no model is downloaded."""
    import importlib.util
    from unittest.mock import MagicMock
    if "langchain_huggingface" in sys.modules:
        return
    if importlib.util.find_spec("langchain_huggingface") is None:
        fake = MagicMock()
        fake.HuggingFaceEmbeddings = MagicMock(return_value=MagicMock())
        sys.modules.setdefault("langchain_huggingface", fake)


def _sales_chart():
    top = SALES_ROWS[:5]
    return {
        "recommended": "bar",
        "truncated": True,
        "total_categories": len(SALES_ROWS),
        "bar": {
            "type": "bar",
            "height": 280,
            "data": {
                "labels": [r["region"] for r in top],
                "datasets": [{"label": "Sales amount", "data": [r["sales_amount"] for r in top],
                              "backgroundColor": "#7c3aed"}],
            },
            "options": {"responsive": True, "maintainAspectRatio": False,
                        "animation": False,
                        "plugins": {"title": {"display": True, "text": "Top 5 regions by sales"}}},
        },
    }


def fake_smart_response(self, query, *args, **kwargs):
    """Stand-in for RouterService.get_smart_response: fixed answers for the
    questions the tests ask, and a Query Log row like the real router writes."""
    import json
    from app import db
    from app.models.query_log import QueryLog
    from app.utils.query_codes import generate_query_code

    q = (query or "").strip().lower()
    if "sales by region" in q:
        response = {
            "answer": SALES_ANSWER,
            "table": [dict(r) for r in SALES_ROWS],
            "chart": _sales_chart(),
            "sql": None,
            "router_decision": "SPREADSHEET",
            "insights": ["North and South together make up over half of all sales."],
        }
        main_query = json.dumps({"table": "sales", "group_by": ["region"],
                                 "aggregations": [{"column": "sales_amount", "func": "sum"}]})
    elif "monthly sales trend" in q or "share of sales" in q:
        trend = "trend" in q
        response = {"answer": TREND_ANSWER if trend else SHARE_ANSWER,
                    "table": [dict(r) for r in (TREND_ROWS if trend else SHARE_ROWS)],
                    "sql": None, "router_decision": "SPREADSHEET"}
        main_query = None
    elif "active loans" in q:
        response = {
            "answer": COUNT_ANSWER,
            "table": [{"metric": "active_loans", "value": 1284}],
            "format": "kpi",
            "sql": "SELECT COUNT(*) AS active_loans FROM loans WHERE status = 'ACTIVE'",
            "router_decision": "DB",
        }
        main_query = response["sql"]
    else:
        response = {"answer": "Hello! Ask me about your company data.", "table": [],
                    "sql": None, "router_decision": "GENERAL"}
        main_query = None

    user_id = kwargs.get("user_id")
    if user_id:
        log = QueryLog(
            query_code=generate_query_code(), user_id=user_id,
            company_code=kwargs.get("company_code"), question=query,
            answer=response["answer"], router_decision=response["router_decision"],
            main_query=main_query, run_type=kwargs.get("run_type") or "Q",
        )
        db.session.add(log)
        db.session.commit()
        response["query_code"] = log.query_code
    return response


class Patches:
    """Attribute changes that are undone when the server stops, so the unit
    tests that run in the same pytest session see the real code again."""

    def __init__(self):
        self._undo = []

    _MISSING = object()

    def set(self, obj, name, value):
        self._undo.append((obj, name, obj.__dict__.get(name, self._MISSING)
                           if isinstance(obj, type) else getattr(obj, name, self._MISSING)))
        setattr(obj, name, value)

    def undo(self):
        while self._undo:
            obj, name, value = self._undo.pop()
            if value is self._MISSING:
                delattr(obj, name)
            else:
                setattr(obj, name, value)


def build_app(workdir: str, patches: Patches):
    """create_app('testing') pointed at `workdir`, with the AI faked."""
    _stub_offline_modules()

    import importlib
    importlib.import_module("config.config")
    # config/__init__.py re-exports a dict named `config`, which shadows the
    # module as an attribute, so take the module itself from sys.modules.
    cfg = sys.modules["config.config"].TestingConfig
    sqlite = lambda name: "sqlite:///" + os.path.join(workdir, f"{name}.db")  # noqa: E731
    patches.set(cfg, "SQLALCHEMY_DATABASE_URI", sqlite("core"))
    patches.set(cfg, "SQLALCHEMY_BINDS", {"core": sqlite("core"), "resources": sqlite("resources"),
                                          "workspace": sqlite("workspace")})
    patches.set(cfg, "RATELIMIT_STORAGE_URI", "memory://")
    patches.set(cfg, "DEBUG", False)

    from app import create_app, limiter
    from app.routes import auth_routes, upload_routes
    from app.services import router_service, spreadsheet_service
    patches.set(router_service.RouterService, "get_smart_response", fake_smart_response)
    patches.set(auth_routes, "send_verification_email",
                lambda email, name, link: OUTBOX.append((email, name, link)))
    patches.set(spreadsheet_service, "SPREADSHEET_FOLDER", os.path.join(workdir, "spreadsheets"))
    patches.set(spreadsheet_service, "MANIFEST_FILE", os.path.join(workdir, "spreadsheets", "manifest.json"))
    patches.set(upload_routes, "UPLOAD_FOLDER", os.path.join(workdir, "uploads"))
    # The tests sign in far more than 10 times a minute (the login limit).
    patches.set(limiter, "enabled", False)

    app = create_app("testing")
    app.instance_path = os.path.join(workdir, "instance")
    os.makedirs(app.instance_path, exist_ok=True)
    return app


def seed(app):
    from app import db
    from app.models.company import Company
    from app.models.model_config import ModelConfiguration
    from app.models.user import User
    from app.models.user_model_pipeline import UserModelPipeline

    with app.app_context():
        db.session.add(Company(company_code=COMPANY, company_name="Acme Lending",
                               initial_admin_email=ALICE))
        db.session.flush()
        for name, email, company, role in (
            ("Alice Admin", ALICE, COMPANY, "admin"),
            ("Bob User", BOB, COMPANY, "user"),
            ("Carol Solo", CAROL, None, "admin"),
            ("Dave New", DAVE, None, "admin"),
            ("Erin Empty", ERIN, None, "admin"),
        ):
            u = User(name=name, email=email, company_code=company, role=role,
                     status="active", email_verified=True)
            u.set_password(PASSWORD)
            db.session.add(u)
        db.session.flush()
        # Model configurations belong to one user, so each user gets their
        # own "Test Model". Everyone but Dave has already picked it.
        for user in User.query.all():
            db.session.add(ModelConfiguration(name="Test Model", model=TEST_MODEL,
                                              provider="openai", user_id=user.id, settings={}))
            if user.email != DAVE:
                db.session.add(UserModelPipeline(user_id=user.id, main_model=TEST_MODEL))
        db.session.commit()


class LiveServer:
    """The app served by werkzeug on a free port, in a background thread."""

    def __init__(self):
        from werkzeug.serving import make_server
        self.workdir = tempfile.mkdtemp(prefix="saarthi-e2e-")
        self.patches = Patches()
        self.app = build_app(self.workdir, self.patches)
        seed(self.app)
        self._server = make_server("127.0.0.1", 0, self.app, threaded=True)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
        self.patches.undo()


if __name__ == "__main__":
    server = LiveServer().start()
    print(f"Saarthi test server on {server.url}  (data in {server.workdir})")
    print(f"Log in as {ALICE} / {PASSWORD}. Ctrl+C to stop.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        server.stop()

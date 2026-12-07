"""Asks questions through the whole chat router, the way the web app does.

pipeline_runner.py only drives the DB track (DataBridge). The mixed
questions (T*, A*, F*) also need the policy documents, the Excel cards and
the external APIs, and the router has to pick and combine those sources.
This harness builds that setup for one domain:

  1. a throwaway SQLite app database and one active, verified user;
  2. the demo PostgreSQL database registered as a connection and processed;
  3. every demo_<domain>/output/excel/*.xlsx uploaded and processed;
  4. every demo_<domain>/output/guidelines/*.docx uploaded and embedded
     (Qdrant must be reachable at QDRANT_URL / http://qdrant:6333);

then sends each question to RouterService.get_smart_response, the call
behind POST /api/chat/message. Uploads go through the real HTTP routes
with the Flask test client, so processing runs exactly as in the app.
"""
import os
import tempfile
import time
import traceback
import uuid
from pathlib import Path

from regression.pipeline_runner import PipelineOutcome, _rows_from_records, _stub_unavailable_embeddings
from regression.settings import DbTarget

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DIRS = {"lending": REPO_ROOT / "demo_lending", "manufacturing": REPO_ROOT / "demo_manufacturing"}

# The API connectors the question banks name (docx "Final APIs" sections).
# A Saarthi connector is one fixed GET URL with no parameters, so each
# entry is the exact request its question needs.
API_TOOLS = {
    "manufacturing": [
        {"integrationName": "Frankfurter USD to INR", "baseUrl": "https://api.frankfurter.dev",
         "endpoint": "/v2/rate/usd/inr",
         "apiDescription": "Live exchange rate from US dollars (USD) to Indian rupees (INR), from Frankfurter."},
        {"integrationName": "OSRM Pune to Mumbai route", "baseUrl": "https://router.project-osrm.org",
         "endpoint": "/route/v1/driving/73.8567,18.5204;72.8777,19.0760?overview=false",
         "apiDescription": "OSRM driving route between Pune (73.8567, 18.5204) and Mumbai (72.8777, 19.0760): "
                           "distance in metres and duration in seconds."},
    ],
    "lending": [
        {"integrationName": "World Bank India lending rate", "baseUrl": "https://api.worldbank.org",
         "endpoint": "/v2/country/IN/indicator/FR.INR.LEND?format=json&per_page=10",
         "apiDescription": "World Bank indicator FR.INR.LEND: India's lending interest rate (%) by year; "
                           "recent years may have null values."},
        {"integrationName": "India PIN code 411001 lookup", "baseUrl": "https://api.postalpincode.in",
         "endpoint": "/pincode/411001",
         "apiDescription": "India Post lookup for PIN code 411001: post offices, district and state."},
    ],
}


class AppSession:
    """Context manager: one Flask app with one user whose resources are the
    demo database, Excel cards and policy documents of one domain."""

    def __init__(self, domain: str, target: DbTarget, model: str, api_key: str = ""):
        self.domain = domain
        self.target = target
        self.model = model
        self.api_key = api_key
        self.setup_log = []
        self._tmpdir = None
        self._ctx = None
        self.client = None
        self.user_id = None
        self._headers = {}

    # ------------------------------------------------------------------
    def __enter__(self):
        _stub_unavailable_embeddings()
        self._tmpdir = tempfile.TemporaryDirectory(prefix=f"saarthi-app-{self.domain}-")
        sqlite_base = f"sqlite:///{self._tmpdir.name}/app"

        from config.config import TestingConfig
        TestingConfig.SQLALCHEMY_DATABASE_URI = f"{sqlite_base}_core.db"
        TestingConfig.SQLALCHEMY_BINDS = {
            "core": f"{sqlite_base}_core.db",
            "resources": f"{sqlite_base}_resources.db",
            "workspace": f"{sqlite_base}_workspace.db",
        }
        self._isolate_spreadsheet_store()
        from app import create_app, db, limiter
        app = create_app("testing")
        limiter.enabled = False  # setup sends more uploads per minute than the per-route limits allow
        self._ctx = app.app_context()
        self._ctx.push()
        db.create_all()
        self.client = app.test_client()
        self._allow_unresolvable_public_hosts()
        self._apply_router_budget_override()

        self._create_user()
        self._connect_database()
        self._upload_spreadsheets()
        self._upload_documents()
        self._register_apis()
        return self

    def __exit__(self, *exc):
        if self._ctx is not None:
            self._ctx.pop()
        if self._tmpdir is not None:
            self._tmpdir.cleanup()
        return False

    def _isolate_spreadsheet_store(self):
        """Spreadsheet tables live in one on-disk manifest keyed by
        connection id (uploads/spreadsheets). Every run starts a fresh app
        database whose ids restart at 1, so a shared manifest would hand this
        run's connections the tables of earlier runs - and of the other
        domain. Each run gets its own folder."""
        import os
        from app.services import spreadsheet_service
        folder = os.path.join(self._tmpdir.name, "spreadsheets")
        spreadsheet_service.SPREADSHEET_FOLDER = folder
        spreadsheet_service.MANIFEST_FILE = os.path.join(folder, "spreadsheet_metadata.json")

    def _allow_unresolvable_public_hosts(self):
        """Sandboxes that reach the internet only through an HTTPS proxy
        cannot resolve public hosts locally, so the app's SSRF guard
        (network_guard.is_safe_url) rejects them with "Could not resolve
        this host". Only that verdict is overridden; private and loopback
        addresses are still refused."""
        from app.routes import api_routes
        from app.services import api_services
        from app.utils.network_guard import is_safe_url

        def guard(url):
            safe, reason = is_safe_url(url)
            if not safe and reason == "Could not resolve this host.":
                return True, ""
            return safe, reason

        for module in (api_routes, api_services):
            module.is_safe_url = guard

    def _apply_router_budget_override(self):
        """REGRESSION_ROUTER_BUDGET=<tokens> replaces the router's context
        budget (router_service.ROUTER_CONTEXT_TOKEN_BUDGET) for this run
        only, to measure how much routing depends on it."""
        value = os.getenv("REGRESSION_ROUTER_BUDGET", "").strip()
        if value:
            from app.services import router_service
            router_service.ROUTER_CONTEXT_TOKEN_BUDGET = int(value)
            self._log(f"router context budget overridden to {value} tokens")

    # ------------------------------------------------------------------
    def _log(self, text: str):
        self.setup_log.append(text)
        print(f"  [setup] {text}", flush=True)

    def _check(self, response, what: str) -> dict:
        body = response.get_json(silent=True) or {}
        if response.status_code >= 400:
            raise RuntimeError(f"{what} failed ({response.status_code}): {body}")
        return body

    def _create_user(self):
        from flask_jwt_extended import create_access_token
        from app import db
        from app.models.user import User

        user = User(name=f"Regression {self.domain}", email=f"regression-{self.domain}@example.invalid",
                    role="admin", status="active", email_verified=True)
        user.set_password(uuid.uuid4().hex)
        db.session.add(user)
        db.session.commit()
        self.user_id = user.id
        self._headers = {"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}
        self._log(f"user {user.id} created")

    def _connect_database(self):
        body = self._check(self.client.post("/api/databases/", headers=self._headers, json={
            "name": f"{self.domain.title()} demo", "type": "PostgreSQL",
            "host": self.target.host, "port": self.target.port, "database": self.target.dbname,
            "username": self.target.user, "password": self.target.password,
        }), "create database connection")
        db_id = (body.get("database") or {}).get("id")
        self._check(self.client.post(f"/api/databases/{db_id}/process", headers=self._headers),
                    "process database connection")
        self._log(f"database {self.target.dbname} connected and processed (id {db_id})")

    def _upload_spreadsheets(self):
        for path in sorted((DEMO_DIRS[self.domain] / "output" / "excel").glob("*.xlsx")):
            if path.name.startswith("~$"):  # Office lock file
                continue
            with path.open("rb") as fh:
                body = self._check(self.client.post(
                    "/api/databases/excel", headers=self._headers, content_type="multipart/form-data",
                    data={"name": path.stem, "file": (fh, path.name)}), f"upload {path.name}")
            for conn in body.get("databases") or []:
                self._check(self.client.post(f"/api/databases/{conn['id']}/process", headers=self._headers),
                            f"process {path.name}")
            self._log(f"spreadsheet {path.name}: {body.get('message', '')}")

    def _upload_documents(self):
        for path in sorted((DEMO_DIRS[self.domain] / "output" / "guidelines").glob("*.docx")):
            if path.name.startswith("~$"):
                continue
            with path.open("rb") as fh:
                body = self._check(self.client.post(
                    "/api/upload/unstructured", headers=self._headers, content_type="multipart/form-data",
                    data={"files": (fh, path.name), "file_type": "documents"}), f"upload {path.name}")
            for f in body.get("files") or []:
                self._check(self.client.post(f"/api/datasources/unstructured/{f['document_code']}/process",
                                             headers=self._headers), f"process {path.name}")
            self._log(f"document {path.name} embedded")

    def _register_apis(self):
        for tool in API_TOOLS.get(self.domain, []):
            self._check(self.client.post("/api_connectors/save_tool", headers=self._headers,
                                         json={**tool, "method": "GET", "authType": "none"}),
                        f"register API {tool['integrationName']}")
            self._log(f"API connector {tool['integrationName']} registered")

    # ------------------------------------------------------------------
    def ask(self, question_id: str, question: str) -> PipelineOutcome:
        from app.services.router_service import RouterService

        outcome = PipelineOutcome(question_id=question_id)
        start = time.monotonic()
        try:
            response = RouterService().get_smart_response(
                question,
                model_name=self.model,
                session_id=f"regression-{self.domain}-{question_id}-{uuid.uuid4().hex[:6]}",
                custom_key=self.api_key,
                user_id=self.user_id,
            ) or {}
            table = response.get("table") or []
            outcome.sql = response.get("sql") or None
            outcome.columns = list(table[0].keys()) if table and isinstance(table[0], dict) else []
            outcome.rows = _rows_from_records(table, outcome.columns)
            outcome.message = response.get("answer") or ""
            outcome.steps = [s if isinstance(s, str) else str(s) for s in (response.get("steps") or [])]
            outcome.route = response.get("router_decision")
        except Exception as e:  # recorded in the report; one question must not stop the run
            outcome.error = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=5)}"
        outcome.duration_s = round(time.monotonic() - start, 2)
        return outcome

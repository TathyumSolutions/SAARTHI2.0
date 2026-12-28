"""
A small Saarthi "world" for API tests: the full app (create_app('testing'))
on throw-away SQLite files, the rate limiter off unless a test turns it on,
no real email, and a fixed set of people:

    sa      platform super admin (in SUPERADMIN_EMAILS), no company
    admin   ACME admin            asha, bob   ACME users
    pending ACME user waiting for approval
    zed     OTHER company admin   olga        OTHER user

Import the fixtures you need into a test file:

    from tests.world import app, client, people, auth  # noqa: F401
"""
import os
import sys

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
os.environ.setdefault("OPENAI_API_KEY", "sk-test")

import tests.conftest  # noqa: E402,F401  (offline stubs)

SUPERADMIN = "sa@platform.test"


@pytest.fixture
def app(tmp_path, monkeypatch):
    import importlib
    importlib.import_module("config.config")
    cfg = sys.modules["config.config"].TestingConfig
    sqlite = lambda name: "sqlite:///" + str(tmp_path / f"{name}.db")  # noqa: E731
    monkeypatch.setattr(cfg, "SQLALCHEMY_DATABASE_URI", sqlite("core"), raising=False)
    monkeypatch.setattr(cfg, "SQLALCHEMY_BINDS", {"core": sqlite("core"), "resources": sqlite("resources"),
                                                  "workspace": sqlite("workspace")}, raising=False)
    monkeypatch.setattr(cfg, "RATELIMIT_STORAGE_URI", "memory://", raising=False)
    monkeypatch.setattr(cfg, "SUPERADMIN_EMAILS", [SUPERADMIN], raising=False)

    from app import create_app, db, limiter
    from app.routes import auth_routes
    flask_app = create_app("testing")
    flask_app.sent_links = []
    monkeypatch.setattr(auth_routes, "send_verification_email",
                        lambda to, name, link: flask_app.sent_links.append((to, link)))
    monkeypatch.setattr(limiter, "enabled", False)
    flask_app.instance_path = str(tmp_path / "instance")
    os.makedirs(flask_app.instance_path, exist_ok=True)
    with flask_app.app_context():
        db.create_all()
        yield flask_app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def people(app):
    from app import db
    from app.models.company import Company
    from app.models.user import User
    db.session.add_all([Company(company_code="ACME", company_name="Acme Ltd"),
                        Company(company_code="OTHER", company_name="Other Co")])
    db.session.commit()

    def make(key, email, company, role="user", status="active"):
        user = User(name=key.title(), email=email, company_code=company, role=role,
                    status=status, email_verified=True)
        user.set_password("Passw0rd!")
        db.session.add(user)
        return user
    users = {
        "sa": make("sa", SUPERADMIN, None, role="admin"),
        "admin": make("admin", "admin@acme.test", "ACME", role="admin"),
        "asha": make("asha", "asha@acme.test", "ACME"),
        "bob": make("bob", "bob@acme.test", "ACME"),
        "pending": make("pending", "pending@acme.test", "ACME", status="pending"),
        "zed": make("zed", "zed@other.test", "OTHER", role="admin"),
        "olga": make("olga", "olga@other.test", "OTHER"),
    }
    db.session.commit()
    return users


@pytest.fixture
def auth(app):
    """auth(user) -> request headers carrying a valid login token for that user."""
    from flask_jwt_extended import create_access_token

    def headers(user):
        return {"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}
    return headers


# ------------------------------------------------------------ resources
def make_database(owner, name="Sales DB", **fields):
    from app import db
    from app.models.database_connection import DatabaseConnection
    conn = DatabaseConnection(name=name, type=fields.pop("type", "PostgreSQL"), host="localhost", port=5432,
                              database=fields.pop("database", "salesdb"), username="u", password="p",
                              company_code=owner.company_code, created_by_user_id=owner.id,
                              status="connected", **fields)
    db.session.add(conn)
    db.session.commit()
    return conn


def make_file(owner, code="DOC-1", name="policy.pdf", **fields):
    from app import db
    from app.models.file_resource import FileResource
    f = FileResource(document_code=code, file_name=name, file_path=f"/tmp/{name}", status=fields.pop("status", "processed"),
                     company_code=owner.company_code, created_by_user_id=owner.id, **fields)
    db.session.add(f)
    db.session.commit()
    return f


def make_api(owner, name="rates_api", **fields):
    from app import db
    from app.models.api_connector import ApiConnector
    a = ApiConnector(integration_name=name, base_url="https://api.example.com", endpoint="/rates",
                     api_description="Interest rates", company_code=owner.company_code,
                     created_by_user_id=owner.id, **fields)
    db.session.add(a)
    db.session.commit()
    return a


def make_model(owner, name="team-gpt", **fields):
    from app import db
    from app.models.model_config import ModelConfiguration
    m = ModelConfiguration(name=name, model=fields.pop("model", "gpt-4o-mini"), provider=fields.pop("provider", "openai"),
                           user_id=owner.id, company_code=owner.company_code, **fields)
    db.session.add(m)
    db.session.commit()
    return m


def postgres_url():
    """The PostgreSQL server for tests (TEST_POSTGRES_URL), or None if it
    cannot be reached - tests that need it are then skipped as CANNOT TEST."""
    import psycopg2
    url = os.getenv("TEST_POSTGRES_URL", "postgresql://saarthi:password@localhost:5432/postgres")
    try:
        psycopg2.connect(url, connect_timeout=3).close()
        return url
    except Exception:
        return None

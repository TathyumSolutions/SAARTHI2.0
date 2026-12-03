"""
Configuration settings for different environments
"""
import os
from datetime import timedelta
from urllib.parse import urlparse, urlunparse
from dotenv import load_dotenv

load_dotenv()


def _derive_db_url(base_url, db_name):
    """
    Swaps just the database name in a connection URL, keeping the same
    host/port/credentials - so the app's 3 logical databases (core,
    resources, workspace) are always derived from ONE configured base URL
    instead of each needing its own env var. Works for both Postgres
    (swap the URL path) and SQLite (swap the filename), so local dev
    without Postgres still gets 3 separate, independent databases.
    """
    parsed = urlparse(base_url)
    if parsed.scheme.startswith('sqlite'):
        return f"sqlite:///{db_name}.db"
    return urlunparse(parsed._replace(path=f"/{db_name}"))


class Config:
    """Base configuration"""
    SECRET_KEY = os.getenv('SECRET_KEY', 'dev-secret-key')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    JWT_SECRET_KEY = os.getenv('JWT_SECRET_KEY', 'jwt-secret-key')
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=1)
    # Default is headers only - query-string tokens (needed for the SSE
    # Chain of Thought stream, since browsers' native EventSource can't set
    # custom headers) are opted into per-route with
    # @jwt_required(locations=["query_string"]), not globally. Query
    # strings routinely end up in server access logs and browser history,
    # so every other endpoint should only ever accept the Authorization
    # header.
    JWT_TOKEN_LOCATION = ['headers']
    JWT_QUERY_STRING_NAME = 'token'
    
    # CORS
    CORS_HEADERS = 'Content-Type'
    
    # Database
    # The app is split into 3 logical databases (see app/models/ - core:
    # identity/tenancy/access/audit, resources: database connections/files/
    # API connectors, workspace: chat/model-config/feedback), all derived
    # from this one base URL so there's a single place to point the app at
    # a different Postgres server. DATABASE_URL's own dbname is ignored -
    # only host/port/credentials are kept, since the 3 logical databases
    # each get their own name via _derive_db_url.
    _BASE_DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://saarthi:password@db:5432/saarthi')
    SQLALCHEMY_DATABASE_URI = _derive_db_url(_BASE_DATABASE_URL, 'saarthi_core_db')
    SQLALCHEMY_BINDS = {
        'core': _derive_db_url(_BASE_DATABASE_URL, 'saarthi_core_db'),
        'resources': _derive_db_url(_BASE_DATABASE_URL, 'saarthi_resources_db'),
        'workspace': _derive_db_url(_BASE_DATABASE_URL, 'saarthi_workspace_db'),
    }
    # Applies to the default engine AND every named bind above. Without
    # pre-ping, a connection that Postgres (or a container restart) has
    # already dropped sits in the pool looking healthy until the next
    # checkout hands it to a request - which then fails with a confusing
    # "ResourceClosedError: This result object does not return rows" on
    # its very first query instead of a clear connection error. pre_ping
    # tests each pooled connection with a cheap SELECT before handing it
    # out and transparently reconnects if that fails; pool_recycle retires
    # connections older than 5 minutes so they never get old enough to hit
    # this in the first place.
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True,
        'pool_recycle': 300,
        'pool_reset_on_return': 'rollback',
    }

    # Superadmin emails (comma-separated) allowed to provision new
    # companies via /api/platform/companies - not a signup-able role,
    # nobody can self-elevate into it.
    SUPERADMIN_EMAILS = [e.strip().lower() for e in os.getenv('SUPERADMIN_EMAILS', '').split(',') if e.strip()]

    # Redis
    REDIS_URL = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
    
    # LLM API Keys
    OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
    ANTHROPIC_API_KEY = os.getenv('ANTHROPIC_API_KEY')
    AZURE_OPENAI_KEY = os.getenv('AZURE_OPENAI_KEY')
    AZURE_OPENAI_ENDPOINT = os.getenv('AZURE_OPENAI_ENDPOINT')
    
    # SharePoint import on the Files page - Microsoft sign-in (MSAL auth
    # code flow, delegated Graph permissions Sites.Read.All + Files.Read.All).
    # Register an app in Microsoft Entra ID, add a Web redirect URI of
    # <app base URL>/api/sharepoint/callback, and set these. TENANT_ID may
    # be a tenant GUID/domain, or 'organizations' for any work account.
    # REDIRECT_URI is optional - it defaults to the callback URL derived from
    # the request, which is wrong behind a TLS-terminating proxy.
    SHAREPOINT_CLIENT_ID = os.getenv('SHAREPOINT_CLIENT_ID')
    SHAREPOINT_CLIENT_SECRET = os.getenv('SHAREPOINT_CLIENT_SECRET')
    SHAREPOINT_TENANT_ID = os.getenv('SHAREPOINT_TENANT_ID', 'organizations')
    SHAREPOINT_REDIRECT_URI = os.getenv('SHAREPOINT_REDIRECT_URI')

    # AWS
    AWS_ACCESS_KEY_ID = os.getenv('AWS_ACCESS_KEY_ID')
    AWS_SECRET_ACCESS_KEY = os.getenv('AWS_SECRET_ACCESS_KEY')
    AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')

class DevelopmentConfig(Config):
    """Development configuration"""
    DEBUG = True
    TESTING = False

class ProductionConfig(Config):
    """Production configuration"""
    DEBUG = False
    TESTING = False

class TestingConfig(Config):
    """Testing configuration"""
    DEBUG = True
    TESTING = True
    SQLALCHEMY_DATABASE_URI = _derive_db_url('sqlite:///test_saarthi.db', 'test_saarthi_core')
    SQLALCHEMY_BINDS = {
        'core': _derive_db_url('sqlite:///test_saarthi.db', 'test_saarthi_core'),
        'resources': _derive_db_url('sqlite:///test_saarthi.db', 'test_saarthi_resources'),
        'workspace': _derive_db_url('sqlite:///test_saarthi.db', 'test_saarthi_workspace'),
    }

config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestingConfig,
    'default': DevelopmentConfig
}

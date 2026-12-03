"""
SharePoint access for the Files page, via Microsoft Graph.

Each Saarthi user signs in with their own Microsoft 365 account (MSAL
OAuth 2.0 auth code flow with PKCE, delegated permissions), so they can
only ever browse and import what SharePoint already lets them read. Only
read scopes are requested - Saarthi never writes back to SharePoint.

Flow:
  1. begin_sign_in()    - builds the Microsoft sign-in URL and stores the
                          pending flow (keyed by OAuth state) on the user's
                          SharePointAccount row.
  2. complete_sign_in() - the /callback redirect from Microsoft; matches
                          the state back to that row, redeems the code and
                          stores the encrypted MSAL token cache.
  3. Graph calls        - acquire_token_silent() from that cache (refreshing
                          as needed); an expired/revoked sign-in raises
                          SharePointAuthRequired so the UI asks again.

Imported files are downloaded to the server and saved as ordinary Files
rows (see file_import_service.save_imported_file) - Process then runs the
RAG or Excel engine on them like any other upload.
"""
from __future__ import annotations

import json
import re
import tempfile
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

try:
    import msal
except ImportError:  # pip install -r requirements.txt adds it
    msal = None
from flask import current_app

from app import db
from app.models.file_resource import SOURCE_SHAREPOINT
from app.models.sharepoint_account import SharePointAccount
from app.services.file_import_service import ImportReport, save_imported_file
from app.services.file_type_detection import SUPPORTED_EXTENSIONS, extension_of
from app.utils.crypto import decrypt, encrypt

GRAPH_BASE = 'https://graph.microsoft.com/v1.0'
# Delegated, read-only. MSAL adds openid/profile/offline_access itself.
SCOPES = ['Sites.Read.All', 'Files.Read.All']

FLOW_TTL = timedelta(minutes=10)
REQUEST_TIMEOUT = 30
DOWNLOAD_TIMEOUT = 300
MAX_IMPORT_ITEMS = 50
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_LIST_ITEMS = 1000
_CHUNK = 1024 * 1024
_SPOOL_IN_MEMORY = 8 * 1024 * 1024

# Graph ids: site ids look like "host,guid,guid", drive ids "b!...",
# item ids alphanumeric. Anything else never reaches a Graph URL.
_GRAPH_ID = re.compile(r'^[A-Za-z0-9!,._\-]{1,512}$')


def _utcnow():
    # Naive UTC, matching how the DateTime columns are stored.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SharePointNotConfigured(Exception):
    """The Entra ID app registration settings are missing."""


class SharePointAuthRequired(Exception):
    """The user is not signed in, or the sign-in expired/was revoked."""


class SharePointError(Exception):
    """A Graph/sign-in failure whose message is safe to show the user."""


# --- configuration -----------------------------------------------------

def _settings():
    cfg = current_app.config
    return {
        'client_id': cfg.get('SHAREPOINT_CLIENT_ID'),
        'client_secret': cfg.get('SHAREPOINT_CLIENT_SECRET'),
        'tenant_id': cfg.get('SHAREPOINT_TENANT_ID') or 'organizations',
        'redirect_uri': cfg.get('SHAREPOINT_REDIRECT_URI'),
    }


def is_configured() -> bool:
    s = _settings()
    return bool(msal and s['client_id'] and s['client_secret'])


def configured_redirect_uri() -> str | None:
    return _settings()['redirect_uri']


def _msal_app(cache=None):
    s = _settings()
    if not is_configured():
        raise SharePointNotConfigured()
    return msal.ConfidentialClientApplication(
        s['client_id'],
        client_credential=s['client_secret'],
        authority=f"https://login.microsoftonline.com/{s['tenant_id']}",
        token_cache=cache,
    )


# --- account / sign-in -------------------------------------------------

def get_account(user) -> SharePointAccount | None:
    return SharePointAccount.query.filter_by(user_id=user.id).first()


def status(user) -> dict:
    account = get_account(user)
    connected = bool(account and account.is_connected)
    return {
        'configured': is_configured(),
        'connected': connected,
        'account_name': account.account_name if connected else None,
        'account_username': account.account_username if connected else None,
    }


def begin_sign_in(user, redirect_uri: str) -> str:
    """Starts a Microsoft sign-in for `user`; returns the URL to open."""
    app = _msal_app()
    flow = app.initiate_auth_code_flow(SCOPES, redirect_uri=redirect_uri, prompt='select_account')
    if 'auth_uri' not in flow:
        raise SharePointError(flow.get('error_description') or 'Could not start Microsoft sign-in.')

    account = get_account(user)
    if not account:
        account = SharePointAccount(user_id=user.id, company_code=user.company_code)
        db.session.add(account)
    account.pending_state = flow['state']
    account.pending_flow = encrypt(json.dumps(flow))
    account.pending_created_at = _utcnow()
    db.session.commit()
    return flow['auth_uri']


def complete_sign_in(query_args: dict) -> SharePointAccount:
    """Handles Microsoft's redirect back to /callback. Raises
    SharePointError with a safe message on any failure."""
    state = query_args.get('state')
    if not state:
        raise SharePointError('The sign-in response was missing its state.')
    account = SharePointAccount.query.filter_by(pending_state=state).first()
    if not account or not account.pending_flow:
        raise SharePointError('This sign-in link has already been used or was not started here. Please try again.')

    flow_json = decrypt(account.pending_flow)
    started = account.pending_created_at
    account.pending_state = None
    account.pending_flow = None
    account.pending_created_at = None
    db.session.commit()

    if not started or _utcnow() - started > FLOW_TTL:
        raise SharePointError('The sign-in took too long and expired. Please try again.')
    if query_args.get('error'):
        raise SharePointError(query_args.get('error_description') or 'Microsoft sign-in was cancelled.')

    if not is_configured():
        raise SharePointNotConfigured()
    cache = msal.SerializableTokenCache()
    app = _msal_app(cache)
    try:
        result = app.acquire_token_by_auth_code_flow(json.loads(flow_json), query_args)
    except ValueError:
        # MSAL raises ValueError when state/flow don't match (CSRF guard).
        raise SharePointError('The sign-in response did not match this request. Please try again.')
    if 'access_token' not in result:
        raise SharePointError(result.get('error_description') or 'Microsoft sign-in failed.')

    claims = result.get('id_token_claims') or {}
    account.account_name = claims.get('name')
    account.account_username = claims.get('preferred_username')
    account.token_cache = encrypt(cache.serialize())
    db.session.commit()
    return account


def sign_out(user):
    account = get_account(user)
    if account:
        db.session.delete(account)
        db.session.commit()


def _access_token(user) -> str:
    account = get_account(user)
    if not account or not account.token_cache:
        raise SharePointAuthRequired()
    if not is_configured():
        raise SharePointNotConfigured()

    cache = msal.SerializableTokenCache()
    try:
        cache.deserialize(decrypt(account.token_cache))
    except (ValueError, TypeError):
        raise SharePointAuthRequired()
    app = _msal_app(cache)
    accounts = app.get_accounts()
    result = app.acquire_token_silent(SCOPES, account=accounts[0]) if accounts else None
    if cache.has_state_changed:
        account.token_cache = encrypt(cache.serialize())
        db.session.commit()
    if not result or 'access_token' not in result:
        raise SharePointAuthRequired()
    return result['access_token']


# --- Graph -------------------------------------------------------------

def _graph_id(value: str, what: str) -> str:
    if not value or not _GRAPH_ID.match(value):
        raise SharePointError(f'Invalid {what}.')
    return quote(value, safe=',!')


def _graph_get(user, url: str, params=None) -> dict:
    if not url.startswith(GRAPH_BASE):
        raise SharePointError('Unexpected Microsoft Graph address.')
    try:
        resp = requests.get(
            url, params=params, timeout=REQUEST_TIMEOUT,
            headers={'Authorization': f'Bearer {_access_token(user)}', 'Accept': 'application/json'},
        )
    except requests.RequestException as e:
        raise SharePointError(f'Could not reach Microsoft Graph: {e.__class__.__name__}.')
    if resp.status_code == 401:
        raise SharePointAuthRequired()
    if resp.status_code == 403:
        raise SharePointError('Your Microsoft account does not have access to this SharePoint location.')
    if resp.status_code == 404:
        raise SharePointError('That SharePoint location was not found.')
    if not resp.ok:
        try:
            detail = resp.json().get('error', {}).get('message')
        except ValueError:
            detail = None
        raise SharePointError(detail or f'Microsoft Graph returned HTTP {resp.status_code}.')
    return resp.json()


def _graph_list(user, url: str, params=None) -> list:
    """Follows @odata.nextLink pages up to MAX_LIST_ITEMS values."""
    values, next_url, next_params = [], url, params
    while next_url and len(values) < MAX_LIST_ITEMS:
        page = _graph_get(user, next_url, next_params)
        values.extend(page.get('value', []))
        next_url, next_params = page.get('@odata.nextLink'), None
    return values[:MAX_LIST_ITEMS]


def search_sites(user, query: str | None) -> list:
    q = (query or '').strip() or '*'
    sites = _graph_list(user, f'{GRAPH_BASE}/sites', {'search': q})
    return [
        {'id': s.get('id'), 'name': s.get('displayName') or s.get('name'), 'web_url': s.get('webUrl')}
        for s in sites if s.get('id')
    ]


def list_drives(user, site_id: str) -> list:
    drives = _graph_list(
        user, f"{GRAPH_BASE}/sites/{_graph_id(site_id, 'site')}/drives",
        {'$select': 'id,name,driveType,webUrl'},
    )
    return [{'id': d.get('id'), 'name': d.get('name'), 'web_url': d.get('webUrl')} for d in drives if d.get('id')]


def _serialize_item(item: dict) -> dict:
    is_folder = 'folder' in item
    ext = extension_of(item.get('name') or '')
    return {
        'id': item.get('id'),
        'name': item.get('name'),
        'is_folder': is_folder,
        'size': item.get('size'),
        'child_count': (item.get('folder') or {}).get('childCount') if is_folder else None,
        'modified': item.get('lastModifiedDateTime'),
        'web_url': item.get('webUrl'),
        'supported': (not is_folder) and ext in SUPPORTED_EXTENSIONS
                     and (item.get('size') or 0) <= MAX_FILE_BYTES,
    }


def list_children(user, drive_id: str, item_id: str | None = None) -> list:
    drive = _graph_id(drive_id, 'library')
    base = f"{GRAPH_BASE}/drives/{drive}/items/{_graph_id(item_id, 'folder')}" if item_id else f'{GRAPH_BASE}/drives/{drive}/root'
    items = _graph_list(
        user, f'{base}/children',
        {'$select': 'id,name,size,folder,file,webUrl,lastModifiedDateTime', '$top': '200'},
    )
    rows = [_serialize_item(i) for i in items if i.get('id')]
    rows.sort(key=lambda r: (not r['is_folder'], (r['name'] or '').lower()))
    return rows


def _download(user, drive: str, item: str):
    """The item's bytes in a spooled temp file, capped at MAX_FILE_BYTES.
    Graph answers /content with a redirect to a pre-authenticated download
    URL; requests drops the Authorization header on that cross-host hop."""
    url = f'{GRAPH_BASE}/drives/{drive}/items/{item}/content'
    try:
        resp = requests.get(url, headers={'Authorization': f'Bearer {_access_token(user)}'},
                            stream=True, timeout=DOWNLOAD_TIMEOUT)
    except requests.RequestException as e:
        raise SharePointError(f'Download failed: {e.__class__.__name__}.')
    with resp:
        if resp.status_code == 401:
            raise SharePointAuthRequired()
        if not resp.ok:
            raise SharePointError(f'Download failed (HTTP {resp.status_code}).')
        spool = tempfile.SpooledTemporaryFile(max_size=_SPOOL_IN_MEMORY)
        written = 0
        for chunk in resp.iter_content(_CHUNK):
            written += len(chunk)
            if written > MAX_FILE_BYTES:
                spool.close()
                raise SharePointError(f'Larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.')
            spool.write(chunk)
    spool.seek(0)
    return spool


def import_items(user, drive_id: str, item_ids: list, description: str | None = None) -> ImportReport:
    """Downloads the chosen SharePoint files into the Files page (status
    'uploaded', ready for Process). Folders and unsupported files are
    skipped and reported; an expired sign-in aborts the whole import."""
    ids = [i for i in dict.fromkeys(item_ids or []) if isinstance(i, str)]
    if not ids:
        raise SharePointError('No files selected.')
    if len(ids) > MAX_IMPORT_ITEMS:
        raise SharePointError(f'Select at most {MAX_IMPORT_ITEMS} files per import.')

    drive = _graph_id(drive_id, 'library')
    report = ImportReport()
    for raw_id in ids:
        try:
            item = _graph_id(raw_id, 'file')
            meta = _graph_get(user, f'{GRAPH_BASE}/drives/{drive}/items/{item}',
                              {'$select': 'id,name,size,file,folder,webUrl'})
        except SharePointError as e:
            report.skip(raw_id, str(e))
            continue

        name = meta.get('name') or raw_id
        if 'folder' in meta:
            report.skip(name, 'Folders are not imported - open the folder and select its files.')
            continue
        ext = extension_of(name)
        if ext not in SUPPORTED_EXTENSIONS:
            report.skip(name, f"Unsupported type{' .' + ext if ext else ''} - supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}.")
            continue
        if (meta.get('size') or 0) > MAX_FILE_BYTES:
            report.skip(name, f'Larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.')
            continue

        try:
            stream = _download(user, drive, item)
        except SharePointError as e:
            report.skip(name, str(e))
            continue
        try:
            with stream:
                resource = save_imported_file(
                    user, name, stream, source=SOURCE_SHAREPOINT,
                    source_ref=meta.get('webUrl'), description=description,
                )
        except ValueError as e:
            report.skip(name, str(e))
            continue
        report.imported.append(resource.to_dict())
    return report

"""
SharePoint API Routes - Microsoft sign-in, browsing and importing
SharePoint files into the Files page (see app/services/sharepoint_service.py).

Every route needs the Saarthi JWT except /callback: that one is Microsoft
redirecting the sign-in popup back here, so it carries no Authorization
header - it is tied back to the user by the one-time OAuth state stored
when that user started the sign-in.
"""
from flask import Blueprint, jsonify, render_template, request, url_for
from flask_jwt_extended import jwt_required

from app import limiter
from app.services import sharepoint_service as sp
from app.utils.auth_helpers import get_current_user

bp = Blueprint('sharepoint', __name__, url_prefix='/api/sharepoint')

NOT_CONFIGURED_MESSAGE = (
    'SharePoint sign-in is not set up on this server. An administrator needs to set '
    'SHAREPOINT_CLIENT_ID and SHAREPOINT_CLIENT_SECRET (Microsoft Entra ID app registration).'
)


def _error(e):
    """Maps a sharepoint_service exception to a JSON response."""
    if isinstance(e, sp.SharePointNotConfigured):
        return jsonify({'error': NOT_CONFIGURED_MESSAGE, 'code': 'not_configured'}), 503
    if isinstance(e, sp.SharePointAuthRequired):
        return jsonify({'error': 'Please sign in to SharePoint again.', 'code': 'auth_required'}), 401
    return jsonify({'error': str(e), 'code': 'sharepoint_error'}), 502


def _redirect_uri():
    return sp.configured_redirect_uri() or url_for('sharepoint.callback', _external=True)


@bp.route('/status', methods=['GET'])
@jwt_required()
def status():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required'}), 401
    return jsonify(sp.status(user)), 200


@bp.route('/auth-url', methods=['POST'])
@jwt_required()
@limiter.limit("10 per minute")
def auth_url():
    """Starts a Microsoft sign-in; the page opens the returned URL in a popup."""
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        return jsonify({'auth_url': sp.begin_sign_in(user, _redirect_uri())}), 200
    except (sp.SharePointNotConfigured, sp.SharePointError) as e:
        return _error(e)


@bp.route('/callback', methods=['GET'])
@limiter.limit("20 per minute")
def callback():
    """Microsoft's redirect back to the sign-in popup (no Saarthi JWT)."""
    try:
        account = sp.complete_sign_in(request.args.to_dict())
        ok, message = True, f"Signed in as {account.account_name or account.account_username or 'your Microsoft account'}."
    except sp.SharePointNotConfigured:
        ok, message = False, NOT_CONFIGURED_MESSAGE
    except sp.SharePointError as e:
        ok, message = False, str(e)
    return render_template('sharepoint_callback.html', ok=ok, message=message), (200 if ok else 400)


@bp.route('/logout', methods=['POST'])
@jwt_required()
def logout():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required'}), 401
    sp.sign_out(user)
    return jsonify({'message': 'Signed out of SharePoint.'}), 200


@bp.route('/sites', methods=['GET'])
@jwt_required()
def sites():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        return jsonify({'sites': sp.search_sites(user, request.args.get('q'))}), 200
    except (sp.SharePointNotConfigured, sp.SharePointAuthRequired, sp.SharePointError) as e:
        return _error(e)


@bp.route('/sites/<site_id>/drives', methods=['GET'])
@jwt_required()
def drives(site_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        return jsonify({'drives': sp.list_drives(user, site_id)}), 200
    except (sp.SharePointNotConfigured, sp.SharePointAuthRequired, sp.SharePointError) as e:
        return _error(e)


@bp.route('/drives/<drive_id>/children', methods=['GET'])
@jwt_required()
def children(drive_id):
    """Folder contents; ?item=<folder id> for a subfolder, else the library root."""
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required'}), 401
    try:
        return jsonify({'items': sp.list_children(user, drive_id, request.args.get('item') or None)}), 200
    except (sp.SharePointNotConfigured, sp.SharePointAuthRequired, sp.SharePointError) as e:
        return _error(e)


@bp.route('/import', methods=['POST'])
@jwt_required()
@limiter.limit("10 per minute")
def import_files():
    """
    Copies the selected SharePoint files into the Files page, ready for
    Process (which picks the RAG or Excel engine by each file's type).
    Body: { "drive_id": "...", "item_ids": ["..."], "description": "..." }
    Response: { "files": [...], "skipped": [{"name", "reason"}] }
    """
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required'}), 401
    body = request.get_json(silent=True) or {}
    item_ids = body.get('item_ids')
    if not isinstance(item_ids, list):
        return jsonify({'error': 'item_ids must be a list'}), 400
    description = (body.get('description') or '').strip() or None
    try:
        report = sp.import_items(user, body.get('drive_id') or '', item_ids, description=description)
    except (sp.SharePointNotConfigured, sp.SharePointAuthRequired, sp.SharePointError) as e:
        return _error(e)
    if not report.imported:
        return jsonify({'error': 'None of the selected files could be imported.', **report.to_dict()}), 400
    return jsonify(report.to_dict()), 200

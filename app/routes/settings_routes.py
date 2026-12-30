from flask import Blueprint, jsonify, request
import yaml
import os
from flask_jwt_extended import jwt_required, get_jwt_identity

from app import db
from app.models.user import User

bp = Blueprint('settings', __name__)

RAG_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'services', 'rag_config.yaml'
)


def _deep_merge(base, updates):
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


@bp.route('/api/settings/rag-config', methods=['GET'])
@jwt_required()
def get_rag_config():
    with open(RAG_CONFIG_PATH, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
    return jsonify(config)


# Numeric document-search settings that must be checked before they are
# saved: (section path, key) -> (smallest allowed, largest allowed, whole number?)
_RAG_LIMITS = {
    ('chunking', 'chunk_size'): (50, 20000, True),
    ('chunking', 'chunk_overlap'): (0, 10000, True),
    ('embedding', 'batch_size'): (1, 1024, True),
    ('retrieval', 'top_k'): (1, 100, True),
    ('retrieval', 'similarity_score_threshold'): (0.0, 1.0, False),
}


def _rag_config_errors(config):
    """Plain-language problems with a merged document-search config."""
    errors = []
    for (section, key), (low, high, whole) in _RAG_LIMITS.items():
        block = config.get(section)
        if not isinstance(block, dict) or key not in block:
            continue
        value = block[key]
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not is_number or (whole and float(value) != int(value)):
            errors.append(f"{section}.{key} must be a {'whole ' if whole else ''}number")
        elif not low <= value <= high:
            errors.append(f"{section}.{key} must be between {low} and {high}")
    chunking = config.get('chunking') if isinstance(config.get('chunking'), dict) else {}
    size, overlap = chunking.get('chunk_size'), chunking.get('chunk_overlap')
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (size, overlap)) and overlap >= size:
        errors.append("chunking.chunk_overlap must be smaller than chunking.chunk_size")
    return errors


@bp.route('/api/settings/rag-config', methods=['POST'])
@jwt_required()
def update_rag_config():
    # One settings file serves every company on this server, so only an
    # admin may change it.
    from app.utils.decorators import is_superadmin
    user = User.query.get(int(get_jwt_identity()))
    if not user or not (user.role == 'admin' or is_superadmin(user)):
        return jsonify({"error": "Only an admin can change the document search settings"}), 403

    updates = request.get_json(silent=True)
    if not updates or not isinstance(updates, dict):
        return jsonify({"error": "No settings provided"}), 400

    with open(RAG_CONFIG_PATH, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f) or {}

    _deep_merge(config, updates)
    errors = _rag_config_errors(config)
    if errors:
        return jsonify({"error": "Settings not saved: " + "; ".join(errors), "errors": errors}), 400

    with open(RAG_CONFIG_PATH, 'w', encoding='utf-8') as f:
        yaml.safe_dump(config, f, sort_keys=False)

    return jsonify({"status": "success", "config": config})


@bp.route('/api/settings/query-instructions', methods=['GET'])
@jwt_required()
def get_query_instructions():
    """Standing instructions this user wants applied to every query -
    e.g. "for top N questions, rank by total sales amount unless told
    otherwise". Stored per-user (User.query_instructions), not in the
    shared rag_config.yaml, since it's personal to whoever is asking."""
    user = User.query.get(int(get_jwt_identity()))
    if not user:
        return jsonify({"error": "User not found"}), 404
    return jsonify({"instructions": user.query_instructions or ""})


@bp.route('/api/settings/query-instructions', methods=['POST'])
@jwt_required()
def update_query_instructions():
    user = User.query.get(int(get_jwt_identity()))
    if not user:
        return jsonify({"error": "User not found"}), 404

    data = request.get_json() or {}
    instructions = data.get('instructions', '')
    if not isinstance(instructions, str):
        return jsonify({"error": "'instructions' must be a string"}), 400

    user.query_instructions = instructions.strip() or None
    db.session.commit()
    return jsonify({"status": "success", "instructions": user.query_instructions or ""})

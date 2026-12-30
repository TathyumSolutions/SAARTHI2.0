"""
User Model Pipeline Routes
Handles user-specific model selection for pipeline steps
"""
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity, verify_jwt_in_request
from app import db
from app.models.user_model_pipeline import UserModelPipeline
from app.models.model_config import ModelConfiguration
from app.services.model_registry_service import (
    get_all_models_sorted,
    get_models_by_type,
    get_recommendations_for_preset,
    PIPELINE_STEPS,
    PRESET_TYPES,
    model_exists
)
from app.services.model_selection_service import is_local_model_id, same_kind_step_models

bp = Blueprint('user_model_pipeline', __name__, url_prefix='/api')


def _get_user_id() -> int:
    """The signed-in user's id. Without a valid login token the request is
    refused (401) - it never falls back to user 1."""
    from flask import abort
    try:
        verify_jwt_in_request()
        identity = get_jwt_identity()
        if isinstance(identity, dict):
            identity = identity.get('id') or identity.get('user_id')
        return int(identity)
    except Exception:
        abort(401)


def _registered_model_slugs(user_id: int) -> set:
    """Bare (unprefixed) model identifiers the user has already registered
    with their own credentials via Configure New Model, e.g. a config
    stored as "api://gpt-4o" yields "gpt-4o"."""
    configs = ModelConfiguration.query.filter_by(user_id=user_id).all()
    return {str(row.model or "").split("://", 1)[-1] for row in configs}


def _bare(model_name) -> str:
    return str(model_name or "").strip().split("://", 1)[-1].lower()


def _kind(model_name) -> str:
    """'oss' for a local (Ollama) model, 'api' for a cloud one."""
    return 'oss' if is_local_model_id(model_name) else 'api'


def _normalize_config(config) -> bool:
    """Brings a saved pipeline in line with the rule that the main model
    decides the kind: steps of the other kind (e.g. Llama steps saved under
    GPT by the former Balanced (Hybrid) preset) go back to following the
    main model, and the preset becomes the main model's kind. Returns True
    when something changed."""
    if not config.main_model:
        return False
    step_models = config.step_models if isinstance(config.step_models, dict) else {}
    cleaned = same_kind_step_models(step_models, config.main_model)
    preference = _kind(config.main_model)
    if cleaned == step_models and config.model_type_preference == preference:
        return False
    config.step_models = cleaned
    config.model_type_preference = preference
    return True


def _is_known_model(user_id: int, model_name) -> bool:
    """A registry model or one of this user's configured models, in either
    the bare ("gpt-4o") or prefixed ("api://gpt-4o") form the chat bar uses."""
    bare = _bare(model_name)
    if not bare:
        return False
    return model_exists(bare) or bare in {s.lower() for s in _registered_model_slugs(user_id)}


@bp.route('/models/registry', methods=['GET'])
def get_models_registry():
    """
    Get all available models sorted by overall score
    Includes metadata for sorting/display in main model dropdown

    Paid API models (GPT, Claude, etc.) only show up once the user has
    registered their own key for them via Configure New Model - they
    aren't offered as a selectable option before that. Open-source models
    that ship pre-installed (Llama 2 7B) are always available.
    """
    user_id = _get_user_id()
    try:
        registered = _registered_model_slugs(user_id)
        models = [
            m for m in get_all_models_sorted()
            if m.get('type') != 'api' or m.get('name') in registered
        ]
        return jsonify({
            'status': 'success',
            'count': len(models),
            'models': models
        }), 200
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@bp.route('/models/recommendations', methods=['GET'])
def get_model_recommendations():
    """
    Get recommended models for each pipeline step
    Query params:
      - type: 'oss' or 'api' (default: api)
    """
    try:
        preset_type = request.args.get('type', 'api').lower()

        if preset_type not in PRESET_TYPES:
            preset_type = 'api'
        
        recommendations = get_recommendations_for_preset(preset_type)
        
        return jsonify({
            'status': 'success',
            'preset_type': preset_type,
            'recommendations': recommendations,
            'steps': PIPELINE_STEPS
        }), 200
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@bp.route('/user/model-pipeline', methods=['GET'])
def get_user_model_pipeline():
    """
    Get user's saved model pipeline configuration
    """
    user_id = _get_user_id()
    try:
        
        config = UserModelPipeline.query.filter_by(user_id=user_id).first()
        
        if not config:
            # Return default empty config
            return jsonify({
                'status': 'success',
                'config': {
                    'user_id': user_id,
                    'main_model': None,
                    'model_type_preference': 'oss',
                    'step_models': {},
                    'created_at': None,
                    'updated_at': None
                }
            }), 200
        
        # A config saved before the main model decided the kind (or under
        # the removed Hybrid preset) is fixed here, so Settings shows the
        # model each step really runs on.
        if _normalize_config(config):
            db.session.add(config)
            db.session.commit()

        return jsonify({
            'status': 'success',
            'config': config.to_dict()
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@bp.route('/user/model-pipeline', methods=['POST'])
def save_user_model_pipeline():
    """
    Save user's model pipeline configuration
    
    Request body:
    {
        "main_model": "llama2:7b",
        "model_type_preference": "oss",  # or "api" (set from the main model's kind when one is given)
        "step_models": {
            "Query Sense": "llama2:7b",
            "SQL Generator": "gpt-4o",
            ...
        }
    }
    """
    user_id = _get_user_id()
    try:
        data = request.get_json() or {}
        
        # Validate input
        main_model = data.get('main_model')
        model_type_preference = data.get('model_type_preference', 'oss').lower()
        step_models = data.get('step_models', {})
        
        # Validate model_type_preference
        if model_type_preference not in PRESET_TYPES:
            model_type_preference = 'oss'
        
        # Validate step_models - ensure all selected models exist
        if main_model and not _is_known_model(user_id, main_model):
            return jsonify({'status': 'error', 'message': f"Unknown main model '{main_model}'"}), 400
        for step, model in step_models.items():
            if not _is_known_model(user_id, model):
                return jsonify({
                    'status': 'error',
                    'message': f"Unknown model '{model}' for step '{step}'"
                }), 400
        
        # Get or create config
        config = UserModelPipeline.query.filter_by(user_id=user_id).first()
        
        if not config:
            config = UserModelPipeline(user_id=user_id)
        
        config.main_model = main_model
        config.model_type_preference = model_type_preference
        config.step_models = step_models
        # Steps of the other kind than the main model are not kept - the
        # main (chat-bar) model decides whether the pipeline runs locally
        # or on a cloud API.
        _normalize_config(config)

        db.session.add(config)
        db.session.commit()

        return jsonify({
            'status': 'success',
            'message': 'Model pipeline configuration saved',
            'config': config.to_dict()
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@bp.route('/user/model-pipeline/main-model', methods=['PUT'])
@jwt_required()
def set_main_model():
    """
    Set only the main model - called when the model is changed in the chat
    bar, so Settings > Model Selection always shows what the chat uses.

    Request body: { "main_model": "api://gpt-4o" }

    Per-step overrides are dropped - so those steps follow the new main
    model - when they merely repeat the previous or new main model, or when they
    are of the other kind (local vs. API) than the new main model: picking
    GPT moves every Llama step onto GPT, and picking Llama moves every GPT
    step onto Llama. Overrides of the same kind (e.g. GPT-4o-mini for one
    step under GPT-4o) are kept.
    """
    user_id = _get_user_id()
    try:
        main_model = str((request.get_json() or {}).get('main_model') or '').strip()
        if not _is_known_model(user_id, main_model):
            return jsonify({'status': 'error', 'message': f"Unknown model '{main_model}'"}), 400

        config = UserModelPipeline.query.filter_by(user_id=user_id).first()
        if not config:
            config = UserModelPipeline(user_id=user_id, step_models={})

        previous = _bare(config.main_model)
        step_models = config.step_models if isinstance(config.step_models, dict) else {}
        config.step_models = {
            step: model for step, model in same_kind_step_models(step_models, main_model).items()
            if _bare(model) != previous
        }
        config.main_model = main_model
        # Every remaining step is now the same kind as the main model.
        config.model_type_preference = _kind(main_model)

        db.session.add(config)
        db.session.commit()
        return jsonify({'status': 'success', 'config': config.to_dict()}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@bp.route('/user/model-pipeline/auto-fill', methods=['POST'])
def auto_fill_pipeline():
    """
    Auto-fill entire pipeline with recommendations based on main model or preset type
    
    Request body:
    {
        "action": "use_main_model" | "use_preset",
        "main_model": "llama2:7b",  # Required if action is use_main_model
        "preset_type": "oss"         # Required if action is use_preset (oss/api)
    }
    """
    user_id = _get_user_id()
    try:
        data = request.get_json() or {}
        action = data.get('action', 'use_preset').lower()
        
        step_models = {}
        main_model = None
        model_type_preference = 'oss'
        
        if action == 'use_main_model':
            # Fill all steps with the same main model
            main_model = data.get('main_model')
            if not main_model or not model_exists(main_model):
                return jsonify({
                    'status': 'error',
                    'message': f"Invalid main model: {main_model}"
                }), 400
            
            step_models = {step: main_model for step in PIPELINE_STEPS}
            
            # Determine preference from model type
            from app.services.model_registry_service import MODELS_REGISTRY
            model_info = MODELS_REGISTRY.get(main_model, {})
            model_type_preference = 'api' if model_info.get('type') == 'api' else 'oss'
        
        elif action == 'use_preset':
            # Use preset recommendations
            preset_type = str(data.get('preset_type', 'api')).lower()
            if preset_type not in PRESET_TYPES:
                return jsonify({
                    'status': 'error',
                    'message': f"Unknown preset '{preset_type}' - use 'oss' or 'api'."
                }), 400
            
            step_models = get_recommendations_for_preset(preset_type)
            model_type_preference = preset_type
        
        # Get or create config
        config = UserModelPipeline.query.filter_by(user_id=user_id).first()
        if not config:
            config = UserModelPipeline(user_id=user_id)
        
        config.main_model = main_model
        config.model_type_preference = model_type_preference
        config.step_models = step_models
        
        db.session.add(config)
        db.session.commit()
        
        return jsonify({
            'status': 'success',
            'message': 'Pipeline auto-filled',
            'config': config.to_dict()
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

"""
Model Registry and Recommendations Service
Contains all available models with their metadata and recommendations
"""
from typing import Dict, List, Optional

from app.services.openai_models import is_openai_configured, openai_mini_model, openai_model

# Complete Model Registry with metadata
MODELS_REGISTRY = {
    # ============ OPEN SOURCE MODELS ============
    # Llama 2 7B is the only open-source model shipped/installed by default.
    "llama2:7b": {
        "name": "llama2:7b",
        "type": "open_source",
        "provider": "ollama",
        "display_name": "Llama 2 7B",
        "overall_score": 0.88,
        "speed": 1.5,           # seconds per query
        "memory": 3.8,          # GB
        "quality": 0.91,        # accuracy score 0-1
        "cost_per_query": 0.0,  # $/query
        "best_for": {
            "Query Sense": 1,
            "Query Simplifier": 1,
            "Query Validator": 1,
            "SQL Generator": 1,
            "Query Formatter": 1,
            "Data Insight Generator": 1,
            "Data Visualizer": 1,
            "Error Diagnosis": 1
        }
    },

    # ============ API-BASED MODELS - Anthropic ============
    "claude-3-5-sonnet": {
        "name": "claude-3-5-sonnet",
        "type": "api",
        "provider": "anthropic",
        "display_name": "Claude 3.5 Sonnet",
        "overall_score": 0.94,
        "speed": 0.8,
        "memory": 0.0,
        "quality": 0.96,
        "cost_per_query": 0.015,  # Average
        "best_for": {
            "Query Simplifier": 1,
            "Data Insight Generator": 1,
            "Error Diagnosis": 1
        }
    },
    
    "claude-3-5-haiku": {
        "name": "claude-3-5-haiku",
        "type": "api",
        "provider": "anthropic",
        "display_name": "Claude 3.5 Haiku",
        "overall_score": 0.91,
        "speed": 0.3,
        "memory": 0.0,
        "quality": 0.90,
        "cost_per_query": 0.003,
        "best_for": {
            "Query Simplifier": 2,
            "Query Validator": 2
        }
    }
}


def _openai_registry_entries() -> Dict[str, Dict]:
    """Registry entries for the GPT models set in .env - none when unset."""
    if not is_openai_configured():
        return {}
    main, mini = openai_model(), openai_mini_model()
    entries = {
        mini: {
            "name": mini,
            "type": "api",
            "provider": "openai",
            "display_name": mini,
            "overall_score": 0.92,
            "speed": 0.2,
            "memory": 0.0,
            "quality": 0.92,
            "cost_per_query": 0.0008,
            "best_for": {
                "Query Sense": 1,
                "Query Formatter": 2,
                "Data Visualizer": 2
            }
        }
    }
    # Same model for both: the main model's entry is the one kept.
    entries[main] = {
        "name": main,
        "type": "api",
        "provider": "openai",
        "display_name": main,
        "overall_score": 0.95,
        "speed": 0.7,
        "memory": 0.0,
        "quality": 0.95,
        "cost_per_query": 0.015,  # Average
        "best_for": {
            "SQL Generator": 1,
            "Query Validator": 1,
            "Query Formatter": 1,
            "Error Diagnosis": 2
        }
    }
    return entries


MODELS_REGISTRY.update(_openai_registry_entries())

# The GPT models presets recommend. None when no GPT model is set in .env;
# those steps are then left out and follow the main model.
_GPT_MAIN = openai_model() if is_openai_configured() else None
_GPT_MINI = openai_mini_model() if is_openai_configured() else None

# Pipeline steps configuration
PIPELINE_STEPS = [
    "Query Sense",
    "Query Simplifier",
    "Query Validator",
    "SQL Generator",
    "Query Formatter",
    "Data Insight Generator",
    "Data Visualizer",
    "Error Diagnosis"
]

# Recommendation presets
PRESET_RECOMMENDATIONS = {
    "oss": {
        "Query Sense": "llama2:7b",
        "Query Simplifier": "llama2:7b",
        "Query Validator": "llama2:7b",
        "SQL Generator": "llama2:7b",
        "Query Formatter": "llama2:7b",
        "Data Insight Generator": "llama2:7b",
        "Data Visualizer": "llama2:7b",
        "Error Diagnosis": "llama2:7b"
    },
    "api": {
        "Query Sense": _GPT_MINI,
        "Query Simplifier": "claude-3-5-sonnet",
        "Query Validator": _GPT_MAIN,
        "SQL Generator": _GPT_MAIN,
        "Query Formatter": _GPT_MINI,
        "Data Insight Generator": "claude-3-5-sonnet",
        "Data Visualizer": _GPT_MINI,
        "Error Diagnosis": "claude-3-5-sonnet"
    },
    "hybrid": {  # Balanced option
        "Query Sense": "llama2:7b",
        "Query Simplifier": "claude-3-5-haiku",
        "Query Validator": "llama2:7b",
        "SQL Generator": _GPT_MAIN,
        "Query Formatter": "llama2:7b",
        "Data Insight Generator": "claude-3-5-sonnet",
        "Data Visualizer": "llama2:7b",
        "Error Diagnosis": "claude-3-5-sonnet"
    }
}


def get_all_models_sorted() -> List[Dict]:
    """
    Get all models sorted by overall score (best to least)
    """
    models = list(MODELS_REGISTRY.values())
    models.sort(key=lambda x: x['overall_score'], reverse=True)
    return models


def get_models_by_type(model_type: str) -> List[Dict]:
    """
    Get models filtered by type (oss or api)
    Returns sorted by overall_score
    """
    models = [m for m in MODELS_REGISTRY.values() if m['type'] == model_type]
    models.sort(key=lambda x: x['overall_score'], reverse=True)
    return models


def get_recommendations_for_preset(preset_type: str) -> Dict[str, str]:
    """
    Get model recommendations for a preset type (oss, api, or hybrid)
    Returns dict: {step_name -> recommended_model_name}
    """
    preset = PRESET_RECOMMENDATIONS.get(preset_type, PRESET_RECOMMENDATIONS['hybrid'])
    return {step: model for step, model in preset.items() if model}


def get_best_model_for_step(step_name: str, model_type: str) -> Optional[str]:
    """
    Get the best recommended model for a specific step and type
    """
    models = get_models_by_type(model_type)
    
    for model in models:
        if step_name in model.get('best_for', {}):
            return model['name']
    
    # Fallback to any model if no specific recommendation
    return models[0]['name'] if models else None


def get_model_info(model_name: str) -> Optional[Dict]:
    """Get metadata for a specific model"""
    return MODELS_REGISTRY.get(model_name)


def model_exists(model_name: str) -> bool:
    """Check if model exists in registry"""
    return model_name in MODELS_REGISTRY

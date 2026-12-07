"""
Connection form definitions for each provider - the admin page builds its
Providers tab from these, and the API uses them to split what is saved in
plain config from what is encrypted (secret fields) and to fill defaults.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

PROVIDER_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "aws_bedrock": {
        "label": "AWS Bedrock Guardrails",
        "help": "Create a guardrail in the AWS console (Bedrock > Guardrails) with the policies you want, "
                "then enter its ID and version. Uses the standalone ApplyGuardrail API, so it works with any model. "
                "Requires boto3 on the server.",
        "capabilities": ["pii", "profanity", "toxicity", "injection", "topics", "grounding"],
        "data_location": "Text is sent to AWS in the region below.",
        "fields": [
            {"key": "region", "label": "Region", "type": "text", "default": "ap-south-1", "required": True},
            {"key": "auth", "label": "Authentication", "type": "select", "default": "iam_role",
             "options": [["iam_role", "IAM role / instance profile"], ["access_key", "Access key + secret"]]},
            {"key": "access_key_id", "label": "Access key ID", "type": "password", "secret": True,
             "show_if": {"auth": "access_key"}},
            {"key": "secret_access_key", "label": "Secret access key", "type": "password", "secret": True,
             "show_if": {"auth": "access_key"}},
            {"key": "session_token", "label": "Session token (optional)", "type": "password", "secret": True,
             "show_if": {"auth": "access_key"}},
            {"key": "guardrail_id", "label": "Guardrail ID", "type": "text", "required": True},
            {"key": "guardrail_version", "label": "Guardrail version", "type": "text", "default": "DRAFT"},
        ],
    },
    "azure_content_safety": {
        "label": "Azure AI Content Safety",
        "help": "Endpoint and key from your Content Safety resource (Azure portal > Keys and Endpoint). "
                "Groundedness detection is a preview feature available in selected regions.",
        "capabilities": ["toxicity", "profanity", "injection", "grounding", "protected_material"],
        "data_location": "Text is sent to the Azure region of your Content Safety resource.",
        "fields": [
            {"key": "endpoint", "label": "Endpoint", "type": "text", "required": True,
             "placeholder": "https://<resource>.cognitiveservices.azure.com"},
            {"key": "auth", "label": "Authentication", "type": "select", "default": "key",
             "options": [["key", "API key"], ["entra", "Microsoft Entra ID (managed identity)"]]},
            {"key": "api_key", "label": "API key", "type": "password", "secret": True, "show_if": {"auth": "key"}},
            {"key": "blocklists", "label": "Blocklist names (comma separated)", "type": "list"},
            {"key": "domain", "label": "Groundedness domain", "type": "select", "default": "Generic",
             "options": [["Generic", "Generic"], ["Medical", "Medical"]]},
            {"key": "api_version", "label": "API version", "type": "text", "default": "2024-09-01"},
            {"key": "groundedness_api_version", "label": "Groundedness API version", "type": "text",
             "default": "2024-09-15-preview"},
        ],
    },
    "azure_language": {
        "label": "Azure AI Language (PII)",
        "help": "Endpoint and key from your Language resource. Recognises names, addresses and Indian IDs.",
        "capabilities": ["pii"],
        "data_location": "Text is sent to the Azure region of your Language resource.",
        "fields": [
            {"key": "endpoint", "label": "Endpoint", "type": "text", "required": True,
             "placeholder": "https://<resource>.cognitiveservices.azure.com"},
            {"key": "api_key", "label": "API key", "type": "password", "secret": True, "required": True},
            {"key": "language", "label": "Language code", "type": "text", "default": "en"},
            {"key": "categories", "label": "PII categories (optional, comma separated)", "type": "list"},
            {"key": "api_version", "label": "API version", "type": "text", "default": "2023-04-01"},
        ],
    },
    "gcp_model_armor": {
        "label": "GCP Model Armor",
        "help": "Create a Model Armor template in the Google Cloud console, then enter its project, location "
                "and template ID. Leave the service-account JSON empty to use the server's default credentials. "
                "Requires google-auth on the server.",
        "capabilities": ["toxicity", "injection", "malicious_url", "pii"],
        "data_location": "Text is sent to Google Cloud in the location below.",
        "fields": [
            {"key": "project_id", "label": "Project ID", "type": "text", "required": True},
            {"key": "location", "label": "Location", "type": "text", "default": "asia-south1", "required": True},
            {"key": "template_id", "label": "Template ID", "type": "text", "required": True},
            {"key": "service_account_json", "label": "Service-account JSON", "type": "textarea", "secret": True},
        ],
    },
    "gcp_sdp": {
        "label": "GCP Sensitive Data Protection",
        "help": "Cloud DLP content inspection. Leave info types empty for Aadhaar, PAN, GSTIN, email, phone, "
                "card, IBAN, passport, names, addresses and date of birth.",
        "capabilities": ["pii"],
        "data_location": "Text is sent to Google Cloud in the location below.",
        "fields": [
            {"key": "project_id", "label": "Project ID", "type": "text", "required": True},
            {"key": "location", "label": "Location", "type": "text", "default": "global"},
            {"key": "info_types", "label": "Info types (optional, comma separated)", "type": "list"},
            {"key": "min_likelihood", "label": "Minimum likelihood", "type": "select", "default": "POSSIBLE",
             "options": [["VERY_UNLIKELY", "Very unlikely"], ["UNLIKELY", "Unlikely"], ["POSSIBLE", "Possible"],
                         ["LIKELY", "Likely"], ["VERY_LIKELY", "Very likely"]]},
            {"key": "service_account_json", "label": "Service-account JSON", "type": "textarea", "secret": True},
        ],
    },
    "openai_moderation": {
        "label": "OpenAI Moderation",
        "help": "Free toxicity screening. Leave the key empty to use the server's OPENAI_API_KEY.",
        "capabilities": ["toxicity"],
        "data_location": "Text is sent to OpenAI.",
        "fields": [
            {"key": "api_key", "label": "API key (optional)", "type": "password", "secret": True},
            {"key": "model", "label": "Model", "type": "text", "default": "omni-moderation-latest"},
            {"key": "base_url", "label": "Base URL", "type": "text", "default": "https://api.openai.com/v1"},
        ],
    },
    "llama_guard": {
        "label": "Llama Guard (Ollama)",
        "help": "Runs on your own Ollama server - nothing leaves your environment. Pull the model first: "
                "ollama pull llama-guard3",
        "capabilities": ["toxicity"],
        "data_location": "Text stays on your Ollama server.",
        "fields": [
            {"key": "url", "label": "Ollama URL", "type": "text", "default": "http://ollama:11434"},
            {"key": "model", "label": "Model", "type": "text", "default": "llama-guard3"},
        ],
    },
}


def split_fields(provider_type: str, values: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(config, secrets) from submitted form values; unknown keys dropped,
    list fields normalised, defaults filled for config fields."""
    schema = PROVIDER_SCHEMAS[provider_type]
    config, secrets = {}, {}
    for field in schema["fields"]:
        key = field["key"]
        value = values.get(key)
        if field.get("secret"):
            if isinstance(value, str) and value.strip():
                secrets[key] = value.strip()
            continue
        if field["type"] == "list":
            if isinstance(value, str):
                value = [v.strip() for v in value.split(",")]
            value = [str(v).strip() for v in (value or []) if str(v).strip()][:50]
        elif field["type"] == "select":
            allowed = [o[0] for o in field["options"]]
            value = value if value in allowed else field.get("default", allowed[0])
        else:
            value = str(value).strip()[:500] if value is not None else ""
            if not value:
                value = field.get("default", "")
        config[key] = value
    return config, secrets


def secret_keys(provider_type: str) -> List[str]:
    return [f["key"] for f in PROVIDER_SCHEMAS[provider_type]["fields"] if f.get("secret")]

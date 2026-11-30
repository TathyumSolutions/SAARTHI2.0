"""
Guardrails & Governance.

Wraps the answer pipeline (RouterService.get_smart_response) with
admin-configurable checks for hallucination, PII, foul language, prompt
safety and topic scope - see pipeline.run_guarded. The checks are run by
the built-in engines in detectors/ and evaluators/, or by cloud guardrail
services configured under providers/ (AWS Bedrock Guardrails, Azure AI
Content Safety / Language, GCP Model Armor / Sensitive Data Protection,
OpenAI Moderation, Llama Guard on Ollama).

Kept import-light on purpose: llm_call_logger imports guardrails.context,
so nothing here may import the router or the Flask app at module level.
"""

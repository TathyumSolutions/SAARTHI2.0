"""Operational rules: latency, tokens and cost per stage or end to end; the
expected model ran; no fallback; retry count."""
from __future__ import annotations

from . import as_list, as_text, rule


def _limit(value, limit, unit):
    v = float(value or 0)
    ok = v <= float(limit)
    return (1.0 if ok else 0.0), f"{v:g} {unit} (limit {float(limit):g})", ([] if ok else [f"{v:g} {unit} over {float(limit):g}"])


@rule("ops.latency", label="Latency under limit", category="operational",
      inputs=[{"name": "duration_ms", "label": "Duration (ms)", "required": True}],
      params=[{"key": "max_ms", "label": "Limit (ms)", "type": "number", "default": 30000}],
      description="Stage or end-to-end time within the limit.")
def latency(inp, params):
    return _limit(inp["duration_ms"], params.get("max_ms", 30000), "ms")


@rule("ops.tokens", label="Tokens under limit", category="operational",
      inputs=[{"name": "tokens", "label": "Tokens", "required": True}],
      params=[{"key": "max_tokens", "label": "Limit", "type": "number", "default": 20000}],
      description="Tokens used within the limit.")
def tokens(inp, params):
    return _limit(inp["tokens"], params.get("max_tokens", 20000), "tokens")


@rule("ops.cost", label="Cost under limit", category="operational",
      inputs=[{"name": "cost_usd", "label": "Cost (USD)", "required": True}],
      params=[{"key": "max_usd", "label": "Limit (USD)", "type": "number", "default": 0.05}],
      description="LLM cost within the limit.")
def cost(inp, params):
    return _limit(round(float(inp["cost_usd"] or 0), 6), params.get("max_usd", 0.05), "USD")


@rule("ops.model_ran", label="Expected model ran", category="operational",
      inputs=[{"name": "models", "label": "Models used", "required": True}],
      params=[{"key": "model", "label": "Expected model (part of the name)", "type": "text", "default": ""}],
      description="The expected model served at least one call (e.g. no silent switch to another model).")
def model_ran(inp, params):
    want = (params.get("model") or "").strip().lower()
    models = [as_text(m) for m in as_list(inp["models"])]
    if not want:
        return 1.0, "no model set", []
    ok = any(want in m.lower() for m in models)
    return (1.0 if ok else 0.0), f"models: {', '.join(models) or 'none'}", ([] if ok else [f"{want} did not run"])


@rule("ops.no_fallback", label="No fallback", category="operational",
      inputs=[{"name": "fallbacks", "label": "Fallback calls", "required": False}],
      description="No step fell back to another model (local-model failures retried on a cloud model).")
def no_fallback(inp, params):
    fallbacks = [as_text(f) for f in as_list(inp.get("fallbacks"))]
    return (0.0 if fallbacks else 1.0), (f"{len(fallbacks)} fallback(s)" if fallbacks else "no fallback"), \
        [f"fallback: {f}" for f in fallbacks]


@rule("ops.retries", label="Retry count", category="operational",
      inputs=[{"name": "retries", "label": "Retries", "required": True}],
      params=[{"key": "max", "label": "Most retries allowed", "type": "number", "default": 0}],
      description="SQL generation retries within the limit.")
def retries(inp, params):
    return _limit(inp["retries"] or 0, params.get("max", 0), "retries")

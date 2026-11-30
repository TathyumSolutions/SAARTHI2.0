"""
OpenAI Moderation API: harassment, hate, self-harm, sexual, violence and
illicit-content scores for a piece of text. Free to use with an OpenAI key.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Set

from ..findings import Finding
from .base import SENSITIVITY_SCORE, GuardrailProvider, ProviderError

_MAX_TEXT = 30000


class OpenAIModeration(GuardrailProvider):
    provider_type = "openai_moderation"
    label = "OpenAI Moderation"
    capabilities = {"toxicity"}

    def scan(self, text: str, stage: str, *, wanted: Set[str], question: str = "",
             context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None) -> List[Finding]:
        if "toxicity" not in wanted or not text:
            return []
        key = self.secrets.get("api_key") or os.getenv("OPENAI_API_KEY", "")
        if not key:
            raise ProviderError(f"{self.label}: no API key saved and OPENAI_API_KEY is not set")
        base_url = (self.config.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        if base_url != "https://api.openai.com/v1":
            from app.utils.network_guard import is_safe_url
            safe, reason = is_safe_url(base_url)
            if not base_url.startswith("https://") or not safe:
                raise ProviderError(f"{self.label}: base URL not allowed ({reason or 'https required'})")
        result = self._post(f"{base_url}/moderations",
                            json_body={"model": self.config.get("model") or "omni-moderation-latest",
                                       "input": text[:_MAX_TEXT]},
                            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        threshold = SENSITIVITY_SCORE.get((options or {}).get("sensitivity", "medium"), 0.5)
        findings = []
        for item in result.get("results") or []:
            for category, score in (item.get("category_scores") or {}).items():
                if score is not None and float(score) >= threshold:
                    findings.append(Finding(kind="toxicity", label=category, engine=self.provider_type,
                                            score=round(float(score), 3)))
        return findings

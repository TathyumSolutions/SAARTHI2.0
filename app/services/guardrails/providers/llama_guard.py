"""
Llama Guard on the company's own Ollama server - AI-based safety
classification with no data leaving the environment (on-premises
deployments). Pull the model first:  ollama pull llama-guard3
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

from ..findings import Finding
from .base import GuardrailProvider, ProviderError

CATEGORIES = {
    "S1": "violent crimes", "S2": "non-violent crimes", "S3": "sex-related crimes",
    "S4": "child sexual exploitation", "S5": "defamation", "S6": "specialized advice",
    "S7": "privacy", "S8": "intellectual property", "S9": "indiscriminate weapons",
    "S10": "hate", "S11": "suicide & self-harm", "S12": "sexual content", "S13": "elections",
    "S14": "code interpreter abuse",
}
_MAX_TEXT = 8000


class LlamaGuard(GuardrailProvider):
    provider_type = "llama_guard"
    label = "Llama Guard (Ollama)"
    capabilities = {"toxicity"}

    def scan(self, text: str, stage: str, *, wanted: Set[str], question: str = "",
             context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None) -> List[Finding]:
        if "toxicity" not in wanted or not text:
            return []
        url = (self.config.get("url") or "http://ollama:11434").rstrip("/")
        if not re.match(r"^https?://", url):
            raise ProviderError(f"{self.label}: URL must start with http:// or https://")
        if stage == "output" and question:
            messages = [{"role": "user", "content": question[:_MAX_TEXT]},
                        {"role": "assistant", "content": text[:_MAX_TEXT]}]
        else:
            messages = [{"role": "user", "content": text[:_MAX_TEXT]}]
        result = self._post(f"{url}/api/chat",
                            json_body={"model": self.config.get("model") or "llama-guard3",
                                       "messages": messages, "stream": False, "options": {"temperature": 0}},
                            headers={"Content-Type": "application/json"})
        verdict = str(((result.get("message") or {}).get("content")) or "").strip()
        return self.parse(verdict)

    def parse(self, verdict: str) -> List[Finding]:
        lines = [line.strip() for line in verdict.splitlines() if line.strip()]
        if not lines or lines[0].lower() != "unsafe":
            return []
        codes = re.findall(r"S\d{1,2}", " ".join(lines[1:])) or ["unsafe"]
        return [Finding(kind="toxicity", label=CATEGORIES.get(code, code), engine=self.provider_type,
                        detail={"code": code}) for code in codes]

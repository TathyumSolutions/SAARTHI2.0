"""
Azure AI Language - PII entity recognition (REST). Recognises names,
addresses, contact details and many country-specific IDs, including
Indian Aadhaar, PAN, passport and driving licence numbers.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from ..findings import Finding
from .base import GuardrailProvider, ProviderError, map_pii_label

_MAX_TEXT = 5000


class AzureLanguagePii(GuardrailProvider):
    provider_type = "azure_language"
    label = "Azure AI Language (PII)"
    capabilities = {"pii"}

    def scan(self, text: str, stage: str, *, wanted: Set[str], question: str = "",
             context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None) -> List[Finding]:
        if "pii" not in wanted or not text:
            return []
        self._require("endpoint")
        self._require("api_key", secret=True)
        from app.utils.network_guard import is_safe_url
        endpoint = self.config["endpoint"].rstrip("/")
        if not endpoint.startswith("https://"):
            raise ProviderError(f"{self.label}: endpoint must start with https://")
        safe, reason = is_safe_url(endpoint)
        if not safe:
            raise ProviderError(f"{self.label}: endpoint not allowed ({reason})")

        findings: List[Finding] = []
        # The service caps one document's length - long text is scanned in
        # windows and offsets shifted back to positions in the full text.
        for offset in range(0, min(len(text), _MAX_TEXT * 4), _MAX_TEXT):
            chunk = text[offset:offset + _MAX_TEXT]
            parameters: Dict[str, Any] = {"modelVersion": "latest", "stringIndexType": "UnicodeCodePoint"}
            categories = [c for c in (self.config.get("categories") or []) if c]
            if categories:
                parameters["piiCategories"] = categories
            body = {
                "kind": "PiiEntityRecognition",
                "parameters": parameters,
                "analysisInput": {"documents": [{"id": "1", "language": self.config.get("language") or "en",
                                                 "text": chunk}]},
            }
            result = self._post(f"{endpoint}/language/:analyze-text", json_body=body,
                                headers={"Ocp-Apim-Subscription-Key": self.secrets["api_key"],
                                         "Content-Type": "application/json"},
                                params={"api-version": self.config.get("api_version") or "2023-04-01"})
            documents = ((result.get("results") or {}).get("documents")) or []
            for entity in (documents[0].get("entities") if documents else []) or []:
                start = offset + int(entity.get("offset", 0))
                end = start + int(entity.get("length", 0))
                findings.append(Finding(kind="pii", label=map_pii_label(entity.get("category")),
                                        engine=self.provider_type, score=entity.get("confidenceScore"),
                                        start=start, end=end, match=text[start:end],
                                        detail={"azure_category": entity.get("category")}))
        return findings

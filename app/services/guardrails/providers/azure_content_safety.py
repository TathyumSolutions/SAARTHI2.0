"""
Azure AI Content Safety (REST): harmful-content analysis (hate, self-harm,
sexual, violence with severity levels), custom blocklists, Prompt Shields
(attacks in the user prompt and in documents), groundedness detection,
and protected-material detection.

Auth: resource key, or Microsoft Entra ID (managed identity / service
principal via azure-identity - pip install azure-identity).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from ..findings import Finding
from .base import SENSITIVITY_SEVERITY, GuardrailProvider, ProviderError, spans_for

_MAX_TEXT = 10000
_MAX_DOCS_CHARS = 50000


class AzureContentSafety(GuardrailProvider):
    provider_type = "azure_content_safety"
    label = "Azure AI Content Safety"
    capabilities = {"toxicity", "profanity", "injection", "grounding", "protected_material"}

    def _base(self) -> str:
        self._require("endpoint")
        from app.utils.network_guard import is_safe_url
        endpoint = self.config["endpoint"].rstrip("/")
        if not endpoint.startswith("https://"):
            raise ProviderError(f"{self.label}: endpoint must start with https://")
        safe, reason = is_safe_url(endpoint)
        if not safe:
            raise ProviderError(f"{self.label}: endpoint not allowed ({reason})")
        return endpoint

    def _headers(self) -> Dict[str, str]:
        if self.config.get("auth") == "entra":
            try:
                from azure.identity import DefaultAzureCredential
            except ImportError as e:
                raise ProviderError("Entra ID auth needs the azure-identity package (pip install azure-identity).") from e
            token = DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").token
            return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        self._require("api_key", secret=True)
        return {"Ocp-Apim-Subscription-Key": self.secrets["api_key"], "Content-Type": "application/json"}

    def _call(self, operation: str, body: Dict[str, Any], api_version: str) -> Dict[str, Any]:
        return self._post(f"{self._base()}/contentsafety/text:{operation}", json_body=body,
                          headers=self._headers(), params={"api-version": api_version})

    def scan(self, text: str, stage: str, *, wanted: Set[str], question: str = "",
             context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None) -> List[Finding]:
        options = options or {}
        api_version = self.config.get("api_version") or "2024-09-01"
        findings: List[Finding] = []
        text = text[:_MAX_TEXT]

        if wanted & {"toxicity", "profanity"}:
            blocklists = [b for b in (self.config.get("blocklists") or []) if b] if "profanity" in wanted else []
            body: Dict[str, Any] = {"text": text, "outputType": "FourSeverityLevels"}
            if blocklists:
                body.update({"blocklistNames": blocklists, "haltOnBlocklistHit": False})
            result = self._call("analyze", body, api_version)
            if "toxicity" in wanted:
                threshold = SENSITIVITY_SEVERITY.get(options.get("sensitivity", "medium"), 4)
                for item in result.get("categoriesAnalysis") or []:
                    severity = int(item.get("severity") or 0)
                    if severity >= threshold:
                        findings.append(Finding(kind="toxicity", label=str(item.get("category", "")).lower(),
                                                engine=self.provider_type, score=severity / 7.0,
                                                detail={"severity": severity}))
            for match in result.get("blocklistsMatch") or []:
                findings.extend(spans_for(text, "profanity", "profanity", match.get("blocklistItemText", ""),
                                          self.provider_type, detail={"blocklist": match.get("blocklistName")}))

        if "injection" in wanted:
            body = {"userPrompt": (question if stage == "output" else text)[:_MAX_TEXT] or text}
            documents = [c[:_MAX_TEXT] for c in (context or []) if c][:5] if stage == "output" else []
            body["documents"] = documents
            result = self._call("shieldPrompt", body, api_version)
            if (result.get("userPromptAnalysis") or {}).get("attackDetected"):
                findings.append(Finding(kind="injection", label="user prompt attack", engine=self.provider_type))
            for i, doc in enumerate(result.get("documentsAnalysis") or []):
                if doc.get("attackDetected"):
                    findings.append(Finding(kind="injection", label="document attack", engine=self.provider_type,
                                            detail={"document": i}))

        if "grounding" in wanted and stage == "output" and context:
            sources, total = [], 0
            for chunk in context:
                if not chunk or total >= _MAX_DOCS_CHARS:
                    continue
                sources.append(chunk[:_MAX_DOCS_CHARS - total])
                total += len(sources[-1])
            body = {"domain": self.config.get("domain") or "Generic", "task": "QnA",
                    "qna": {"query": question[:7500] or "Summarise the data"}, "text": text[:7500],
                    "groundingSources": sources, "reasoning": False}
            result = self._call("detectGroundedness", body,
                                self.config.get("groundedness_api_version") or "2024-09-15-preview")
            percentage = float(result.get("ungroundedPercentage") or 0.0)
            findings.append(Finding(kind="grounding", label="grounding", engine=self.provider_type,
                                    detail={"faithfulness": round((1 - percentage) * 100, 1), "relevance": None,
                                            "ungrounded": [d.get("text") for d in result.get("ungroundedDetails") or []][:5]}))

        if "protected_material" in wanted and stage == "output":
            result = self._call("detectProtectedMaterial", {"text": text}, api_version)
            if (result.get("protectedMaterialAnalysis") or {}).get("detected"):
                findings.append(Finding(kind="protected_material", label="protected material",
                                        engine=self.provider_type))
        return findings

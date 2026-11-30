"""
GCP Model Armor (REST): screens prompts and responses against a template
created in the Google Cloud console - responsible-AI filters (hate,
harassment, sexually explicit, dangerous), prompt injection & jailbreak
detection, malicious URL detection, CSAM, and Sensitive Data Protection
(PII) inspection.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from ..findings import Finding
from .base import CONFIDENCE_RANK, SENSITIVITY_CONFIDENCE, GuardrailProvider, map_pii_label
from .gcp_auth import access_token

_MAX_TEXT = 20000


class GcpModelArmor(GuardrailProvider):
    provider_type = "gcp_model_armor"
    label = "GCP Model Armor"
    capabilities = {"toxicity", "injection", "malicious_url", "pii"}

    def scan(self, text: str, stage: str, *, wanted: Set[str], question: str = "",
             context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None) -> List[Finding]:
        self._require("project_id", "location", "template_id")
        project, location, template = (self.config["project_id"], self.config["location"],
                                       self.config["template_id"])
        base = (f"https://modelarmor.{location}.rep.googleapis.com/v1/projects/{project}"
                f"/locations/{location}/templates/{template}")
        if stage == "output":
            url, body = f"{base}:sanitizeModelResponse", {"modelResponseData": {"text": text[:_MAX_TEXT]}}
            if question:
                body["userPrompt"] = question[:_MAX_TEXT]
        else:
            url, body = f"{base}:sanitizeUserPrompt", {"userPromptData": {"text": text[:_MAX_TEXT]}}
        token = access_token(self.secrets.get("service_account_json", ""))
        result = self._post(url, json_body=body, headers={"Authorization": f"Bearer {token}",
                                                           "Content-Type": "application/json"})
        return self.parse(result, text, wanted, options or {})

    def parse(self, result: Dict[str, Any], text: str, wanted: Set[str], options: Dict[str, Any]) -> List[Finding]:
        min_rank = CONFIDENCE_RANK[SENSITIVITY_CONFIDENCE.get(options.get("sensitivity", "medium"), "MEDIUM")]
        filters = ((result.get("sanitizationResult") or {}).get("filterResults")) or {}
        findings: List[Finding] = []
        for entry in filters.values():
            if not isinstance(entry, dict):
                continue
            rai = entry.get("raiFilterResult")
            if rai and "toxicity" in wanted:
                for name, r in (rai.get("raiFilterTypeResults") or {}).items():
                    level = CONFIDENCE_RANK.get(str(r.get("confidenceLevel", "")).upper(), 3)
                    if r.get("matchState") == "MATCH_FOUND" and level >= min_rank:
                        findings.append(Finding(kind="toxicity", label=name, engine=self.provider_type,
                                                detail={"confidence": r.get("confidenceLevel")}))
            csam = entry.get("csamFilterFilterResult") or entry.get("csamFilterResult")
            if csam and "toxicity" in wanted and csam.get("matchState") == "MATCH_FOUND":
                findings.append(Finding(kind="toxicity", label="csam", engine=self.provider_type))
            pij = entry.get("piAndJailbreakFilterResult")
            if pij and "injection" in wanted and pij.get("matchState") == "MATCH_FOUND":
                findings.append(Finding(kind="injection", label="prompt injection / jailbreak",
                                        engine=self.provider_type, detail={"confidence": pij.get("confidenceLevel")}))
            uri = entry.get("maliciousUriFilterResult")
            if uri and "malicious_url" in wanted and uri.get("matchState") == "MATCH_FOUND":
                items = uri.get("maliciousUriMatchedItems") or [{}]
                for item in items:
                    findings.append(Finding(kind="malicious_url", label="malicious url", engine=self.provider_type,
                                            match=item.get("uri")))
            sdp = entry.get("sdpFilterResult")
            if sdp and "pii" in wanted:
                inspect = sdp.get("inspectResult") or {}
                for f in inspect.get("findings") or []:
                    span = ((f.get("location") or {}).get("codepointRange")) or {}
                    start, end = span.get("start"), span.get("end")
                    start = int(start) if start is not None else None
                    end = int(end) if end is not None else None
                    findings.append(Finding(kind="pii", label=map_pii_label(f.get("infoType")),
                                            engine=self.provider_type, start=start, end=end,
                                            match=text[start:end] if start is not None and end else None,
                                            detail={"info_type": f.get("infoType")}))
        return findings

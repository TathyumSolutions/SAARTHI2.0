"""
GCP Sensitive Data Protection (Cloud DLP) content inspection (REST):
150+ built-in info types, including INDIA_AADHAAR_INDIVIDUAL,
INDIA_PAN_INDIVIDUAL and INDIA_GST_INDIVIDUAL.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from ..findings import Finding
from .base import GuardrailProvider, map_pii_label
from .gcp_auth import access_token

DEFAULT_INFO_TYPES = [
    "INDIA_AADHAAR_INDIVIDUAL", "INDIA_PAN_INDIVIDUAL", "INDIA_GST_INDIVIDUAL", "EMAIL_ADDRESS",
    "PHONE_NUMBER", "CREDIT_CARD_NUMBER", "IBAN_CODE", "PASSPORT", "PERSON_NAME", "STREET_ADDRESS",
    "DATE_OF_BIRTH",
]
_MAX_TEXT = 100000


class GcpSensitiveDataProtection(GuardrailProvider):
    provider_type = "gcp_sdp"
    label = "GCP Sensitive Data Protection"
    capabilities = {"pii"}

    def scan(self, text: str, stage: str, *, wanted: Set[str], question: str = "",
             context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None) -> List[Finding]:
        if "pii" not in wanted or not text:
            return []
        self._require("project_id")
        location = self.config.get("location") or "global"
        info_types = [t for t in (self.config.get("info_types") or []) if t] or DEFAULT_INFO_TYPES
        body = {
            "item": {"value": text[:_MAX_TEXT]},
            "inspectConfig": {
                "infoTypes": [{"name": t} for t in info_types],
                "minLikelihood": self.config.get("min_likelihood") or "POSSIBLE",
                "includeQuote": True,
                "limits": {"maxFindingsPerRequest": 500},
            },
        }
        token = access_token(self.secrets.get("service_account_json", ""))
        url = f"https://dlp.googleapis.com/v2/projects/{self.config['project_id']}/locations/{location}/content:inspect"
        result = self._post(url, json_body=body, headers={"Authorization": f"Bearer {token}",
                                                           "Content-Type": "application/json"})
        findings = []
        for f in ((result.get("result") or {}).get("findings")) or []:
            span = ((f.get("location") or {}).get("codepointRange")) or {}
            start = int(span.get("start", 0))
            end = int(span.get("end", 0))
            info_type = (f.get("infoType") or {}).get("name", "")
            findings.append(Finding(kind="pii", label=map_pii_label(info_type), engine=self.provider_type,
                                    start=start, end=end if end > start else None,
                                    match=f.get("quote") or text[start:end],
                                    detail={"info_type": info_type, "likelihood": f.get("likelihood")}))
        return findings

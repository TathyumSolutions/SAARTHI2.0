"""
Common interface for guardrail engines backed by an external service.

Each provider implements `scan()`: given the text being checked and which
kinds of findings are wanted, it calls its service and reports Finding
objects. Kinds:

    pii, profanity, toxicity, injection, topic, grounding,
    protected_material, malicious_url

A provider may answer several kinds from one service call (AWS
ApplyGuardrail, GCP Model Armor) - the registry caches each call so the
same text is not sent twice per request.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set

import requests

from ..findings import Finding

SENSITIVITY_SEVERITY = {"high": 2, "medium": 4, "low": 6}            # Azure severity 0-7
SENSITIVITY_SCORE = {"high": 0.3, "medium": 0.5, "low": 0.8}          # 0..1 probability scores
SENSITIVITY_CONFIDENCE = {"high": "LOW", "medium": "MEDIUM", "low": "HIGH"}
CONFIDENCE_RANK = {"NONE": 0, "LOW": 1, "LOW_AND_ABOVE": 1, "MEDIUM": 2, "MEDIUM_AND_ABOVE": 2, "HIGH": 3}


class ProviderError(RuntimeError):
    """A provider is misconfigured or its service call failed."""


class GuardrailProvider:
    provider_type = ""
    label = ""
    capabilities: Set[str] = set()

    def __init__(self, config: Dict[str, Any], secrets: Dict[str, Any], timeout: float = 2.0):
        self.config = config or {}
        self.secrets = secrets or {}
        self.timeout = timeout

    # -- to implement -----------------------------------------------------
    def scan(self, text: str, stage: str, *, wanted: Set[str], question: str = "",
             context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None) -> List[Finding]:
        raise NotImplementedError

    # -- shared helpers ---------------------------------------------------
    def test_connection(self) -> str:
        findings = self.scan("Hello, this is a Saarthi guardrail connection test.", "input",
                             wanted=set(self.capabilities) - {"grounding"}, question="connection test")
        return f"Connected. {len(findings)} finding(s) on the test text."

    def _require(self, *keys: str, secret: bool = False) -> None:
        source = self.secrets if secret else self.config
        missing = [k for k in keys if not str(source.get(k) or "").strip()]
        if missing:
            raise ProviderError(f"{self.label}: missing {', '.join(missing)}")

    def _post(self, url: str, *, json_body: Dict[str, Any], headers: Dict[str, str],
              params: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        try:
            response = requests.post(url, json=json_body, headers=headers, params=params, timeout=self.timeout)
        except requests.RequestException as e:
            raise ProviderError(f"{self.label}: request failed ({e.__class__.__name__})") from e
        if response.status_code >= 400:
            detail = response.text[:300].replace("\n", " ")
            raise ProviderError(f"{self.label}: HTTP {response.status_code} - {detail}")
        try:
            return response.json()
        except ValueError as e:
            raise ProviderError(f"{self.label}: response was not JSON") from e


def spans_for(text: str, kind: str, label: str, match: str, engine: str,
              score: Optional[float] = None, detail: Optional[Dict[str, Any]] = None) -> List[Finding]:
    """Findings for every occurrence of `match` in `text` (for services that
    report the matched text but not its position). Falls back to one
    span-less finding when the text can't be located."""
    findings = []
    if match:
        for m in re.finditer(re.escape(match), text):
            findings.append(Finding(kind=kind, label=label, engine=engine, score=score,
                                    start=m.start(), end=m.end(), match=m.group(0), detail=detail or {}))
    return findings or [Finding(kind=kind, label=label, engine=engine, score=score, match=match, detail=detail or {})]


def map_pii_label(name: str) -> str:
    """Maps a cloud service's PII entity / info-type name onto PII_TYPES."""
    n = re.sub(r"[^a-z]", "", str(name or "").lower())
    rules = [
        ("aadhaar", ("aadhaar", "aadhar", "uniqueidentification")),
        ("pan", ("permanentaccount", "inpan", "panindividual")),
        ("gstin", ("gst",)),
        ("email", ("email",)),
        ("card", ("creditcard", "debitcard", "carddebitcardnumber", "cardnumber")),
        ("bank_account", ("bankaccount", "iban", "internationalbank", "swift", "ifsc")),
        ("upi", ("upi", "vpa")),
        ("phone", ("phone",)),
        ("passport", ("passport",)),
        ("voter_id", ("voter", "epic")),
        ("driving_licence", ("driver", "driving")),
        ("dob", ("dateofbirth", "birth")),
        ("person_name", ("personname", "person", "name")),
        ("address", ("address", "location")),
    ]
    for label, keys in rules:
        if any(k in n for k in keys):
            return label
    return "other"


def joined(context: Optional[Iterable[str]], limit: int) -> str:
    return "\n\n".join(c for c in (context or []) if c)[:limit]

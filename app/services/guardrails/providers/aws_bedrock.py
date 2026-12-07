"""
AWS Bedrock Guardrails via the standalone ApplyGuardrail API - screens
text from any model (not only Bedrock-hosted ones) against a guardrail
created in the AWS console. What it reports depends on the policies
switched on in that guardrail: content filters (hate, insults, sexual,
violence, misconduct, prompt attack), denied topics, word filters
(managed profanity list + custom words), sensitive-information filters
(PII + regex) and contextual grounding / relevance checks.

Needs boto3 (installed only if this provider is used):  pip install boto3
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from ..findings import Finding
from .base import (CONFIDENCE_RANK, SENSITIVITY_CONFIDENCE, GuardrailProvider, ProviderError,
                   joined, map_pii_label, spans_for)

_MAX_TEXT = 25000


class AwsBedrockGuardrails(GuardrailProvider):
    provider_type = "aws_bedrock"
    label = "AWS Bedrock Guardrails"
    capabilities = {"pii", "profanity", "toxicity", "injection", "topic", "grounding"}

    def _client(self):
        self._require("region", "guardrail_id")
        try:
            import boto3
            from botocore.config import Config
        except ImportError as e:
            raise ProviderError("AWS Bedrock Guardrails needs the boto3 package (pip install boto3).") from e
        kwargs: Dict[str, Any] = {
            "region_name": self.config["region"],
            "config": Config(connect_timeout=self.timeout, read_timeout=self.timeout, retries={"max_attempts": 1}),
        }
        if self.config.get("auth") == "access_key":
            self._require("access_key_id", "secret_access_key", secret=True)
            kwargs["aws_access_key_id"] = self.secrets["access_key_id"]
            kwargs["aws_secret_access_key"] = self.secrets["secret_access_key"]
            if self.secrets.get("session_token"):
                kwargs["aws_session_token"] = self.secrets["session_token"]
        return boto3.client("bedrock-runtime", **kwargs)

    def scan(self, text: str, stage: str, *, wanted: Set[str], question: str = "",
             context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None) -> List[Finding]:
        options = options or {}
        content = []
        grounding_wanted = "grounding" in wanted and stage == "output" and context
        if grounding_wanted:
            content.append({"text": {"text": joined(context, _MAX_TEXT), "qualifiers": ["grounding_source"]}})
            if question:
                content.append({"text": {"text": question[:_MAX_TEXT], "qualifiers": ["query"]}})
            content.append({"text": {"text": text[:_MAX_TEXT], "qualifiers": ["guard_content"]}})
        else:
            content.append({"text": {"text": text[:_MAX_TEXT]}})
        try:
            response = self._client().apply_guardrail(
                guardrailIdentifier=self.config["guardrail_id"],
                guardrailVersion=str(self.config.get("guardrail_version") or "DRAFT"),
                source="OUTPUT" if stage == "output" else "INPUT",
                content=content,
            )
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(f"{self.label}: {e.__class__.__name__}: {str(e)[:200]}") from e
        return self.parse(response, text, wanted, options)

    def parse(self, response: Dict[str, Any], text: str, wanted: Set[str], options: Dict[str, Any]) -> List[Finding]:
        min_rank = CONFIDENCE_RANK[SENSITIVITY_CONFIDENCE.get(options.get("sensitivity", "medium"), "MEDIUM")]
        findings: List[Finding] = []
        for assessment in response.get("assessments") or []:
            for f in (assessment.get("contentPolicy") or {}).get("filters") or []:
                kind = "injection" if f.get("type") == "PROMPT_ATTACK" else "toxicity"
                if kind not in wanted:
                    continue
                confident = CONFIDENCE_RANK.get(str(f.get("confidence", "NONE")).upper(), 0) >= min_rank
                if f.get("action") == "BLOCKED" or confident:
                    findings.append(Finding(kind=kind, label=str(f.get("type", "")).lower(), engine=self.provider_type,
                                            detail={"confidence": f.get("confidence"), "action": f.get("action")}))
            if "topic" in wanted:
                for t in (assessment.get("topicPolicy") or {}).get("topics") or []:
                    if t.get("action") in ("BLOCKED", None) or t.get("detected"):
                        findings.append(Finding(kind="topic", label=t.get("name", "denied topic"),
                                                engine=self.provider_type, detail={"type": "denied"}))
            if "profanity" in wanted:
                words = assessment.get("wordPolicy") or {}
                for w in (words.get("customWords") or []) + (words.get("managedWordLists") or []):
                    findings.extend(spans_for(text, "profanity", "profanity", w.get("match", ""), self.provider_type))
            if "pii" in wanted:
                sensitive = assessment.get("sensitiveInformationPolicy") or {}
                for e in sensitive.get("piiEntities") or []:
                    findings.extend(spans_for(text, "pii", map_pii_label(e.get("type")), e.get("match", ""),
                                              self.provider_type, detail={"aws_type": e.get("type")}))
                for r in sensitive.get("regexes") or []:
                    findings.extend(spans_for(text, "pii", f"custom:{r.get('name', 'regex')}", r.get("match", ""),
                                              self.provider_type))
            if "grounding" in wanted:
                scores = {}
                for g in (assessment.get("contextualGroundingPolicy") or {}).get("filters") or []:
                    if g.get("score") is not None:
                        scores[str(g.get("type", "")).lower()] = round(float(g["score"]) * 100, 1)
                if scores:
                    findings.append(Finding(kind="grounding", label="grounding", engine=self.provider_type,
                                            detail={"faithfulness": scores.get("grounding"),
                                                    "relevance": scores.get("relevance")}))
        return findings

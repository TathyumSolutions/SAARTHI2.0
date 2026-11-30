"""
Guardrails: cloud provider adapters (response parsing and request shape,
with HTTP mocked), the engine registry (combine / timeout / cache) and
PII masking of scheduled alert emails.
"""
import os
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.services.guardrails import policy as policy_mod  # noqa: E402
from app.services.guardrails.findings import Finding  # noqa: E402
from app.services.guardrails.providers import registry  # noqa: E402
from app.services.guardrails.providers.aws_bedrock import AwsBedrockGuardrails  # noqa: E402
from app.services.guardrails.providers.azure_content_safety import AzureContentSafety  # noqa: E402
from app.services.guardrails.providers.azure_language import AzureLanguagePii  # noqa: E402
from app.services.guardrails.providers.base import ProviderError, map_pii_label  # noqa: E402
from app.services.guardrails.providers.gcp_model_armor import GcpModelArmor  # noqa: E402
from app.services.guardrails.providers.gcp_sdp import GcpSensitiveDataProtection  # noqa: E402
from app.services.guardrails.providers.llama_guard import LlamaGuard  # noqa: E402
from app.services.guardrails.providers.openai_moderation import OpenAIModeration  # noqa: E402

POST = "app.services.guardrails.providers.base.GuardrailProvider._post"
SAFE = patch("app.utils.network_guard.is_safe_url", return_value=(True, ""))


def test_map_pii_label():
    assert map_pii_label("INDIA_AADHAAR_INDIVIDUAL") == "aadhaar"
    assert map_pii_label("INPermanentAccount") == "pan"
    assert map_pii_label("CREDIT_DEBIT_CARD_NUMBER") == "card"
    assert map_pii_label("PERSON_NAME") == "person_name"
    assert map_pii_label("Organization") == "other"


def test_aws_bedrock_parses_every_policy_type():
    text = "Call Ravi on 9876543210, you idiot"
    response = {"action": "GUARDRAIL_INTERVENED", "assessments": [{
        "contentPolicy": {"filters": [{"type": "INSULTS", "confidence": "HIGH", "action": "BLOCKED"},
                                      {"type": "PROMPT_ATTACK", "confidence": "LOW", "action": "NONE"}]},
        "topicPolicy": {"topics": [{"name": "Investment advice", "type": "DENY", "action": "BLOCKED"}]},
        "wordPolicy": {"managedWordLists": [{"match": "idiot", "type": "PROFANITY", "action": "BLOCKED"}]},
        "sensitiveInformationPolicy": {"piiEntities": [{"type": "PHONE", "match": "9876543210", "action": "ANONYMIZED"}]},
        "contextualGroundingPolicy": {"filters": [{"type": "GROUNDING", "score": 0.42, "threshold": 0.7, "action": "BLOCKED"},
                                                  {"type": "RELEVANCE", "score": 0.91, "threshold": 0.5, "action": "NONE"}]},
    }]}
    wanted = {"toxicity", "injection", "topic", "profanity", "pii", "grounding"}
    findings = AwsBedrockGuardrails({}, {}).parse(response, text, wanted, {"sensitivity": "medium"})
    by_kind = {}
    for f in findings:
        by_kind.setdefault(f.kind, []).append(f)
    assert [f.label for f in by_kind["toxicity"]] == ["insults"]
    assert "injection" not in by_kind                      # LOW confidence below medium sensitivity
    assert by_kind["topic"][0].label == "Investment advice"
    assert text[by_kind["profanity"][0].start:by_kind["profanity"][0].end] == "idiot"
    assert by_kind["pii"][0].label == "phone" and by_kind["pii"][0].match == "9876543210"
    assert by_kind["grounding"][0].detail == {"faithfulness": 42.0, "relevance": 91.0}


def test_aws_bedrock_sends_grounding_qualifiers():
    calls = {}

    class Client:
        def apply_guardrail(self, **kwargs):
            calls.update(kwargs)
            return {"assessments": []}

    provider = AwsBedrockGuardrails({"region": "ap-south-1", "guardrail_id": "gr-1"}, {})
    with patch.object(AwsBedrockGuardrails, "_client", return_value=Client()):
        provider.scan("answer", "output", wanted={"grounding"}, question="q", context=["source data"])
    assert calls["source"] == "OUTPUT" and calls["guardrailVersion"] == "DRAFT"
    assert [c["text"]["qualifiers"] for c in calls["content"]] == [["grounding_source"], ["query"], ["guard_content"]]


def test_azure_content_safety_operations():
    responses = {
        "analyze": {"categoriesAnalysis": [{"category": "Hate", "severity": 4}, {"category": "Violence", "severity": 2}],
                    "blocklistsMatch": [{"blocklistName": "words", "blocklistItemText": "darn"}]},
        "shieldPrompt": {"userPromptAnalysis": {"attackDetected": False}, "documentsAnalysis": [{"attackDetected": True}]},
        "detectGroundedness": {"ungroundedDetected": True, "ungroundedPercentage": 0.25,
                               "ungroundedDetails": [{"text": "EU sold 95"}]},
        "detectProtectedMaterial": {"protectedMaterialAnalysis": {"detected": True}},
    }
    sent = []

    def fake_post(self, url, json_body, headers, params=None):
        sent.append((url, params, headers))
        return responses[url.rsplit(":", 1)[1]]

    provider = AzureContentSafety({"endpoint": "https://x.cognitiveservices.azure.com", "blocklists": ["words"]},
                                  {"api_key": "k"})
    with patch(POST, fake_post), SAFE:
        findings = provider.scan("darn, EU sold 95", "output", question="sales",
                                 wanted={"toxicity", "profanity", "injection", "grounding", "protected_material"},
                                 context=["EU,80"], options={"sensitivity": "medium"})
    kinds = {(f.kind, f.label) for f in findings}
    assert ("toxicity", "hate") in kinds and ("toxicity", "violence") not in kinds
    assert ("profanity", "profanity") in kinds and ("injection", "document attack") in kinds
    assert ("protected_material", "protected material") in kinds
    grounding = next(f for f in findings if f.kind == "grounding")
    assert grounding.detail["faithfulness"] == 75.0
    assert sent[0][2]["Ocp-Apim-Subscription-Key"] == "k"
    assert any(p and p.get("api-version") == "2024-09-15-preview" for _, p, _ in sent)


def test_azure_content_safety_requires_https():
    with pytest.raises(ProviderError, match="https"):
        AzureContentSafety({"endpoint": "http://x"}, {"api_key": "k"}).scan("hi", "input", wanted={"toxicity"})


def test_azure_language_pii_offsets():
    text = "Ravi Kumar, PAN ABCPE1234F"
    result = {"results": {"documents": [{"entities": [
        {"category": "Person", "offset": 0, "length": 10, "confidenceScore": 0.98},
        {"category": "INPermanentAccount", "offset": 16, "length": 10, "confidenceScore": 0.9}]}]}}
    with patch(POST, return_value=result), SAFE:
        findings = AzureLanguagePii({"endpoint": "https://x.cognitiveservices.azure.com"}, {"api_key": "k"}).scan(
            text, "input", wanted={"pii"})
    assert [(f.label, f.match) for f in findings] == [("person_name", "Ravi Kumar"), ("pan", "ABCPE1234F")]


def test_gcp_model_armor_parse():
    text = "visit http://bad.example now, Ravi"
    result = {"sanitizationResult": {"filterMatchState": "MATCH_FOUND", "filterResults": {
        "rai": {"raiFilterResult": {"matchState": "MATCH_FOUND", "raiFilterTypeResults": {
            "harassment": {"matchState": "MATCH_FOUND", "confidenceLevel": "HIGH"},
            "hate_speech": {"matchState": "MATCH_FOUND", "confidenceLevel": "LOW_AND_ABOVE"}}}},
        "pi_and_jailbreak": {"piAndJailbreakFilterResult": {"matchState": "MATCH_FOUND", "confidenceLevel": "HIGH"}},
        "malicious_uris": {"maliciousUriFilterResult": {"matchState": "MATCH_FOUND",
                                                        "maliciousUriMatchedItems": [{"uri": "http://bad.example"}]}},
        "sdp": {"sdpFilterResult": {"inspectResult": {"matchState": "MATCH_FOUND", "findings": [
            {"infoType": "PERSON_NAME", "likelihood": "LIKELY", "location": {"codepointRange": {"start": "30", "end": "34"}}}]}}},
    }}}
    findings = GcpModelArmor({}, {}).parse(result, text, {"toxicity", "injection", "malicious_url", "pii"},
                                           {"sensitivity": "medium"})
    kinds = [(f.kind, f.label) for f in findings]
    assert ("toxicity", "harassment") in kinds and ("toxicity", "hate_speech") not in kinds
    assert ("injection", "prompt injection / jailbreak") in kinds
    assert ("malicious_url", "malicious url") in kinds
    assert ("pii", "person_name") in kinds and next(f for f in findings if f.kind == "pii").match == "Ravi"


def test_gcp_sdp_request_and_parse():
    seen = {}

    def fake_post(self, url, json_body, headers, params=None):
        seen.update(url=url, body=json_body)
        return {"result": {"findings": [{"infoType": {"name": "INDIA_PAN_INDIVIDUAL"}, "likelihood": "VERY_LIKELY",
                                         "quote": "ABCPE1234F", "location": {"codepointRange": {"start": "4", "end": "14"}}}]}}

    with patch(POST, fake_post), patch("app.services.guardrails.providers.gcp_sdp.access_token", return_value="t"):
        findings = GcpSensitiveDataProtection({"project_id": "p"}, {}).scan("PAN ABCPE1234F", "input", wanted={"pii"})
    assert seen["url"].endswith("/projects/p/locations/global/content:inspect")
    assert {"name": "INDIA_AADHAAR_INDIVIDUAL"} in seen["body"]["inspectConfig"]["infoTypes"]
    assert (findings[0].label, findings[0].start, findings[0].end) == ("pan", 4, 14)


def test_openai_moderation_thresholds():
    result = {"results": [{"category_scores": {"harassment": 0.62, "violence": 0.31}}]}
    with patch(POST, return_value=result):
        medium = OpenAIModeration({}, {"api_key": "k"}).scan("x", "input", wanted={"toxicity"}, options={"sensitivity": "medium"})
        high = OpenAIModeration({}, {"api_key": "k"}).scan("x", "input", wanted={"toxicity"}, options={"sensitivity": "high"})
    assert [f.label for f in medium] == ["harassment"]
    assert [f.label for f in high] == ["harassment", "violence"]


def test_llama_guard_verdicts():
    guard = LlamaGuard({}, {})
    assert guard.parse("safe") == []
    assert [f.label for f in guard.parse("unsafe\nS10,S7")] == ["hate", "privacy"]
    with patch(POST, return_value={"message": {"content": "unsafe\nS1"}}) as post:
        findings = guard.scan("answer", "output", wanted={"toxicity"}, question="q")
    assert findings[0].label == "violent crimes"
    assert [m["role"] for m in post.call_args.kwargs["json_body"]["messages"]] == ["user", "assistant"]


# ------------------------------------------------------------------
# Registry
# ------------------------------------------------------------------
class StubProvider:
    capabilities = {"toxicity"}
    label = "Stub"

    def __init__(self, findings=None, delay=0.0):
        self.findings, self.delay, self.calls = findings or [], delay, 0

    def scan(self, text, stage, **kw):
        self.calls += 1
        time.sleep(self.delay)
        return list(self.findings)


def _runner(policy_overrides, providers):
    policy = policy_mod.validate_policy(policy_overrides)
    runner = registry.EngineRunner("T", policy)
    runner._connections = {name: SimpleNamespace(config={}, secrets_enc=None) for name in providers}
    return runner, policy


def test_registry_combine_any_and_all():
    hit = Finding(kind="toxicity", label="hate")
    stubs = {"openai_moderation": StubProvider([hit]), "llama_guard": StubProvider([])}
    block = {"engine": "openai_moderation", "second_engine": "llama_guard", "combine": "any"}
    runner, _ = _runner({"providers": {"cache": {"enabled": False}}}, stubs)
    with patch.object(registry, "build_provider", side_effect=lambda t, *a: stubs[t]):
        assert len(runner.run("toxicity", block, "input", "x")[0]) == 1
        assert runner.run("toxicity", dict(block, combine="all"), "input", "x")[0] == []


def test_registry_timeout_and_cache():
    slow = StubProvider([Finding(kind="toxicity", label="hate")], delay=1.5)
    runner, _ = _runner({"providers": {"timeout_ms": 200, "on_failure": "allow"},
                         "language": {"toxicity": {"enabled": True, "engine": "llama_guard"}}}, {"llama_guard": slow})
    with patch.object(registry, "build_provider", return_value=slow):
        findings, _, error = runner.run("toxicity", {"engine": "llama_guard"}, "input", "x")
    assert findings == [] and "timed out" in error
    registry.clear_cache()
    fast = StubProvider([Finding(kind="toxicity", label="hate")])
    runner, _ = _runner({"language": {"toxicity": {"enabled": True, "engine": "llama_guard"}}}, {"llama_guard": fast})
    with patch.object(registry, "build_provider", return_value=fast):
        runner.run("toxicity", {"engine": "llama_guard"}, "input", "same text")
        runner.run("toxicity", {"engine": "llama_guard"}, "input", "same text")
    assert fast.calls == 1


def test_registry_masks_pii_before_cloud_checks():
    seen = []

    class Capture(StubProvider):
        def scan(self, text, stage, **kw):
            seen.append(text)
            return []

    from app.services.guardrails.detectors import pii
    from app.services.guardrails.masking import mask_text
    policy = policy_mod.validate_policy({"providers": {"cache": {"enabled": False}}})
    runner = registry.EngineRunner("T", policy, builtin_pii_masker=lambda t: mask_text(t, pii.detect(t)))
    runner._connections = {"llama_guard": SimpleNamespace(config={}, secrets_enc=None)}
    with patch.object(registry, "build_provider", return_value=Capture()):
        runner.run("toxicity", {"engine": "llama_guard"}, "input", "PAN ABCPE1234F is rude")
    assert seen == ["PAN XXXXXX234F is rude"]


# ------------------------------------------------------------------
# Scheduled emails
# ------------------------------------------------------------------
def test_scheduled_email_rows_are_masked_only_in_enforce_mode():
    from app.services.guardrails import delivery
    rows = [{"pan": "ABCPE1234F", "amount": 10}]
    evaluation = {"fired": True, "triggered_rows": [{"pan": "ABCPE1234F", "amount": 10}]}
    monitor = policy_mod.validate_policy({})
    enforce = policy_mod.validate_policy({"general": {"monitor_mode": False}})
    with patch.object(delivery, "load_policy", return_value=monitor):
        assert delivery.mask_rows_for_delivery("ACME", 1, rows, evaluation)[0] == rows
    with patch.object(delivery, "load_policy", return_value=enforce):
        masked, masked_eval = delivery.mask_rows_for_delivery("ACME", 1, rows, evaluation)
    assert masked == [{"pan": "XXXXXX234F", "amount": 10}]
    assert masked_eval["triggered_rows"][0]["pan"] == "XXXXXX234F" and masked_eval["fired"] is True
    assert rows[0]["pan"] == "ABCPE1234F"   # the rule still sees real values

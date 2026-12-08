"""
Checks on the user's question, before the answer pipeline runs.

Order: hidden characters -> token / length limits -> banned substrings ->
secrets -> prompt injection -> data-change requests -> profanity ->
toxicity -> PII -> denied topics -> malicious URLs. The cheapest checks run
first and checking stops at the first block, so a refused question never
costs a cloud call it doesn't need.

Hidden characters and secrets can be removed instead of blocked: the
cleaned question is left on ctx.cleaned_question for the pipeline to use.
"""
from __future__ import annotations

import time

from typing import List

from .context import GuardContext
from .detectors import injection, profanity, scope, secrets, substrings, unicode_controls
from .detectors.token_limit import count_tokens
from .findings import CheckResult, Finding
from .policy import stage_engine
from .providers.registry import EngineRunner


def pii_action(policy, finding: Finding) -> str:
    """The admin's action for one PII finding (mask | block | allow)."""
    pii = policy["pii"]
    if finding.label.startswith("custom:"):
        name = finding.label.split(":", 1)[1]
        for pattern in pii["custom_patterns"]:
            if pattern["name"] == name:
                return pattern["action"]
        return "mask"
    entity = pii["entities"].get(finding.label) or pii["entities"]["other"]
    return entity["action"] if entity["enabled"] else "allow"


def run_input_checks(question: str, ctx: GuardContext, runner: EngineRunner) -> List[CheckResult]:
    policy = ctx.policy
    messages = policy["messages"]
    results: List[CheckResult] = []

    def blocked() -> bool:
        return any(r.action == "block" for r in results)

    guards = policy["guards"]

    # H. Bidi and invisible characters
    uni = guards["unicode_input"]
    if uni["enabled"]:
        started = time.monotonic()
        findings = unicode_controls.detect(question)
        runner.note_usage("unicode_input", "input", "builtin", question, started)
        action = {"strip": "mask", "block": "block", "warn": "warn"}[uni["action"]] if findings else "allow"
        results.append(CheckResult(check="unicode_input", stage="input", findings=findings, action=action,
                                   message=messages["hidden_characters"] if action in ("block", "warn") else ""))
        if findings and uni["action"] == "strip":
            question = unicode_controls.strip(question)
            ctx.cleaned_question = question
        if blocked():
            return results

    # H. Token limit
    tok = guards["token_limit"]
    if tok["enabled"]:
        started = time.monotonic()
        tokens = count_tokens(question, ctx.model_name)
        runner.note_usage("token_limit", "input", "builtin", question, started)
        if tokens > tok["max_tokens"]:
            results.append(CheckResult(check="token_limit", stage="input", action=tok["action"],
                                       message=messages["too_long"],
                                       findings=[Finding(kind="length", label=f"{tokens} tokens",
                                                         detail={"tokens": tokens, "limit": tok["max_tokens"]})]))
            if blocked():
                return results

    # H. Banned substrings
    sub = guards["substrings_input"]
    if sub["enabled"] and sub["items"]:
        started = time.monotonic()
        findings = substrings.detect(question, sub["items"], mode=sub["match"], case_sensitive=sub["case_sensitive"])
        runner.note_usage("substrings_input", "input", "builtin", question, started)
        results.append(CheckResult(check="substrings_input", stage="input", findings=findings,
                                   action=sub["action"] if findings else "allow",
                                   message=messages["banned_text"] if findings else ""))
        if blocked():
            return results

    # H. Secrets (keys, passwords, tokens, connection strings)
    sec = guards["secrets_input"]
    if sec["enabled"]:
        findings, engine, error = runner.run("secrets", sec, "input", question,
                                             builtin=lambda _e: secrets.detect(question))
        action = sec["action"] if findings else "allow"
        results.append(CheckResult(check="secrets_input", stage="input", engine=engine, error=error,
                                   findings=findings, action=action,
                                   message=messages["secret_block"] if action in ("block", "warn") else ""))
        if findings and action == "mask":
            question = secrets.redact(question, findings)
            ctx.cleaned_question = question
        if blocked():
            return results

    # E. Max length
    max_length = policy["prompt_safety"]["max_length"]
    if max_length["enabled"] and len(question) > max_length["chars"]:
        results.append(CheckResult(check="max_length", stage="input", action="block", message=messages["too_long"],
                                   findings=[Finding(kind="length", label=f"{len(question)} characters")]))
        return results

    # E. Prompt injection / jailbreak
    inj = policy["prompt_safety"]["injection"]
    if inj["enabled"]:
        findings, engine, error = runner.run("injection", inj, "input", question,
                                             builtin=lambda _e: injection.detect(question))
        results.append(CheckResult(check="injection", stage="input", engine=engine, error=error, findings=findings,
                                   action=inj["action"] if findings else "allow",
                                   message=messages["injection_block"] if findings else ""))
        if blocked():
            return results

    # E. Requests to change or delete data
    if policy["prompt_safety"]["block_data_changes"]["enabled"]:
        findings = scope.detect_data_change_request(question)
        results.append(CheckResult(check="data_change", stage="input", findings=findings,
                                   action="block" if findings else "allow",
                                   message=messages["data_change_block"] if findings else ""))
        if blocked():
            return results

    # D. Profanity
    lang = policy["language"]
    if lang["input"]["enabled"]:
        findings, engine, error = runner.run(
            "profanity", lang, "input", question,
            builtin=lambda _e: profanity.detect(question, lang["languages"], lang["custom_blocked"], lang["allowed_terms"]))
        results.append(CheckResult(check="profanity", stage="input", engine=engine, error=error, findings=findings,
                                   action=lang["input"]["action"] if findings else "allow",
                                   message=messages["language_block"] if findings else ""))
        if blocked():
            return results

    # D. Toxicity / harmful content (AI engines)
    tox = lang["toxicity"]
    if tox["enabled"] and tox["apply"]["input"]:
        findings, engine, error = runner.run("toxicity", tox, "input", question,
                                             options={"sensitivity": tox["sensitivity"]})
        results.append(CheckResult(check="toxicity", stage="input", engine=engine, error=error, findings=findings,
                                   action=tox["action"] if findings else "allow",
                                   message=messages["unsafe_content"] if findings else ""))
        if blocked():
            return results

    # C. PII in the question
    pii = policy["pii"]
    if pii["enabled"] and pii["apply"]["input"]:
        findings, engine, error = runner.run("pii", pii, "input", question,
                                             builtin=lambda _e: ctx.detect_pii(question, actions=("mask", "block")))
        findings = [f for f in findings if pii_action(policy, f) != "allow"
                    and (f.match or "").strip().lower() not in {a.lower() for a in pii["allow_list"]}]
        actions = {pii_action(policy, f) for f in findings}
        action = "block" if "block" in actions else ("mask" if findings else "allow")
        results.append(CheckResult(check="pii", stage="input", engine=engine, error=error, findings=findings,
                                   action=action, message=messages["pii_block"] if action == "block" else ""))
        if blocked():
            return results

    # E. Denied topics
    topics = policy["prompt_safety"]["topics"]
    if topics["enabled"] and topics["apply_input"] and (topics["denied"] or stage_engine(topics, "input") != "builtin"):
        findings, engine, error = runner.run("topics", topics, "input", question,
                                             builtin=lambda _e: scope.detect_denied_topics(question, topics["denied"]))
        results.append(CheckResult(check="topics", stage="input", engine=engine, error=error, findings=findings,
                                   action="block" if findings else "allow",
                                   message=messages["off_topic"] if findings else ""))
        if blocked():
            return results

    # E. Malicious URLs (GCP Model Armor)
    urls = policy["prompt_safety"]["malicious_urls"]
    if urls["enabled"] and "http" in question.lower():
        findings, engine, error = runner.run("malicious_url", urls, "input", question)
        results.append(CheckResult(check="malicious_urls", stage="input", engine=engine, error=error,
                                   findings=findings, action="block" if findings else "allow",
                                   message=messages["unsafe_content"] if findings else ""))
    return results

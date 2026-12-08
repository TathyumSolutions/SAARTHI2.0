"""
run_guarded(): the answer pipeline wrapped in the tenant's guardrails.

    question -> input checks -> RouterService.get_smart_response()
             -> output checks -> (regenerate once) -> mask / block / warn
             -> events + log scrubbing -> response + "guardrails" summary

Used by every entry point that answers a question - chat, the public API
and alerts/subscriptions - so no channel can bypass the policy.

Monitor mode runs every ticked check and logs what it would have done,
but never changes, blocks or regenerates anything.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from . import events, usage
from app.services.evaluation import recorder as eval_recorder
from .context import GROUNDING_RULES, GuardContext, activate, deactivate
from .findings import CheckResult, strongest
from .input_guard import run_input_checks
from .masking import mask_text
from .output_guard import run_output_checks
from .policy import load_policy, scope_for
from .providers.registry import EngineRunner

CHANNELS = ("chat", "api", "alerts")
GUARDRAIL_DECISION = "GUARDRAIL"

_CHECK_TITLES = {
    "max_length": "Question length", "injection": "Prompt-injection check", "data_change": "Read-only check",
    "profanity": "Language filter", "toxicity": "Harmful-content check", "pii": "PII protection",
    "topics": "Topic scope", "malicious_urls": "URL safety", "empty_result": "Empty-result check",
    "numeric_check": "Numeric fact check", "faithfulness_judge": "Faithfulness judge",
    "relevance_judge": "Relevance judge", "untrusted_content": "Untrusted-content check",
    "protected_material": "Protected-material check", "repeat_offender": "Repeat violations",
    "unicode_input": "Hidden-character check", "token_limit": "Token limit", "substrings_input": "Banned text",
    "secrets_input": "Secrets check", "substrings_output": "Banned text", "secrets_output": "Secrets check",
    "regex_output": "Sanitisation rules", "bias": "Bias check",
}


def _stream():
    from app.services.stream_manager import stream_manager
    return stream_manager


def _push_event(session_id: str, event_type: str, title: str, description: str) -> None:
    _stream().push_step(session_id, {"event": event_type, "title": title, "description": description,
                                     "is_sql": False})


def _clean_sources(sources: Any) -> List[str]:
    out = []
    for source in sources or []:
        match = re.match(r"^(.*)<([^>]+)>$", str(source))
        label = f"{match.group(1)} ({match.group(2)})" if match else str(source)
        if label and label not in out:
            out.append(label)
    return out[:20]


def _grounding_from(response: Dict[str, Any]) -> Dict[str, Any]:
    raw = response.pop("grounding_context", None)
    if isinstance(raw, str):
        context = [raw]
    elif isinstance(raw, list):
        context = [c if isinstance(c, str) else str(c) for c in raw if c]
    else:
        context = []
    return {"context": context, "table": list(response.get("table") or []),
            "totals": response.get("totals") or {}}


def _redact_secrets(text: str) -> str:
    """Secrets never reach the violations log, whatever the policy says."""
    from .detectors import secrets
    return secrets.redact(text, secrets.detect(text))


def _blocked_response(message: str, results: List[CheckResult]) -> Dict[str, Any]:
    steps = [f"Guardrails: {_CHECK_TITLES.get(r.check, r.check)} blocked this request." for r in results
             if r.action == "block"]
    return {
        "answer": message, "sql": None, "table": [], "chart": {}, "insights": [],
        "steps": steps, "chain_of_thought": steps, "router_decision": GUARDRAIL_DECISION,
        "execution_type": "blocked", "format": "text", "query_code": None,
    }


def _regenerate_feedback(results: List[CheckResult]) -> str:
    figures = [f.label for r in results if r.check == "numeric_check" for f in r.findings]
    claims = [c for r in results if r.check.endswith("_judge") for f in r.findings for c in f.detail.get("claims", [])]
    bias = [i for r in results if r.check == "bias" and r.action == "regenerate" for f in r.findings
            for i in f.detail.get("issues", [])]
    if bias and not figures and not claims:
        return ("Your previous answer attributed an outcome to a personal characteristic or generalised about a group: "
                + "; ".join(bias[:5]) + ". Answer again describing only what the data shows, neutrally, "
                "without suggesting that gender, religion, caste, region, age or similar attributes cause the outcome.")
    parts = ["Your previous answer to this question did not pass a fact check."]
    if figures:
        parts.append("These figures were not found in the retrieved data: " + ", ".join(figures[:10]) + ".")
    if claims:
        parts.append("These statements were not supported by the data: " + "; ".join(claims[:5]) + ".")
    parts.append("Answer again using only values present in the data, and say plainly when something is not available.")
    return " ".join(parts)


def _scrub_query_log(query_code: Optional[str], question: str, answer: Optional[str], ctx: GuardContext) -> None:
    if not query_code:
        return
    try:
        from app import db
        from app.models.query_log import QueryLog
        row = QueryLog.query.filter_by(query_code=query_code).first()
        if not row:
            return
        if ctx.scrubs_logs:
            row.question = mask_text(question, ctx.detect_pii(question))
        if answer is not None:
            row.answer = answer
        db.session.commit()
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not update query log {query_code}: {e}")
        try:
            from app import db
            db.session.rollback()
        except Exception:
            pass


def _status(results: List[CheckResult], verification: Dict[str, Any], blocked: bool) -> str:
    if blocked:
        return "blocked"
    if verification.get("checks_failed"):
        return "unverified"
    if verification.get("checks_run"):
        return "verified"
    return "not_checked"


def _summary(ctx: GuardContext, results: List[CheckResult], verification: Dict[str, Any], *, blocked: bool,
             sources: List[str], regenerated: bool, notes: List[str]) -> Dict[str, Any]:
    policy = ctx.policy
    is_admin = ctx.role == "admin"
    flagged = [r for r in results if r.flagged]
    checks = [r.summary() if is_admin else {"check": r.check, "stage": r.stage, "action": r.action}
              for r in results]
    return {
        "mode": "enforce" if ctx.enforce else "monitor",
        "status": _status(results, verification, blocked),
        "show_badge": bool(policy["hallucination"]["verified_badge"]["enabled"]) and (ctx.enforce or is_admin),
        "issues": len(flagged),
        "would_block": (not ctx.enforce) and any(r.action == "block" for r in results),
        "notes": notes,
        "sources": sources if policy["hallucination"]["source_attribution"]["enabled"] else [],
        "regenerated": regenerated,
        "unverified_figures": verification.get("unverified_figures", []) if is_admin or ctx.enforce else [],
        "scores": verification.get("scores", {}),
        "checks": checks,
    }


def _cot_description(results: List[CheckResult], ctx: GuardContext, status: str) -> str:
    flagged = [r for r in results if r.flagged]
    if not results:
        return "No guardrail checks were applicable."
    if not flagged:
        return f"{len(results)} check(s) passed" + (" - answer verified against the data." if status == "verified" else ".")
    parts = [f"{_CHECK_TITLES.get(r.check, r.check)}: {r.action}" for r in flagged[:6]]
    prefix = "Monitor mode (nothing changed) - " if not ctx.enforce else ""
    return prefix + "; ".join(parts) + "."


def run_guarded(router_service, user_query: str, *, channel: str, user=None, company_code: Optional[str] = None,
                user_id: Optional[int] = None, model_name: str = "", session_id: Any = 1, custom_key: str = "",
                system_instructions: str = "", **pipeline_kwargs) -> Dict[str, Any]:
    """Answers `user_query` through router_service.get_smart_response with
    the tenant's guardrail policy applied. Returns the pipeline's response
    dict (possibly masked / replaced) plus a "guardrails" summary."""
    if user is not None:
        company_code = company_code if company_code is not None else user.company_code
        user_id = user_id if user_id is not None else user.id
    scope_key = scope_for(company_code, user_id)
    policy = load_policy(scope_key)
    call_kwargs = dict(model_name=model_name, session_id=session_id, custom_key=custom_key,
                       company_code=company_code, user_id=user_id or 1, **pipeline_kwargs)

    general = policy["general"]
    if not general["enabled"] or not general["apply_to"].get(channel, True):
        response = router_service.get_smart_response(user_query, system_instructions=system_instructions, **call_kwargs)
        if isinstance(response, dict):
            response.pop("grounding_context", None)
        return response

    ctx = GuardContext(scope_key, policy, role=getattr(user, "role", None) or "user")
    ctx.model_name = model_name or ""
    token = activate(ctx)
    sid = str(session_id)
    stream_slot = channel == "chat" and general["show_cot_step"]
    stream_open = False
    if stream_slot:
        _stream().reserve_slot(sid)
        stream_open = True
    user_name = getattr(user, "name", None) or f"user {user_id}"
    try:
        runner = EngineRunner(scope_key, policy, builtin_pii_masker=lambda t: mask_text(t, ctx.detect_pii(t)))
        try:
            input_results = run_input_checks(user_query, ctx, runner)
        except Exception as e:
            print(f"⚠️ [GUARDRAILS] Input checks failed: {e}")
            input_results = [CheckResult(check="input_checks", stage="input", error=str(e)[:300])]

        input_block = next((r for r in input_results if r.action == "block"), None)
        results: List[CheckResult] = list(input_results)
        verification: Dict[str, Any] = {}
        regenerated, notes = False, []

        if input_block and ctx.enforce:
            if stream_slot:
                _stream().cancel_reservation(sid)
            response = _blocked_response(input_block.message, input_results)
            if stream_slot:
                _push_event(sid, "start", "Safety Checks", "Checking the question against your organisation's guardrails.")
                _push_event(sid, "complete", "Safety Checks", input_block.message)
                _stream().push_step(sid, "DONE")
                stream_open = False
            blocked = True
        else:
            for r in input_results:
                if r.action == "warn" and r.message and ctx.enforce:
                    notes.append(r.message)
            if ctx.enforce and ctx.cleaned_question is not None:
                # Hidden characters or secrets were removed from the question.
                user_query = ctx.cleaned_question
            instructions = system_instructions or ""
            if ctx.enforce and policy["hallucination"]["strict_prompt"]["enabled"]:
                instructions = (instructions + "\n\n" + GROUNDING_RULES).strip()
            response = router_service.get_smart_response(user_query, system_instructions=instructions, **call_kwargs)
            if not isinstance(response, dict):
                response = {"answer": str(response or "")}
            grounding = _grounding_from(response)
            judge_params = {"model_name": model_name, "custom_key": custom_key, "company_code": company_code,
                            "user_id": user_id}
            try:
                output_results, working, verification = run_output_checks(
                    user_query, response, grounding, ctx, runner, judge_params)
            except Exception as e:
                print(f"⚠️ [GUARDRAILS] Output checks failed: {e}")
                output_results, working, verification = (
                    [CheckResult(check="output_checks", stage="output", error=str(e)[:300])],
                    {"answer": response.get("answer"), "table": response.get("table") or [],
                     "insights": response.get("insights") or []}, {})

            # B. Regenerate once with the failed facts fed back
            if ctx.enforce and any(r.action == "regenerate" for r in output_results):
                first_query_code = response.get("query_code")
                if stream_slot:
                    _stream().expect_more(sid, 1)
                    _push_event(sid, "start", "Safety Checks",
                                "The answer did not pass the fact check - asking for a corrected answer.")
                retry = router_service.get_smart_response(
                    user_query, system_instructions=(instructions + "\n\n" + _regenerate_feedback(output_results)).strip(),
                    **call_kwargs)
                if isinstance(retry, dict) and retry.get("answer"):
                    regenerated = True
                    for r in output_results:
                        if r.action == "regenerate":
                            r.message = (r.message + " (A corrected answer was generated.)").strip()
                    results.extend(output_results)
                    response = retry
                    grounding = _grounding_from(response)
                    output_results, working, verification = run_output_checks(
                        user_query, response, grounding, ctx, runner, judge_params)
                    if first_query_code and first_query_code != response.get("query_code"):
                        _scrub_query_log(first_query_code, user_query,
                                         "[Replaced by a regenerated answer that passed the fact check]"
                                         if not any(r.action == "regenerate" for r in output_results) else None, ctx)
                for r in output_results:
                    if r.action == "regenerate":
                        r.action = "warn"
            results.extend(output_results)

            output_block = next((r for r in output_results if r.action == "block"), None)
            blocked = bool(output_block) and ctx.enforce
            if ctx.enforce:
                if blocked:
                    response.update({"answer": output_block.message, "table": [], "chart": {}, "insights": [],
                                     "sql": None, "format": "text"})
                    response.pop("totals", None)
                else:
                    response["answer"] = working["answer"]
                    response["insights"] = working["insights"]
                    if working["table"] is not response.get("table"):
                        response["table"] = working["table"]
                        if any(r.check == "pii" and r.stage == "output" and r.flagged for r in output_results) \
                                and not policy["pii"]["unmasked_roles"].get(ctx.role, False):
                            response["chart"] = {}  # rebuilt charts must not show raw PII labels
                for r in output_results:
                    if r.action == "warn" and r.message and r.message not in notes:
                        notes.append(r.message)

            if stream_slot:
                status = _status(results, verification, blocked)
                _push_event(sid, "start", "Safety Checks", "Checking the answer against your organisation's guardrails.")
                _push_event(sid, "complete", "Safety Checks", _cot_description(results, ctx, status))
                _stream().push_step(sid, "DONE")
                stream_open = False

            if ctx.enforce:
                # The Query Log keeps what the user actually saw (masked or
                # replaced answer), with PII masked in the question.
                _scrub_query_log(response.get("query_code"), user_query, response.get("answer"), ctx)

        # Repeat offenders + events + notifications
        record_kwargs = dict(scope_key=scope_key, company_code=company_code, user_id=user_id,
                             session_id=session_id, channel=channel, enforced=ctx.enforce,
                             # Excerpts are always PII-masked - in Monitor mode
                             # the answer itself was not.
                             text_by_stage={"input": _redact_secrets(mask_text(user_query, ctx.detect_pii(user_query))),
                                            "output": mask_text(str(response.get("answer") or ""),
                                                                ctx.detect_pii(str(response.get("answer") or "")))},
                             query_code=response.get("query_code"))
        # Evaluation runs (Governance > Evaluators) keep their guardrail
        # results in the run's trace only: no violations, usage, alerts or
        # repeat-offender counts from test traffic.
        if eval_recorder.active() is None:
            events.record(results, **record_kwargs)
            usage.record(scope_key, runner.usage)
            repeat = events.check_repeat_offender(policy, scope_key=scope_key, company_code=company_code,
                                                  user_id=user_id, user_name=user_name)
            if repeat:
                results.append(repeat)
            if ctx.enforce:
                events.notify_block(policy, results, user_name=user_name, channel=channel)
            events.purge_old(scope_key, policy["retention_days"])

        if runner.errors and ctx.role == "admin":
            notes.append("A guardrail provider was unavailable: " + runner.errors[0])
        response["guardrails"] = _summary(ctx, results, verification, blocked=blocked,
                                          sources=_clean_sources(response.get("sources")),
                                          regenerated=regenerated, notes=notes)
        response["guardrails"]["action"] = strongest([r.action for r in results]) if ctx.enforce else "allow"
        return response
    finally:
        if stream_open:
            _stream().push_step(sid, "DONE")  # never leave the Chain of Thought stream hanging
        deactivate(token)


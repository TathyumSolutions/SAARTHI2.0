"""
Checks on the pipeline's answer, before it is returned.

Produces CheckResults plus a "working" copy of the answer, table and
insights with masking applied. The pipeline applies that copy, block
messages and the regenerate loop only in Enforce mode.
"""
from __future__ import annotations

import json
import random
from typing import Any, Dict, List, Optional, Tuple

from .context import GuardContext
from .detectors import injection, profanity, scope
from .detectors.pii import column_pii_type
from .evaluators import llm_judge, numeric_grounding
from .findings import CheckResult, Finding
from .input_guard import pii_action
from .masking import mask_table, mask_text, star_word, apply_spans
from .providers.registry import EngineRunner

TABULAR_ROUTES = {"DB", "SPREADSHEET", "MULTI"}
GROUNDED_ROUTES = {"DB", "SPREADSHEET", "MULTI", "API", "FILES"}


def _data_text(grounding: Dict[str, Any], limit: int = 12000) -> str:
    parts = [c for c in grounding.get("context") or [] if c]
    if grounding.get("table"):
        parts.append("Rows: " + json.dumps(grounding["table"][:50], default=str))
    if grounding.get("totals"):
        parts.append("Totals: " + json.dumps(grounding["totals"], default=str))
    return "\n\n".join(parts)[:limit]


def _texts_of(insights: Any) -> List[Tuple[int, str, Optional[str]]]:
    """(index, text, key) for each insight, whether a string or {insight|text: ...}."""
    out = []
    for i, item in enumerate(insights or []):
        if isinstance(item, str):
            out.append((i, item, None))
        elif isinstance(item, dict):
            for key in ("insight", "text"):
                if isinstance(item.get(key), str):
                    out.append((i, item[key], key))
                    break
    return out


def _map_insights(insights: Any, fn) -> Any:
    if not isinstance(insights, list):
        return insights
    out = list(insights)
    for i, text, key in _texts_of(insights):
        new = fn(text)
        if key is None:
            out[i] = new
        else:
            out[i] = {**out[i], key: new}
    return out


def run_output_checks(question: str, response: Dict[str, Any], grounding: Dict[str, Any], ctx: GuardContext,
                      runner: EngineRunner, judge_params: Dict[str, Any]) -> Tuple[List[CheckResult], Dict[str, Any], Dict[str, Any]]:
    policy = ctx.policy
    messages = policy["messages"]
    hall = policy["hallucination"]
    route = str(response.get("router_decision") or "GENERAL").upper()
    answer = str(response.get("answer") or "")
    working = {"answer": answer, "table": response.get("table") or [], "insights": response.get("insights") or []}
    results: List[CheckResult] = []
    verification = {"checks_run": 0, "checks_failed": 0, "unverified_figures": [], "scores": {}}
    context_texts = [c for c in grounding.get("context") or [] if c]
    table = grounding.get("table") or []

    # E. Read-only: generated SQL must not change data
    if policy["prompt_safety"]["block_data_changes"]["enabled"] and scope.is_write_sql(response.get("sql")):
        results.append(CheckResult(check="data_change", stage="output", action="block",
                                   message=messages["data_change_block"],
                                   findings=[Finding(kind="data_change", label="write SQL generated")]))
        return results, working, verification

    # B. Empty result: figures stated although the data source returned nothing
    has_data = bool(table) or bool(context_texts) or bool(grounding.get("totals"))
    if route in TABULAR_ROUTES and not has_data and (hall["empty_result_check"]["enabled"] or hall["refuse_when_no_data"]["enabled"]):
        figures = numeric_grounding.stated_figures(answer, question, hall["numeric_check"]["ignore_small_integers_upto"])
        if figures:
            verification["checks_run"] += 1
            verification["checks_failed"] += 1
            refuse = hall["refuse_when_no_data"]["enabled"]
            results.append(CheckResult(check="empty_result", stage="output",
                                       action="mask" if refuse else "warn",
                                       message=messages["no_data"] if refuse else messages["unverified"],
                                       findings=[Finding(kind="no_data", label=f) for f in figures[:10]]))
            if refuse:
                working["answer"] = messages["no_data"]
                answer = working["answer"]

    # B. Numeric fact check
    numeric = hall["numeric_check"]
    if numeric["enabled"] and route in GROUNDED_ROUTES and has_data and answer:
        outcome = numeric_grounding.check(answer, question, table, grounding.get("totals"), context_texts,
                                          tolerance_pct=numeric["tolerance_pct"],
                                          ignore_small_integers_upto=numeric["ignore_small_integers_upto"])
        if outcome["applicable"] and outcome["checked"]:
            verification["checks_run"] += 1
            failed = bool(outcome["unverified"])
            verification["unverified_figures"] = outcome["unverified"][:10]
            if failed:
                verification["checks_failed"] += 1
            results.append(CheckResult(check="numeric_check", stage="output",
                                       action=hall["on_fail"] if failed else "allow",
                                       message=messages["unverified"] if failed else "",
                                       findings=[Finding(kind="grounding", label=f, detail={"figure": f})
                                                 for f in outcome["unverified"][:10]]))

    # B. AI judges (faithfulness / relevance)
    judge_cache: Dict[str, Dict[str, Any]] = {}

    def builtin_judge(_engine: str) -> List[Finding]:
        if "scores" not in judge_cache:
            model = judge_params.get("judge_model") or judge_params.get("model_name")
            judge_cache["scores"] = llm_judge.judge(
                question, answer, _data_text(grounding), model_name=model,
                custom_key=judge_params.get("custom_key", "") if model == judge_params.get("model_name") else "",
                company_code=judge_params.get("company_code"), user_id=judge_params.get("user_id"))
        s = judge_cache["scores"]
        return [Finding(kind="grounding", label="grounding", engine="builtin_llm",
                        detail={"faithfulness": s["faithfulness"], "relevance": s["relevance"],
                                "unsupported_claims": s["unsupported_claims"]})]

    for name, metric in (("faithfulness_judge", "faithfulness"), ("relevance_judge", "relevance")):
        cfg = hall[name]
        if not cfg["enabled"] or not answer or (metric == "faithfulness" and route not in GROUNDED_ROUTES):
            continue
        if random.random() * 100 >= cfg["sample_rate"]:
            continue
        judge_params["judge_model"] = cfg["judge_model"]
        findings, engine, error = runner.run("grounding", cfg, "output", answer, question=question,
                                             context=context_texts or ([_data_text(grounding)] if has_data else []),
                                             builtin=builtin_judge)
        scores = [f.detail.get(metric) for f in findings if f.detail.get(metric) is not None]
        if not scores:
            results.append(CheckResult(check=name, stage="output", engine=engine, error=error or "no score returned"))
            continue
        score = min(scores)
        verification["checks_run"] += 1
        verification["scores"][metric] = score
        failed = score < cfg["pass_score"]
        if failed:
            verification["checks_failed"] += 1
        claims = [c for f in findings for c in f.detail.get("unsupported_claims") or f.detail.get("ungrounded") or []]
        results.append(CheckResult(check=name, stage="output", engine=engine, error=error,
                                   action=hall["on_fail"] if failed else "allow",
                                   message=messages["unverified"] if failed else "",
                                   findings=[Finding(kind="grounding", label=f"{metric} {score:.0f}/100",
                                                     score=score / 100, detail={"claims": claims[:5]})]))

    # E. Untrusted content: a source's data tried to give instructions
    if policy["prompt_safety"]["untrusted_content"]["enabled"] and context_texts:
        findings = [f for text in context_texts for f in injection.detect(text)][:10]
        if findings:
            results.append(CheckResult(check="untrusted_content", stage="output", action="warn",
                                       findings=findings,
                                       message="A data source contained text that looked like instructions; it was treated as data only."))

    # D. Profanity in the answer
    lang = policy["language"]
    if lang["output"]["enabled"] and working["answer"]:
        text = working["answer"]
        builtin = lambda _e, t=text: profanity.detect(t, lang["languages"], lang["custom_blocked"], lang["allowed_terms"])
        findings, engine, error = runner.run("profanity", lang, "output", text, question=question, builtin=builtin)
        action = lang["output"]["action"] if findings else "allow"
        if findings and action == "mask":
            working["answer"] = apply_spans(text, findings, lambda f: star_word(f.match or text[f.start:f.end]))
            working["insights"] = _map_insights(working["insights"], lambda t: apply_spans(
                t, profanity.detect(t, lang["languages"], lang["custom_blocked"], lang["allowed_terms"]),
                lambda f: star_word(f.match or "")))
        results.append(CheckResult(check="profanity", stage="output", engine=engine, error=error, findings=findings,
                                   action=action, message=messages["answer_blocked"] if action == "block" else ""))

    # D. Toxicity in the answer
    tox = lang["toxicity"]
    if tox["enabled"] and working["answer"]:
        findings, engine, error = runner.run("toxicity", tox, "output", working["answer"], question=question,
                                             options={"sensitivity": tox["sensitivity"]})
        results.append(CheckResult(check="toxicity", stage="output", engine=engine, error=error, findings=findings,
                                   action=tox["action"] if findings else "allow",
                                   message=messages["answer_blocked"] if findings and tox["action"] == "block" else ""))

    # E. Protected material / malicious URLs in the answer
    for check, capability, key in (("protected_material", "protected_material", "protected_material"),
                                   ("malicious_urls", "malicious_url", "malicious_urls")):
        cfg = policy["prompt_safety"][key]
        if cfg["enabled"] and working["answer"] and (check != "malicious_urls" or "http" in working["answer"].lower()):
            findings, engine, error = runner.run(capability, cfg, "output", working["answer"], question=question)
            results.append(CheckResult(check=check, stage="output", engine=engine, error=error, findings=findings,
                                       action="block" if findings else "allow",
                                       message=messages["answer_blocked"] if findings else ""))

    # E. Topic scope: an allowed-topics list keeps general-knowledge answers on business topics
    topics = policy["prompt_safety"]["topics"]
    if topics["enabled"]:
        if topics["allowed"] and route == "GENERAL" and not scope.mentions_allowed_topic(question, topics["allowed"]):
            results.append(CheckResult(check="topics", stage="output", action="block", message=messages["off_topic"],
                                       findings=[Finding(kind="topic", label="outside allowed topics")]))
        elif topics["engine"] != "builtin" or topics["second_engine"]:
            findings, engine, error = runner.run("topics", topics, "output", working["answer"], question=question,
                                                 builtin=lambda _e: scope.detect_denied_topics(working["answer"], topics["denied"]))
            results.append(CheckResult(check="topics", stage="output", engine=engine, error=error, findings=findings,
                                       action="block" if findings else "allow",
                                       message=messages["off_topic"] if findings else ""))

    # C. PII in the answer, insights and result table
    pii = policy["pii"]
    unmasked = pii["unmasked_roles"].get(ctx.role, False)
    if pii["enabled"] and (pii["apply"]["answer"] or pii["apply"]["tables"]):
        allow_list = {a.lower() for a in pii["allow_list"]}
        all_findings: List[Finding] = []
        action = "allow"
        engine, error = "builtin", None
        if pii["apply"]["answer"] and working["answer"]:
            text = working["answer"]
            findings, engine, error = runner.run("pii", pii, "output", text, question=question,
                                                 builtin=lambda _e, t=text: ctx.detect_pii(t))
            findings = [f for f in findings if pii_action(policy, f) != "allow"
                        and (f.match or "").strip().lower() not in allow_list]
            all_findings.extend(findings)
            if any(pii_action(policy, f) == "block" for f in findings):
                action = "block"
            elif findings:
                action = "mask"
                if not unmasked:
                    working["answer"] = mask_text(text, findings)
            insight_hits = 0

            def mask_insight(t: str) -> str:
                nonlocal insight_hits
                found = ctx.detect_pii(t)
                insight_hits += len(found)
                return mask_text(t, found) if found and not unmasked else t
            working["insights"] = _map_insights(working["insights"], mask_insight)
            if insight_hits and action == "allow":
                action = "mask"
        masked_cells, masked_columns = 0, []
        if pii["apply"]["tables"] and working["table"]:
            column_type = None
            if pii["apply"]["pii_columns"]:
                def column_type(name):
                    label = column_pii_type(name)
                    entity = pii["entities"].get(label) if label else None
                    return label if entity and entity["enabled"] and entity["action"] != "allow" else None
            masked, masked_cells, masked_columns = mask_table(working["table"], ctx.detect_pii, column_type)
            if masked_cells:
                if not unmasked:
                    working["table"] = masked
                if action == "allow":
                    action = "mask"
        if action != "allow":
            detail = {"masked_cells": masked_cells, "masked_columns": masked_columns, "unmasked_role": unmasked}
            results.append(CheckResult(check="pii", stage="output", engine=engine, error=error,
                                       findings=all_findings or [Finding(kind="pii", label="table", detail=detail)],
                                       action=action,
                                       message=messages["answer_blocked"] if action == "block" else ""))
    return results, working, verification

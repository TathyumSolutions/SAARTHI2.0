"""LLM-as-judge for pipeline answers.

The judge sees what a careful reviewer would: the question, the logic a
correct answer needs (from the question bank), the reference SQL with its
executed result, the pipeline's SQL with the result of executing it
independently (regression/executor.py), and the pipeline's answer text.
It returns a structured verdict with reasons.

It complements the value comparison in evaluator.py rather than replacing
it: numbers are checked by code, which never accepts 415 for 414, while
the judge checks intent - the right filter, period, denominator and join
path, ambiguity stated, missing data named instead of estimated - and
grades questions that have no SQL ground truth (policy document, Excel
card, refusal tests).
"""
import json
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

import requests

from regression.settings import ollama_url

VERDICTS = ("correct", "partially_correct", "incorrect")
SAMPLE_ROWS = 15
MAX_SQL_CHARS = 6000

SYSTEM_PROMPT = """You are a strict reviewer grading answers produced by a natural-language-to-SQL \
assistant for a business user. You are given the user's question, the logic a correct answer \
needs, a reference SQL query written by an analyst with its executed result, the assistant's SQL \
with the result of executing it, and the assistant's answer text.

Judge whether the assistant answered the question that was asked:
- Treat the reference as correct unless the question is genuinely ambiguous and the assistant \
chose another reasonable reading; then say which reading it took and grade it partially_correct \
at worst.
- Check filters, date periods, grouping, denominators, aggregation level and join paths against \
the expected logic. A different but equivalent SQL formulation is fine.
- Compare the executed results. Different column names or row order do not matter unless the \
question asks for a ranking. Different numbers, missing groups, extra groups or a wrong row count do.
- If the correct answer is that the data cannot answer the question, the assistant must say so and \
name what is missing. Estimating or inventing values is incorrect.
- If the correct result is empty, returning rows is incorrect.
- Do not reward confident wording. Judge only what the SQL and results show.

Reply with one JSON object and nothing else:
{"verdict": "correct" | "partially_correct" | "incorrect",
 "answers_the_question": true | false,
 "results_match_reference": true | false | null,
 "logic_issues": ["short, specific issue", ...],
 "reasoning": "two or three sentences"}"""


@dataclass
class JudgeVerdict:
    verdict: Optional[str] = None
    answers_the_question: Optional[bool] = None
    results_match_reference: Optional[bool] = None
    logic_issues: list = field(default_factory=list)
    reasoning: str = ""
    error: Optional[str] = None
    model: str = ""

    def to_json(self) -> dict:
        return dict(self.__dict__)


def _table_text(columns, rows, row_count=None) -> str:
    if columns is None:
        return "(not available)"
    total = row_count if row_count is not None else len(rows or [])
    lines = [f"columns: {columns}", f"row count: {total}"]
    for r in (rows or [])[:SAMPLE_ROWS]:
        lines.append(json.dumps(r, default=str, ensure_ascii=False))
    if total > SAMPLE_ROWS:
        lines.append(f"... {total - SAMPLE_ROWS} more rows not shown")
    return "\n".join(lines)


def build_prompt(question, reference, outcome, execution) -> str:
    """question: bank.Question; reference: ResultSet or None;
    outcome: PipelineOutcome; execution: executor.Execution or None."""
    notes = "\n".join(f"- {k}: {v}" for k, v in (question.notes or {}).items()
                      if k in ("ambiguity", "pitfall", "join_path"))
    parts = [
        f"QUESTION ({question.id}, {question.category}, sources {question.sources}):\n{question.question}",
        f"EXPECTED LOGIC:\n{question.expected_logic or '(none given)'}",
    ]
    if notes:
        parts.append(f"NOTES:\n{notes}")
    if question.expected_facts:
        parts.append(f"FACTS A CORRECT ANSWER STATES: {question.expected_facts}")
    if question.reference_sql:
        parts.append(f"REFERENCE SQL:\n{question.reference_sql.strip()[:MAX_SQL_CHARS]}")
        if reference is not None:
            parts.append("REFERENCE RESULT (executed):\n" + _table_text(reference.columns, reference.rows))
            for name, part in (reference.parts or {}).items():
                parts.append(f"REFERENCE RESULT, second part '{name}' (executed):\n"
                             + _table_text(part.columns, part.rows))
    else:
        parts.append("REFERENCE SQL: none - grade from the expected logic and facts.")

    parts.append(f"ASSISTANT SQL:\n{(outcome.sql or '(none)').strip()[:MAX_SQL_CHARS]}")
    if execution is not None and execution.result is not None:
        parts.append("ASSISTANT RESULT (its SQL executed independently):\n"
                     + _table_text(execution.result.columns, execution.result.rows))
        if execution.notes:
            parts.append("EXECUTION NOTES: " + "; ".join(execution.notes))
    elif execution is not None and execution.error:
        parts.append(f"ASSISTANT RESULT: its SQL failed to execute: {execution.error}")
    if outcome.error:
        parts.append(f"ASSISTANT ERROR: {str(outcome.error).splitlines()[0][:300]}")
    parts.append(f"ASSISTANT ANSWER TEXT:\n{(outcome.message or '(none)')[:3000]}")
    return "\n\n".join(parts)


def parse_verdict(text: str) -> JudgeVerdict:
    """Reads the judge's JSON, tolerating code fences or prose around it."""
    raw = (text or "").strip()
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return JudgeVerdict(error=f"judge reply had no JSON object: {raw[:200]!r}")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as e:
        return JudgeVerdict(error=f"judge reply was not valid JSON ({e}): {raw[:200]!r}")
    verdict = str(data.get("verdict", "")).strip().lower().replace(" ", "_").replace("-", "_")
    if verdict not in VERDICTS:
        return JudgeVerdict(error=f"judge verdict {data.get('verdict')!r} is not one of {VERDICTS}")
    issues = data.get("logic_issues") or []
    return JudgeVerdict(
        verdict=verdict,
        answers_the_question=data.get("answers_the_question"),
        results_match_reference=data.get("results_match_reference"),
        logic_issues=[str(i) for i in issues] if isinstance(issues, list) else [str(issues)],
        reasoning=str(data.get("reasoning", "")),
    )


def make_judge(model: str, api_key: str = "") -> Callable[[str, str], str]:
    """Returns call(system, user) -> reply text, at temperature 0.

    "api://<model>" goes through the app's own provider resolver (Claude,
    GPT, Gemini, DeepSeek); "ollama://<model>" or a bare name calls a local
    Ollama server with JSON output forced."""
    if model.startswith("api://"):
        from langchain_core.messages import HumanMessage, SystemMessage
        from app.services.llm_providers import resolve_dynamic_llm

        llm = resolve_dynamic_llm(model[len("api://"):].lower(), api_key, temperature=0)

        def call(system: str, user: str) -> str:
            reply = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
            content = reply.content
            if isinstance(content, list):  # Anthropic content blocks
                content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
            return str(content)
        return call

    name = model[len("ollama://"):] if model.startswith("ollama://") else model
    url = f"{ollama_url().rstrip('/')}/api/chat"

    def call(system: str, user: str) -> str:
        resp = requests.post(url, json={
            "model": name, "stream": False, "format": "json", "options": {"temperature": 0},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }, timeout=600)
        resp.raise_for_status()
        return resp.json()["message"]["content"]
    return call


def judge_answer(call: Callable[[str, str], str], question, reference, outcome, execution, model: str = "") -> JudgeVerdict:
    try:
        reply = call(SYSTEM_PROMPT, build_prompt(question, reference, outcome, execution))
    except Exception as e:
        return JudgeVerdict(error=f"judge call failed: {type(e).__name__}: {str(e).splitlines()[0][:200]}", model=model)
    verdict = parse_verdict(reply)
    verdict.model = model
    return verdict

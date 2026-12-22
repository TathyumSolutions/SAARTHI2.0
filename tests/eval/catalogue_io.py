"""Load the question catalogues and render questions and reference SQL."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
CATALOGUE_DIR = HERE / "catalogue"
EXPECTED_DIR = HERE / "expected"

_PLACEHOLDER = re.compile(r":([a-z_]+)\b")


def load_catalogues() -> dict:
    """{catalogue name: parsed yaml}, in file-name order."""
    out = {}
    for path in sorted(CATALOGUE_DIR.glob("*.yaml")):
        out[path.stem] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return out


def load_expected(name: str) -> dict:
    path = EXPECTED_DIR / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def reference_sql(ref: dict) -> str:
    return ref["sql"].rstrip() + ("\n" + ref["sql_tail"] if ref.get("sql_tail") else "")


def question_params(cat: dict, q: dict) -> dict:
    return {**(cat.get("params") or {}), **(q.get("params") or {})}


def render_question(cat: dict, q: dict, with_preamble: bool = True) -> str:
    """Fill :as_of and other :placeholders, and add the bank's preamble."""
    params = question_params(cat, q)

    def sub(m):
        key = m.group(1)
        return str(params[key]) if key in params else m.group(0)

    text = _PLACEHOLDER.sub(sub, " ".join(q["question"].split()))
    left = _PLACEHOLDER.findall(text)
    if left:
        raise ValueError(f"{q['id']}: no value for placeholder(s) {left}")
    pre = cat.get("preamble")
    if with_preamble and pre:
        text = pre.format(**params) + " " + text
    return text


def all_questions(names: list[str] | None = None):
    """Yield (catalogue name, catalogue, question) for every question."""
    for name, cat in load_catalogues().items():
        if names and name not in names:
            continue
        for q in cat["questions"]:
            yield name, cat, q

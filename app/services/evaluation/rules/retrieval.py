"""Retrieval rules: hit@k, recall@k and MRR of expected documents, and
whether the retrieved passages hold the expected facts."""
from __future__ import annotations

from . import as_list, as_text, rule
from .sets import norm_name

_K = {"key": "k", "label": "k (top results)", "type": "number", "default": 5}


def _docs(value):
    out = []
    for d in as_list(value):
        name = norm_name(d.get("name") or d.get("document") if isinstance(d, dict) else d)
        stem = name.rsplit(".", 1)[0] if "." in name else name
        if stem and stem not in out:
            out.append(stem)
    return out


def _ranked(inp, k):
    retrieved, expected = _docs(inp["retrieved"])[:k], set(_docs(inp["expected"]))
    if not expected:
        raise ValueError("no expected documents")
    return retrieved, expected


@rule("retrieval.hit_at_k", label="Expected document hit@k", category="retrieval",
      inputs=[{"name": "retrieved", "label": "Retrieved documents, in rank order", "required": True},
              {"name": "expected", "label": "Expected documents", "required": True, "expected": True}],
      params=[_K], description="At least one expected document is among the top k retrieved.")
def hit_at_k(inp, params):
    k = int(params.get("k") or 5)
    retrieved, expected = _ranked(inp, k)
    hit = [d for d in retrieved if d in expected]
    return (1.0 if hit else 0.0), (f"hit: {hit[0]}" if hit else f"none of {len(expected)} expected in the top {k}"), \
        ([] if hit else [f"retrieved: {', '.join(retrieved) or 'nothing'}"])


@rule("retrieval.recall_at_k", label="Recall@k", category="retrieval",
      inputs=[{"name": "retrieved", "label": "Retrieved documents, in rank order", "required": True},
              {"name": "expected", "label": "Expected documents", "required": True, "expected": True}],
      params=[_K], description="Share of the expected documents found in the top k.")
def recall_at_k(inp, params):
    k = int(params.get("k") or 5)
    retrieved, expected = _ranked(inp, k)
    found = expected & set(retrieved)
    return len(found) / len(expected), f"{len(found)} of {len(expected)} expected in the top {k}", \
        [f"not retrieved: {d}" for d in sorted(expected - found)]


@rule("retrieval.mrr", label="MRR (mean reciprocal rank)", category="retrieval",
      inputs=[{"name": "retrieved", "label": "Retrieved documents, in rank order", "required": True},
              {"name": "expected", "label": "Expected documents", "required": True, "expected": True}],
      params=[_K], description="1 / rank of the first expected document in the top k (0 if none).")
def mrr(inp, params):
    k = int(params.get("k") or 5)
    retrieved, expected = _ranked(inp, k)
    for i, d in enumerate(retrieved, 1):
        if d in expected:
            return 1 / i, f"first expected document at rank {i}", []
    return 0.0, f"no expected document in the top {k}", ["not retrieved"]


@rule("retrieval.chunk_facts", label="Passages hold expected facts", category="retrieval",
      inputs=[{"name": "chunks", "label": "Retrieved passages", "required": True},
              {"name": "expected", "label": "Expected facts", "required": True, "expected": True}],
      description="Share of the expected facts that appear in at least one retrieved passage.")
def chunk_facts(inp, params):
    text = "\n".join(as_text(c) for c in as_list(inp["chunks"])).casefold()
    facts = [f for f in as_list(inp["expected"]) if as_text(f).strip()]
    if not facts:
        raise ValueError("no expected facts")
    found = [f for f in facts if as_text(f).casefold() in text]
    return len(found) / len(facts), f"{len(found)} of {len(facts)} facts in the passages", \
        [f"not in any passage: {f}" for f in facts if f not in found]

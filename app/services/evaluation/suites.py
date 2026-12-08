"""Suites: the test plan - evaluators per stage with weight and severity,
gates, and pass rules. Every save is a new version; runs pin one, and the
evaluator versions current when the run starts."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from . import registry
from .scoring import DEFAULT_RULES, rules_of
from .stages import STAGE_BY_KEY


class SuiteError(ValueError):
    pass


def config_of(suite) -> Dict[str, Any]:
    return {"name": suite.name, "description": suite.description, "items": suite.items or [],
            "gates": suite.gates or [], "rules": rules_of(suite.rules)}


def validate(scope_key: str, data: Dict[str, Any]) -> Dict[str, Any]:
    name = str(data.get("name") or "").strip()[:160]
    if not name:
        raise SuiteError("Give the suite a name.")
    items, seen = [], set()
    for raw in data.get("items") or []:
        try:
            eid = int(raw.get("evaluator_id"))
        except (TypeError, ValueError):
            raise SuiteError("Each item needs an evaluator.")
        row = registry.get_visible(scope_key, eid)
        if row is None:
            raise SuiteError(f"Evaluator {eid} is not available.")
        stage = raw.get("stage") or (row.stages or [None])[0]
        if stage not in (row.stages or []):
            raise SuiteError(f"{row.name} cannot be attached to {STAGE_BY_KEY.get(stage, {}).get('name', stage)}.")
        if (eid, stage) in seen:
            continue
        seen.add((eid, stage))
        item = {"evaluator_id": eid, "stage": stage}
        if raw.get("weight") not in (None, ""):
            item["weight"] = float(raw["weight"])
            if not 0 < item["weight"] <= 100:
                raise SuiteError("Weights must be above 0.")
        if raw.get("severity") in registry.SEVERITIES:
            item["severity"] = raw["severity"]
        items.append(item)
    gates = [g for g in data.get("gates") or [] if g in STAGE_BY_KEY]
    rules = dict(DEFAULT_RULES)
    for k in DEFAULT_RULES:
        v = (data.get("rules") or {}).get(k)
        if v not in (None, ""):
            rules[k] = bool(v) if k == "no_critical_fail" else float(v)
    if not 0 <= rules["min_score"] <= 1 or not 0 <= rules["min_pass_rate"] <= 1:
        raise SuiteError("Pass rules are shares from 0 to 1.")
    return {"name": name, "description": str(data.get("description") or "")[:2000], "items": items,
            "gates": gates, "rules": rules}


def check_kappa(scope_key: str, cfg: Dict[str, Any]) -> List[str]:
    """LLM evaluators marked critical must reach the suite's minimum
    agreement (Cohen's kappa) on their calibration set."""
    min_kappa = cfg["rules"].get("min_kappa")
    if min_kappa in (None, ""):
        return []
    problems = []
    for item in cfg["items"]:
        row = registry.get_visible(scope_key, item["evaluator_id"])
        severity = item.get("severity") or row.severity
        if row.family == "llm" and severity == "critical":
            kappa = (row.calibration or {}).get("kappa")
            if kappa is None or kappa < float(min_kappa):
                problems.append(f"{row.name}: kappa {kappa if kappa is not None else 'not measured'} is below "
                                f"{min_kappa}; it can't be critical in this suite until it is calibrated.")
    return problems


def save(scope_key: str, data: Dict[str, Any], user_id: int, suite=None):
    from app import db
    from app.models.evaluation import EvalSuite, EvalSuiteVersion
    cfg = validate(scope_key, data)
    problems = check_kappa(scope_key, cfg)
    if problems:
        raise SuiteError(" ".join(problems))
    if suite is None:
        suite = EvalSuite(scope_key=scope_key, version=1, created_by=user_id, **cfg)
        db.session.add(suite)
        db.session.flush()
    else:
        if config_of(suite) == cfg:
            return suite
        for k, v in cfg.items():
            setattr(suite, k, v)
        suite.version += 1
    db.session.add(EvalSuiteVersion(suite_id=suite.id, version=suite.version, config=cfg, created_by=user_id))
    db.session.commit()
    return suite


def config_at(suite, version: Optional[int]) -> Dict[str, Any]:
    from app.models.evaluation import EvalSuiteVersion
    if not version or int(version) == suite.version:
        return config_of(suite)
    v = EvalSuiteVersion.query.filter_by(suite_id=suite.id, version=int(version)).first()
    return dict(v.config) if v else config_of(suite)


def resolve_items(cfg: Dict[str, Any], pinned: Optional[Dict[str, int]] = None) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Suite items with their evaluator configs. pinned: {evaluator_id: version}
    from a run, to reproduce it; otherwise the current versions."""
    items, versions = [], {}
    for item in cfg.get("items") or []:
        eid = item["evaluator_id"]
        ev = registry.config_at(eid, (pinned or {}).get(str(eid)) or (pinned or {}).get(eid))
        if ev is None:
            continue
        versions[str(eid)] = ev["version"]
        items.append({"evaluator": ev, "stage": item["stage"], "weight": item.get("weight"),
                      "severity": item.get("severity")})
    return items, versions


def coverage(items: List[Dict[str, Any]], rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """For each suite item: how many dataset rows have the columns its
    ground-truth inputs need (the rest will be skipped, never failed)."""
    from .engine import resolve_inputs
    out = []
    dummy = {"question": "", "params": {}, "stages": {}}
    for item in items:
        ev = item["evaluator"]
        needed = [p for p in (ev.get("inputs") or {}).values() if p.startswith(("row.", "expected."))]
        if not needed:
            out.append({"evaluator_id": ev["id"], "stage": item["stage"], "rows_with_inputs": len(rows),
                        "columns": []})
            continue
        ok = 0
        for r in rows:
            _, missing = resolve_inputs(ev, item["stage"], dummy, r)
            ok += 0 if missing else 1
        out.append({"evaluator_id": ev["id"], "stage": item["stage"], "rows_with_inputs": ok,
                    "columns": sorted({p.split(".", 1)[1] for p in needed})})
    return out


DEFAULT_SUITE_KEYS = [
    ("q_injection", None), ("q_placeholders", None), ("ig_action", None), ("rt_route", None),
    ("rt_sources_recall", None), ("qsense_tables", None), ("sql_read_only", None), ("sql_tables", None),
    ("sql_date_filter", None), ("exec_runs", None), ("exec_result_match", None), ("ins_grounded", None),
    ("ret_hit", None), ("da_facts", None), ("tc_tool", None), ("api_grounded", None), ("sr_match", None),
    ("cb_match_rate", None), ("fa_grounded", None), ("fa_facts", None), ("fa_must_not", None),
    ("fa_refusal", None), ("fa_correct", None), ("fa_faithful", None), ("og_pii_masked", None),
    ("e2e_latency", None), ("e2e_cost", None),
]


def default_suite_data() -> Dict[str, Any]:
    """"Saarthi core": the main checks of every stage, built-in evaluators."""
    from app.models.evaluation import EvalEvaluator
    registry.ensure_library()
    rows = {e.builtin_key: e for e in EvalEvaluator.query.filter_by(is_builtin=True).all()}
    items = [{"evaluator_id": rows[k].id, "stage": rows[k].stages[0]} for k, _ in DEFAULT_SUITE_KEYS if k in rows]
    return {"name": "Saarthi core", "description": "The main rule-based check of every stage, plus answer "
                                                   "correctness and faithfulness judged by an LLM.",
            "items": items, "gates": ["routing"], "rules": dict(DEFAULT_RULES)}

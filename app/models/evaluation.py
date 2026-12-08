"""
Evaluation models: Governance > Evaluators.

Every record carries the tenant scope it belongs to (scope_key: the
company code, or "user:<id>" for an individual account - the same scoping
as Guardrails) and every query filters by it. Built-in library evaluators
have scope_key NULL and is_builtin True; companies clone them to change
them.

Versioning: an evaluator, dataset or suite keeps its editable "head" in
its own row and a frozen copy of every saved version in a *Version table.
Runs pin the versions they used, so a run can always be reproduced.
"""
from datetime import datetime

from app import db


class EvalEvaluator(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_evaluators'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=True, index=True)   # NULL = built-in library
    is_builtin = db.Column(db.Boolean, nullable=False, default=False, index=True)
    builtin_key = db.Column(db.String(80), nullable=True, index=True)  # library key, also kept on clones
    name = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=True)
    tags = db.Column(db.JSON, nullable=False, default=list)
    family = db.Column(db.String(10), nullable=False)          # rule | llm
    type = db.Column(db.String(60), nullable=False)             # rule type or LLM template key
    stages = db.Column(db.JSON, nullable=False, default=list)
    routes = db.Column(db.JSON, nullable=False, default=list)   # [] = every route
    inputs = db.Column(db.JSON, nullable=False, default=dict)   # variable -> field path
    params = db.Column(db.JSON, nullable=False, default=dict)
    pass_threshold = db.Column(db.Float, nullable=False, default=1.0)
    partial_threshold = db.Column(db.Float, nullable=True)
    severity = db.Column(db.String(10), nullable=False, default='major')  # critical | major | minor
    weight = db.Column(db.Float, nullable=False, default=1.0)
    version = db.Column(db.Integer, nullable=False, default=1)
    archived = db.Column(db.Boolean, nullable=False, default=False)
    calibration = db.Column(db.JSON, nullable=True)  # last agreement figures
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EvalEvaluatorVersion(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_evaluator_versions'
    __table_args__ = (db.UniqueConstraint('evaluator_id', 'version', name='uq_eval_evaluator_version'),)

    id = db.Column(db.Integer, primary_key=True)
    evaluator_id = db.Column(db.Integer, nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    config = db.Column(db.JSON, nullable=False)
    note = db.Column(db.String(300), nullable=True)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class EvalDataset(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_datasets'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    kind = db.Column(db.String(12), nullable=False, default='test')  # test | calibration
    description = db.Column(db.Text, nullable=True)
    params = db.Column(db.JSON, nullable=False, default=dict)  # dataset-wide {{placeholder}} values
    current_version = db.Column(db.Integer, nullable=False, default=0)
    archived = db.Column(db.Boolean, nullable=False, default=False)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EvalDatasetVersion(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_dataset_versions'
    __table_args__ = (db.UniqueConstraint('dataset_id', 'version', name='uq_eval_dataset_version'),)

    id = db.Column(db.Integer, primary_key=True)
    dataset_id = db.Column(db.Integer, nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    rows = db.Column(db.JSON, nullable=False, default=list)
    params = db.Column(db.JSON, nullable=False, default=dict)
    row_count = db.Column(db.Integer, nullable=False, default=0)
    source = db.Column(db.String(40), nullable=True)   # upload | grid | query_logs | simulator | question_bank | snapshot
    note = db.Column(db.String(300), nullable=True)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class EvalSuite(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_suites'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=True)
    # [{"evaluator_id", "stage", "weight", "severity"}]; evaluator version
    # is resolved when a run starts and pinned on the run.
    items = db.Column(db.JSON, nullable=False, default=list)
    gates = db.Column(db.JSON, nullable=False, default=list)  # stage keys
    rules = db.Column(db.JSON, nullable=False, default=dict)  # pass rules, see services/evaluation/scoring.py
    version = db.Column(db.Integer, nullable=False, default=1)
    archived = db.Column(db.Boolean, nullable=False, default=False)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EvalSuiteVersion(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_suite_versions'
    __table_args__ = (db.UniqueConstraint('suite_id', 'version', name='uq_eval_suite_version'),)

    id = db.Column(db.Integer, primary_key=True)
    suite_id = db.Column(db.Integer, nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    config = db.Column(db.JSON, nullable=False)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class EvalRun(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_runs'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    name = db.Column(db.String(200), nullable=True)
    dataset_id = db.Column(db.Integer, nullable=False, index=True)
    dataset_version = db.Column(db.Integer, nullable=False)
    suite_id = db.Column(db.Integer, nullable=False, index=True)
    suite_version = db.Column(db.Integer, nullable=False)
    row_filter = db.Column(db.JSON, nullable=False, default=dict)   # {"tags": [], "ids": []}
    configs = db.Column(db.JSON, nullable=False, default=list)      # model configurations (max 4)
    repetitions = db.Column(db.Integer, nullable=False, default=1)
    concurrency = db.Column(db.Integer, nullable=False, default=4)
    budget_usd = db.Column(db.Float, nullable=True)
    use_gates = db.Column(db.Boolean, nullable=False, default=False)
    guardrails = db.Column(db.String(20), nullable=False, default='configured')  # configured | off
    status = db.Column(db.String(12), nullable=False, default='queued', index=True)
    # queued | running | paused | cancelled | completed | failed (pipeline-level failure) | stopped (budget)
    passed = db.Column(db.Boolean, nullable=True)   # run pass rule verdict
    total_items = db.Column(db.Integer, nullable=False, default=0)
    done_items = db.Column(db.Integer, nullable=False, default=0)
    spent_usd = db.Column(db.Float, nullable=False, default=0.0)
    estimate = db.Column(db.JSON, nullable=True)
    summary = db.Column(db.JSON, nullable=True)
    versions = db.Column(db.JSON, nullable=True)    # reproducibility record
    trigger = db.Column(db.String(12), nullable=False, default='manual')  # manual | schedule | ci
    error = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    heartbeat_at = db.Column(db.DateTime, nullable=True)  # a worker is alive while this is recent
    judge_model = db.Column(db.String(150), nullable=True)


class EvalResult(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_results'
    __table_args__ = (db.UniqueConstraint('run_id', 'row_id', 'config_index', 'repetition',
                                          name='uq_eval_result_item'),)

    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, nullable=False, index=True)
    row_id = db.Column(db.String(80), nullable=False)
    config_index = db.Column(db.Integer, nullable=False, default=0)
    repetition = db.Column(db.Integer, nullable=False, default=1)
    question = db.Column(db.Text, nullable=True)
    tags = db.Column(db.JSON, nullable=False, default=list)
    route = db.Column(db.String(20), nullable=True)
    status = db.Column(db.String(10), nullable=False, index=True)   # PASS | PARTIAL | REVIEW | FAIL | ERROR | SKIPPED
    score = db.Column(db.Float, nullable=True)
    passed = db.Column(db.Boolean, nullable=True)   # suite's query pass rule
    reason = db.Column(db.String(300), nullable=True)
    stage_scores = db.Column(db.JSON, nullable=False, default=dict)
    verdicts = db.Column(db.JSON, nullable=False, default=list)
    trace = db.Column(db.JSON, nullable=True)
    tokens = db.Column(db.Integer, nullable=False, default=0)
    cost_usd = db.Column(db.Float, nullable=False, default=0.0)
    judge_cost_usd = db.Column(db.Float, nullable=False, default=0.0)
    duration_ms = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class EvalTrace(db.Model):
    """A simulator trace the admin chose to keep ("Save trace")."""
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_traces'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    question = db.Column(db.Text, nullable=True)
    trace = db.Column(db.JSON, nullable=False)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class EvalJudgeCache(db.Model):
    """LLM evaluator results keyed by a hash of everything that went into
    the judge prompt, so re-scoring an unchanged trace costs nothing."""
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_judge_cache'

    id = db.Column(db.Integer, primary_key=True)
    cache_key = db.Column(db.String(64), unique=True, nullable=False, index=True)
    result = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class EvalSchedule(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_schedules'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    run_template = db.Column(db.JSON, nullable=False)   # the settings a run is created from
    frequency = db.Column(db.String(10), nullable=False, default='nightly')  # nightly | weekly
    weekday = db.Column(db.Integer, nullable=True)      # 0 = Monday, weekly only
    hour_utc = db.Column(db.Integer, nullable=False, default=1)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    next_run_at = db.Column(db.DateTime, nullable=True, index=True)
    last_run_id = db.Column(db.Integer, nullable=True)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class EvalCIToken(db.Model):
    """API token for CI. Only a SHA-256 hash of the token is stored; the
    token itself is shown once, when it is created."""
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_ci_tokens'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    prefix = db.Column(db.String(12), nullable=False)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_used_at = db.Column(db.DateTime, nullable=True)
    revoked = db.Column(db.Boolean, nullable=False, default=False)


class EvalBudget(db.Model):
    """Monthly evaluation spend cap per company, set by a superadmin."""
    __bind_key__ = 'workspace'
    __tablename__ = 'eval_budgets'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), unique=True, nullable=False, index=True)
    monthly_usd = db.Column(db.Float, nullable=True)
    retention_days = db.Column(db.Integer, nullable=False, default=180)
    updated_by = db.Column(db.Integer, nullable=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

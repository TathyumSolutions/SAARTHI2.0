"""Model Routing tables (one organisation = one company, or one individual
account). See docs/MODEL_ROUTING.md."""
from datetime import datetime

from app import db


class ModelRoutingSettings(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'model_routing_settings'

    id = db.Column(db.Integer, primary_key=True)
    org_key = db.Column(db.String(80), nullable=False, unique=True, index=True)

    enabled = db.Column(db.Boolean, nullable=False, default=False)
    method = db.Column(db.String(20), nullable=False, default='fixed')        # fixed | automatic
    priority = db.Column(db.String(20), nullable=False, default='balanced')   # accuracy | cost | latency | balanced
    on_failure = db.Column(db.String(20), nullable=False, default='stop')     # stop | backup
    primary_model = db.Column(db.String(150), nullable=True)
    backup_model = db.Column(db.String(150), nullable=True)
    # {step_key: percent} - steps not listed use the step's default
    min_accuracy = db.Column(db.JSON, default=dict)
    # {step_key: {any of method, priority, on_failure, primary_model, backup_model}}
    step_overrides = db.Column(db.JSON, default=dict)

    # Accuracy / cost / latency per step and model, refreshed once a day
    # and whenever prices, approved models or test results change.
    metrics = db.Column(db.JSON, nullable=True)
    metrics_at = db.Column(db.DateTime, nullable=True)

    updated_by = db.Column(db.Integer, nullable=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ApprovedModel(db.Model):
    """A model this organisation's data may be sent to. Enforced on every
    LLM call, whether routing is on or off."""
    __bind_key__ = 'workspace'
    __tablename__ = 'approved_models'
    __table_args__ = (db.UniqueConstraint('org_key', 'model_key', name='uq_approved_model'),)

    id = db.Column(db.Integer, primary_key=True)
    org_key = db.Column(db.String(80), nullable=False, index=True)
    model = db.Column(db.String(150), nullable=False)       # as called: api://... or ollama://...
    model_key = db.Column(db.String(150), nullable=False)   # canonical form, for comparisons
    supports_tools = db.Column(db.Boolean, nullable=False, default=True)
    # USD. Empty = use the LLM Call Logging price table.
    input_per_1m = db.Column(db.Float, nullable=True)
    output_per_1m = db.Column(db.Float, nullable=True)
    # USD estimate for a self-hosted model, which has no token price.
    cost_per_call = db.Column(db.Float, nullable=True)
    approved_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id, 'model': self.model, 'model_key': self.model_key,
            'local': self.model_key.startswith('ollama://'),
            'supports_tools': bool(self.supports_tools),
            'input_per_1m': self.input_per_1m, 'output_per_1m': self.output_per_1m,
            'cost_per_call': self.cost_per_call,
        }


class RoutingTestCase(db.Model):
    """A question with a known correct answer."""
    __bind_key__ = 'workspace'
    __tablename__ = 'routing_test_cases'

    id = db.Column(db.Integer, primary_key=True)
    org_key = db.Column(db.String(80), nullable=False, index=True)
    question = db.Column(db.Text, nullable=False)
    # Either the answer itself (one value per line, all required)...
    expected = db.Column(db.Text, nullable=False, default='')
    # ...or a SELECT that produces it from the live database, so the test
    # stays right as the data changes.
    reference_sql = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {'id': self.id, 'question': self.question, 'expected': self.expected,
                'reference_sql': self.reference_sql or ''}


class RoutingTestResult(db.Model):
    """Latest result of one test question, with one model running one step."""
    __bind_key__ = 'workspace'
    __tablename__ = 'routing_test_results'
    __table_args__ = (db.UniqueConstraint('case_id', 'step', 'model_key', name='uq_routing_test_result'),)

    id = db.Column(db.Integer, primary_key=True)
    org_key = db.Column(db.String(80), nullable=False, index=True)
    case_id = db.Column(db.Integer, nullable=False, index=True)
    step = db.Column(db.String(50), nullable=False)
    model_key = db.Column(db.String(150), nullable=False)
    status = db.Column(db.String(20), nullable=False)   # passed | failed | not_used
    step_latency_ms = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

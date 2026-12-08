"""Records what the real answer pipeline does while an evaluation runs.

The simulator and batch runs call the same RouterService the chat uses.
While a Recorder is active (a context variable, so it follows the request
into the router's worker threads, which copy the context), a few hooks in
the pipeline report to it instead of to the user-facing logs:

  router_service._log_query          -> no Query Logs row (self-learning, alerts
                                        and feedback never see evaluation traffic)
  router_service._find_reusable_query-> no reuse of liked answers
  router_service._log_strategy_event -> routing decision and result combiner
  router_service._execute_tool_call  -> each lane's raw result and timing
  langgraph_agent nodes              -> each Data Bridge agent's output
  langgraph_agent._use_step_model    -> per-step model overrides
  llm_call_logger.record_llm_call    -> purpose prefixed "evaluation.", call captured
  guardrails events / usage          -> not written

With no Recorder active every hook is a no-op, so the chat is unaffected.
"""
from __future__ import annotations

import contextvars
import copy
import json
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

_current: contextvars.ContextVar[Optional["Recorder"]] = contextvars.ContextVar("saarthi_eval_recorder", default=None)

PURPOSE_PREFIX = "evaluation."
MAX_PREVIEW = 4000
MAX_ROWS = 50


class StopPipeline(BaseException):
    """Raised inside the pipeline to stop it after a chosen stage, at a gate
    or when the budget would be exceeded. A BaseException, so the
    pipeline's own `except Exception` handlers let it through to the
    simulator, which catches it; the Recorder keeps the reason."""


def _safe(value: Any, depth: int = 0) -> Any:
    """A JSON-safe, size-capped copy of a pipeline value."""
    if depth > 6:
        return str(value)[:200]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= MAX_PREVIEW else value[:MAX_PREVIEW] + "… [truncated]"
    if isinstance(value, dict):
        return {str(k): _safe(v, depth + 1) for k, v in list(value.items())[:200] if not str(k).startswith("_")}
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        out = [_safe(v, depth + 1) for v in items[:MAX_ROWS]]
        if len(items) > MAX_ROWS:
            out.append(f"… {len(items) - MAX_ROWS} more")
        return out
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)[:MAX_PREVIEW]


class Recorder:
    def __init__(self, *, stop_after: Optional[str] = None, budget_usd: Optional[float] = None,
                 step_models: Optional[Dict[str, str]] = None, allow_reuse: bool = False,
                 sources: Optional[List[str]] = None, gate=None):
        self.stop_after = stop_after
        # Data-source scope: the source types (DB, FILES, API, SPREADSHEET)
        # the router may use in this run; None = everything the user sees.
        self.sources = {s.upper() for s in sources} if sources else None
        # gate(stage) -> True stops the run after that stage (a critical
        # evaluator on a gated stage failed); see simulator.py.
        self.gate = gate
        self.gate_failures = None
        self.budget_usd = budget_usd
        self.step_models = {k: v for k, v in (step_models or {}).items() if v}
        self.allow_reuse = allow_reuse
        self.started = time.monotonic()
        self.events: List[Dict[str, Any]] = []
        self.nodes: List[Dict[str, Any]] = []
        self.tracks: List[Dict[str, Any]] = []
        self.llm_calls: List[Dict[str, Any]] = []
        self.query_logs: List[Dict[str, Any]] = []
        self.spent_usd = 0.0
        self.stopped: Optional[Dict[str, str]] = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ clock
    def offset_ms(self) -> int:
        return int((time.monotonic() - self.started) * 1000)

    # ------------------------------------------------------------ hooks
    def stop(self, after: str, reason: str) -> None:
        with self._lock:
            if self.stopped is None:
                self.stopped = {"after": after, "reason": reason}
        raise StopPipeline(f"{reason} after {after}")

    def check_stop(self, stage: str) -> None:
        if self.stop_after and stage == self.stop_after:
            self.stop(stage, "run_to_stage")
        if self.gate is not None and self.gate(stage, self):
            self.stop(stage, "gate")

    def event(self, stage: str, fields: Dict[str, Any]) -> None:
        with self._lock:
            self.events.append({"stage": stage, "at_ms": self.offset_ms(), **_safe(fields)})
        if stage == "tools_selected":
            self.check_stop("routing")

    def node(self, name: str, started_ms: int, state: Dict[str, Any], error: Optional[str] = None) -> None:
        keep = {k: state.get(k) for k in NODE_FIELDS.get(name, ()) if isinstance(state, dict)}
        with self._lock:
            self.nodes.append({"node": name, "start_ms": started_ms, "duration_ms": self.offset_ms() - started_ms,
                               "output": _safe(keep), "error": error})

    def track(self, name: str, args: Dict[str, Any], started_ms: int, result: Any) -> None:
        with self._lock:
            self.tracks.append({"tool": name, "args": _safe(args), "start_ms": started_ms,
                                "duration_ms": self.offset_ms() - started_ms, "result": _safe(result)})

    def llm_call(self, record: Dict[str, Any]) -> None:
        with self._lock:
            record = {**_safe(record), "at_ms": self.offset_ms()}
            self.llm_calls.append(record)
            self.spent_usd += float(record.get("cost") or 0.0)
            over = self.budget_usd is not None and self.spent_usd > self.budget_usd
        if over:
            self.stop(record.get("purpose", "llm"), "budget")

    def query_log(self, fields: Dict[str, Any]) -> None:
        with self._lock:
            self.query_logs.append(_safe(fields))

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy({"events": self.events, "nodes": self.nodes, "tracks": self.tracks,
                                  "llm_calls": self.llm_calls, "query_logs": self.query_logs,
                                  "spent_usd": self.spent_usd, "stopped": self.stopped,
                                  "duration_ms": self.offset_ms()})


# Data Bridge (LangGraph) node -> the state keys worth recording.
NODE_FIELDS = {
    "simplifier": ("simplified_query", "error", "error_message"),
    "query_sense": ("query_sense_output", "error", "error_message"),
    "validator": ("validation_result", "sql_validation", "error", "error_message"),
    "sql_generator": ("generated_sql", "sql_validation", "error", "error_message", "retry_count"),
    "query_formatter": ("query_results", "row_count", "columns", "data", "error", "error_message"),
    "insight_generator": ("insights",),
    "visualizer": ("visualizations",),
    "error_diagnosis": ("error_diagnosis", "retry_count", "error_message"),
    "response_builder": (),
    "error_handler": ("error_message",),
}
# Node -> the evaluation stage it belongs to (for run-to-stage).
NODE_STAGE = {
    "simplifier": "query_simplifier",
    "query_sense": "query_sense",
    "validator": "query_validator",
    "sql_generator": "sql_generator",
    "query_formatter": "execution",
    "insight_generator": "insights",
    "visualizer": "insights",
}


def active() -> Optional[Recorder]:
    return _current.get()


@contextmanager
def recording(recorder: Recorder):
    token = _current.set(recorder)
    try:
        yield recorder
    finally:
        _current.reset(token)


def traced_node(name: str, fn):
    """Wraps a Data Bridge node so its output is recorded while an
    evaluation runs. Without a Recorder it calls fn unchanged."""
    def wrapper(state):
        rec = active()
        if rec is None:
            return fn(state)
        start = rec.offset_ms()
        try:
            out = fn(state)
        except StopPipeline:
            raise
        except Exception as e:
            rec.node(name, start, state if isinstance(state, dict) else {}, error=f"{type(e).__name__}: {e}")
            raise
        rec.node(name, start, out if isinstance(out, dict) else {})
        stage = NODE_STAGE.get(name)
        if stage:
            rec.check_stop(stage)
        return out
    wrapper.__name__ = getattr(fn, "__name__", name)
    wrapper.__doc__ = fn.__doc__
    return wrapper


def scope_router_config(menu: Dict[str, Any]) -> Dict[str, Any]:
    """Drops the data-source types the evaluation run left out."""
    rec = active()
    if rec is None or rec.sources is None or not isinstance(menu, dict):
        return menu
    menu = dict(menu)
    routing = dict(menu.get("routing_menu") or {})
    routing["datasources"] = {k: v for k, v in (routing.get("datasources") or {}).items() if k.upper() in rec.sources}
    menu["routing_menu"] = routing
    return menu


def scope_tools(tools: List[Any]) -> List[Any]:
    rec = active()
    if rec is None or rec.sources is None or "API" in rec.sources:
        return tools
    return []


def step_model_override(step_name: str) -> Optional[str]:
    rec = active()
    return rec.step_models.get(step_name) if rec else None


def evaluation_purpose(purpose: str) -> str:
    """The purpose an LLM call is logged under: evaluation.* while recording."""
    if active() is None or not purpose or purpose.startswith(PURPOSE_PREFIX):
        return purpose
    return PURPOSE_PREFIX + purpose

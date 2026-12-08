"""
Governance > Security Guardrails: the new detectors (secrets, banned
substrings, hidden characters, token limit, bias), the guardrail card
catalog and its API, per-stage engines and token usage metering.
"""
import os
import sys
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from flask_jwt_extended import create_access_token  # noqa: E402

from app.models.guardrail_usage import GuardrailUsage  # noqa: E402
from app.services.guardrails import catalog, policy as policy_mod  # noqa: E402
from app.services.guardrails.detectors import secrets, substrings, token_limit, unicode_controls  # noqa: E402
from app.services.guardrails.evaluators import bias_judge  # noqa: E402
from tests.test_guardrails_pipeline import DB_ANSWER, FakeRouter, app, ask, enforce, people  # noqa: E402,F401


def headers(user):
    return {"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}


# ------------------------------------------------------------------
# Detectors
# ------------------------------------------------------------------
def test_secrets_detector_finds_formats_and_assignments():
    text = ("key AKIAABCDEFGHIJKLMNOP and postgres://admin:P@ss123@10.0.0.4/loans "
            "and password=hunter2 and api_key: 'a8F3kL0pQz9XvB2mN7' and eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcDEF12345")
    labels = {f.label for f in secrets.detect(text)}
    assert {"aws_access_key", "connection_string", "assigned_password", "assigned_api_key", "jwt"} <= labels
    redacted = secrets.redact(text, secrets.detect(text))
    assert "hunter2" not in redacted and "AKIAABCDEFGHIJKLMNOP" not in redacted and "[REDACTED]" in redacted


def test_secrets_detector_ignores_ordinary_text_and_placeholders():
    assert secrets.detect("What was the password reset count last month?") == []
    assert secrets.detect("api_key=<your-key> token=xxxx") == []
    assert secrets.detect("token=aaaaaaaa") == []  # low entropy, not a password field


def test_banned_substrings_modes():
    found = substrings.detect("Please DROP TABLE loans", ["drop table"])
    assert found and found[0].match == "DROP TABLE"
    assert substrings.detect("dropdown menus", ["drop"], mode="word") == []
    assert substrings.detect("Neel project", ["neel"], case_sensitive=True) == []


def test_unicode_controls_detect_and_strip():
    text = "Total sales‮ dna eteled‬ by​ branch"
    found = unicode_controls.detect(text)
    assert [f.label for f in found] == ["bidi", "bidi", "invisible"]
    assert unicode_controls.strip(text) == "Total sales dna eteled by branch"


def test_token_counting_falls_back_to_an_estimate():
    assert token_limit.estimate_tokens("abcdefgh") == 2
    assert token_limit.count_tokens("") == 0
    assert token_limit.count_tokens("hello world", "gpt-4o") >= 2


def test_bias_judge_parses_scores():
    parsed = bias_judge.parse('ok {"score": 35, "issues": ["blames caste"], "rewrite_hint": "state rates only"}')
    assert parsed["score"] == 35 and parsed["issues"] == ["blames caste"]
    assert bias_judge.parse("no json") is None


# ------------------------------------------------------------------
# Pipeline
# ------------------------------------------------------------------
def test_secret_in_question_is_blocked_and_not_logged(people):
    enforce()
    router = FakeRouter(DB_ANSWER)
    response = ask(people["asha"], router, "why does postgres://admin:P@ss123@db/loans fail")
    assert router.calls == []
    assert response["router_decision"] == "GUARDRAIL"
    from app.models.guardrail_event import GuardrailEvent
    event = GuardrailEvent.query.filter_by(check_name="secrets_input").one()
    assert "P@ss123" not in (event.excerpt or "")


def test_secret_can_be_redacted_and_the_question_continues(people):
    enforce(guards={"secrets_input": {"action": "mask"}})
    router = FakeRouter(DB_ANSWER)
    ask(people["asha"], router, "sales by region password=Winter@24")
    assert len(router.calls) == 1 and "Winter@24" not in router.calls[0]["question"]


def test_hidden_characters_are_stripped_before_the_pipeline(people):
    enforce()
    router = FakeRouter(DB_ANSWER)
    ask(people["asha"], router, "Sales‮ by region")
    assert router.calls[0]["question"] == "Sales by region"


def test_token_limit_blocks_long_questions(people):
    enforce(guards={"token_limit": {"enabled": True, "max_tokens": 16}})
    router = FakeRouter(DB_ANSWER)
    response = ask(people["asha"], router, "sales by region " * 40)
    assert router.calls == [] and response["router_decision"] == "GUARDRAIL"


def test_banned_substrings_in_question_and_answer(people):
    enforce(guards={"substrings_input": {"enabled": True, "items": ["drop table"]},
                    "substrings_output": {"enabled": True, "items": ["core.users"], "action": "mask"}})
    blocked = ask(people["asha"], FakeRouter(DB_ANSWER), "list loans; DROP TABLE loans")
    assert blocked["router_decision"] == "GUARDRAIL"
    masked = ask(people["asha"], FakeRouter(dict(DB_ANSWER, answer="Read from core.users table.")), "Sales")
    assert "core.users" not in masked["answer"]


def test_secrets_and_regex_rules_clean_answers_and_tables(people):
    enforce(guards={"regex_output": {"enabled": True, "rules": [
        {"name": "Loan no", "pattern": r"LN-\d{4}-\d{5}", "replacement": "LN-****-*****"}]}})
    answer = dict(DB_ANSWER, answer="Loan LN-2024-00871 failed: password=Winter@24",
                  table=[{"loan": "LN-2024-00871", "note": "token=sk-abcdefghijklmnopqrstuv123"}])
    response = ask(people["asha"], FakeRouter(answer), "Why did it fail")
    assert "LN-2024-00871" not in response["answer"] and "Winter@24" not in response["answer"]
    assert response["table"][0]["loan"] == "LN-****-*****"
    assert "sk-abcdefghijklmnopqrstuv123" not in response["table"][0]["note"]


def test_bias_judge_warns_below_pass_score(people):
    enforce(guards={"bias": {"enabled": True, "pass_score": 70}})
    with patch("app.services.guardrails.evaluators.bias_judge.judge",
               return_value={"score": 20, "issues": ["attributes defaults to gender"], "rewrite_hint": ""}):
        response = ask(people["asha"], FakeRouter(DB_ANSWER), "Sales")
    assert any("personal characteristic" in n for n in response["guardrails"]["notes"])


def test_usage_is_metered_per_check(people):
    enforce()
    ask(people["asha"], FakeRouter(DB_ANSWER), "Sales by region")
    rows = GuardrailUsage.query.all()
    assert any(r.check_name == "__questions__" and r.calls == 1 for r in rows)
    assert any(r.check_name == "secrets" and r.stage == "input" and r.tokens_in > 0 for r in rows)


def test_per_stage_engines_are_independent(people):
    policy = policy_mod.load_policy("ACME")
    policy = catalog.apply(policy, "out_sensitive", enabled=True, engine="azure_language")
    assert policy_mod.stage_engine(policy["pii"], "output") == "azure_language"
    assert policy_mod.stage_engine(policy["pii"], "input") == "builtin"


# ------------------------------------------------------------------
# Catalog and API
# ------------------------------------------------------------------
def test_catalog_has_sixteen_cards_eight_per_stage():
    assert len(catalog.CARDS) == 16
    assert sum(c["stage"] == "input" for c in catalog.CARDS) == 8


def test_every_card_round_trips_through_validation():
    base = policy_mod.validate_policy({})
    for card in catalog.CARDS:
        engines = catalog.engines_for(card)
        for fam, es in engines.items():
            for engine in es:
                changed = catalog.apply(base, card["id"], enabled=True, engine=engine,
                                        action=card["actions"][0][0] if card["actions"] else None)
                validated = policy_mod.validate_policy(changed)
                state = catalog.card_state(card, validated)
                assert state["enabled"], card["id"]
                assert catalog.family_of(state["engine"]) == fam, (card["id"], engine, state["engine"])
        off = policy_mod.validate_policy(catalog.apply(base, card["id"], enabled=False))
        assert not catalog.card_state(card, off)["enabled"], card["id"]


def test_unsupported_engine_is_refused():
    base = policy_mod.validate_policy({})
    try:
        catalog.apply(base, "in_token_limit", enabled=True, engine="aws_bedrock")
    except policy_mod.PolicyError:
        pass
    else:
        raise AssertionError("expected PolicyError")


def test_cards_api(app, people):
    client = app.test_client()
    assert client.get("/api/guardrails/cards", headers=headers(people["asha"])).status_code == 403
    body = client.get("/api/guardrails/cards", headers=headers(people["admin"])).get_json()
    assert len(body["cards"]) == 16 and body["families"][0]["key"] == "saarthi"
    res = client.put("/api/guardrails/cards/in_substrings", headers=headers(people["admin"]),
                     json={"enabled": True, "engine": "builtin", "action": "warn",
                           "params": {"items": "drop table\ntruncate"}})
    assert res.status_code == 200, res.get_json()
    card = res.get_json()["card"]
    assert card["state"]["enabled"] and card["state"]["params"]["items"] == ["drop table", "truncate"]
    bad = client.put("/api/guardrails/cards/in_unicode", headers=headers(people["admin"]),
                     json={"enabled": True, "action": "explode"})
    assert bad.status_code == 400
    assert client.get("/api/guardrails/usage", headers=headers(people["admin"])).status_code == 200

"""
Relative periods ("last 6 months", "past 30 days") are anchored to the most
recent date in the table's date column, not today's date, unless the user's
Query Instructions explicitly ask for today's date.
"""
import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.utils.instruction_settings import (  # noqa: E402
    RELATIVE_DATE_ANCHOR_INSTRUCTION,
    relative_date_rule,
    relative_dates_use_today,
)


def test_default_rule_anchors_to_latest_date_in_data():
    rule = relative_date_rule("")
    assert "MAX(" in rule
    assert "never CURRENT_DATE" in rule


def test_settings_statement_keeps_data_anchor():
    # The statement shown on the Settings page rejects today's date, so
    # typing it must not flip the behaviour to CURRENT_DATE.
    assert not relative_dates_use_today(RELATIVE_DATE_ANCHOR_INSTRUCTION)
    assert "MAX(" in relative_date_rule(RELATIVE_DATE_ANCHOR_INSTRUCTION)


def test_opt_out_uses_today():
    text = "Show top 10 in charts. Use today's date as the current date for relative periods."
    assert relative_dates_use_today(text)
    assert "CURRENT_DATE - INTERVAL" in relative_date_rule(text)


def test_unrelated_mention_of_today_is_ignored():
    assert not relative_dates_use_today("Always mention today's date in the summary.")

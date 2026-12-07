"""Layer-1 small-talk shortcut (router_service.classify_query_heuristic):
whole-word matches only, and only for messages that are essentially just a
greeting or a date/time question."""
import pytest

from app.services.router_service import classify_query_heuristic


@pytest.mark.parametrize("query", [
    "Hi", "hello!", "Hey there", "thanks a lot", "Thank you so much!", "bye",
    "good morning Saarthi", "how are you?", "what is today's date?", "What time is it now", "What year is it?",
])
def test_small_talk_takes_the_shortcut(query):
    assert classify_query_heuristic(query) == "GENERAL"


@pytest.mark.parametrize("query", [
    # substring matches that used to hit: "hey " in "they ", "hi " in "which "
    "Compare the payment terms in the rating card with the policy. Do they agree?",
    "Which is the branch with the highest NPA share?",
    "List loans with interest above 12%",
    # a pattern inside a real data question
    "What month had the highest sales?",
    "Total disbursed amount in the current year by region",
    "hi, show me last month's sales by region",
    "Thanks - now show the top 10 suppliers by PO value",
])
def test_data_questions_reach_the_router(query):
    assert classify_query_heuristic(query) is None

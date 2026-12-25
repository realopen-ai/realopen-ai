"""Facts read without the model say what the user said, or nothing."""

import pytest

from app.services.chat.session_search import excerpt, format_results_for_llm
from app.services.memory.stated_facts import stated_facts


@pytest.mark.parametrize(
    "text,fact",
    [
        ("I hate mushrooms", "User dislikes mushrooms."),
        ("I don’t like long meetings, sorry", "User dislikes long meetings."),
        ("I do not like spicy food because it hurts", "User dislikes spicy food."),
        ("I love hiking", "User prefers hiking."),
        ("I'm from Fes but I moved", "User is from Fes."),
        ("I live in Cape Town and I work there", "User lives in Cape Town."),
        ("my name is Sam and I need help", "User's name is Sam."),
        ("Hi, my name is Jean-Pierre Dupont.", "User's name is Jean-Pierre Dupont."),
        ("my name is سمير", "User's name is سمير."),
        ("Call me Sam please", "User wants to be called Sam."),
        ("My sister is Lina, she is 12", "User's sister is Lina."),
        ("I plan to move to Canada", "User wants to move to Canada."),
        ("I want to visit Japan", "User wants to visit Japan."),
    ],
)
def test_plain_statements(text, fact):
    assert [found for found, _ in stated_facts(text)] == [fact]


@pytest.mark.parametrize(
    "text",
    [
        "call me tomorrow morning",
        "Call me Monday",
        "my name is not important",
        "my name is spelled wrong",
        "my boss is angry with me",
        "I want to go to sleep",
        "I like the second option better",
        "I love it",
        "I live in fear of deadlines",
    ],
)
def test_other_sentences_state_nothing(text):
    assert list(stated_facts(text)) == []


def test_a_search_result_shows_the_words_that_match():
    message = "Intro words. " * 200 + "The Kyoto hotel is Sakura Inn. " + "More text. " * 200
    part = excerpt(message, "kyoto hotel")
    assert part.startswith("…") and len(part) <= 501
    row = {"content_snippet": part, "conversation_title": "Trip", "role": "user", "rank": 1.0}
    assert "Kyoto hotel is Sakura Inn" in format_results_for_llm([row], "kyoto hotel")


def test_an_excerpt_prefers_the_place_with_most_words():
    message = "A hotel was mentioned. " + "Filler text. " * 100 + "Our Kyoto hotel was calm."
    assert "Our Kyoto hotel" in excerpt(message, "kyoto hotel")
    assert excerpt("Short message", "message") == "Short message"
    assert excerpt(None, "x") == ""
    assert "photosynthesis" in excerpt("Filler text. " * 100 + "photosynthesis", "synthesis")

"""Text PostgreSQL refuses must never cost the user an answer."""

import json
import uuid

import pytest
from sqlalchemy import event

from app.db.session import engine
from app.db.storable import clean_parameters, storable_text, to_json


@pytest.mark.parametrize(
    "text, stored",
    [
        ("a\x00b", "ab"),
        ("a\ud83db", "a\ufffdb"),
        ("\ude00", "\ufffd"),
        ("a\ud83d\ude00b", "a😀b"),
        ("été ع 😀 \\u0000 \\ud83d\n\t", "été ع 😀 \\u0000 \\ud83d\n\t"),
        ("", ""),
    ],
)
def test_text_and_json_keep_everything_that_can_be_stored(text, stored):
    assert storable_text(text) == stored
    value = {"blocks": [{text: 1, "output": text, "n": 1.5, "none": None}], "ok": True}
    expected = {"blocks": [{stored: 1, "output": stored, "n": 1.5, "none": None}], "ok": True}
    assert json.loads(to_json(value)) == expected


def test_parameters_of_one_or_many_rows_are_cleaned():
    row = ("a\x00", 1, None, b"\x00", ["x"])
    assert clean_parameters(None, None, "sql", row, None, False) == (
        "sql",
        ("a", 1, None, b"\x00", ["x"]),
    )
    assert clean_parameters(None, None, "sql", [row, row], None, True)[1] == [
        ("a", 1, None, b"\x00", ["x"])
    ] * 2
    assert clean_parameters(None, None, "sql", {"k": "\x00v"}, None, False)[1] == {"k": "v"}
    assert clean_parameters(None, None, "sql", (), None, False) == ("sql", ())


def test_every_query_of_the_app_goes_through_it():
    assert event.contains(engine.sync_engine, "before_cursor_execute", clean_parameters)
    assert engine.dialect._json_serializer is to_json


def test_rows_sent_as_one_statement_stay_one_list():
    number = uuid.uuid4()
    _, values = clean_parameters(None, None, "", (number, "a\x00b", number, "cd"), None, True)
    assert values == (number, "ab", number, "cd")

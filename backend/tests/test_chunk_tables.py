"""Passages keep whole table rows, their column names, every word and real lines."""

import io
import random

import openpyxl
import pytest

from app.services.documents.file_text import workbook_pages
from app.services.retrieval.chunking import split_page

ROWS = [f"Person {n},City {n % 9},{3000 + n}" for n in range(200)]


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_every_part_of_a_csv_has_its_column_names_and_whole_rows(delimiter):
    rows = [row.replace(",", delimiter) for row in ROWS]
    names = delimiter.join(["Name", "City", "Salary"])
    passages = split_page("\n".join([names, *rows]), 500, 100)
    assert len(passages) > 5
    seen = set()
    for passage in passages:
        first, *body = passage.text.split("\n")
        assert first == names
        assert set(body) <= set(rows)
        assert body[-1] == rows[passage.line_end - 2]
        seen |= set(body)
    assert seen == set(rows)


def test_a_sheet_keeps_its_name_and_the_names_under_a_title():
    book = openpyxl.Workbook()
    book.active.title = "Staff"
    book.active.append(["Team list 2026"])
    book.active.append(["Name", "City", "Salary"])
    for row in ROWS:
        book.active.append(row.split(","))
    file = io.BytesIO()
    book.save(file)
    passages = split_page(workbook_pages(file.getvalue())[0], 500, 100)
    assert "Team list 2026" in passages[0].text
    for passage in passages[1:]:
        assert passage.text.startswith("# Sheet: Staff\nName,City,Salary\nPerson ")


def test_a_table_inside_a_text_gives_its_names_only_to_its_own_rows():
    table = ["| Item | Price |", "| --- | --- |", *(f"| Thing {n} | {n} DH |" for n in range(60))]
    text = "Our prices follow.\n\n" + "\n".join(table) + "\n\n" + "They include tax. " * 40
    passages = split_page(text, 400, 80)
    for passage in passages:
        if "| Thing" in passage.text:
            assert passage.text.count("| Item | Price |\n| --- | --- |") == 1
        else:
            assert "| Item" not in passage.text
    assert not passages[-1].text.startswith("|")


@pytest.mark.parametrize(
    "text",
    [
        "In 2025, sales grew, costs fell, and we hired.\n" * 30,
        "Rent is 1,250 euros.\nFood is 1,100 euros.\nTotal is 2,350 euros.\n" * 12,
        "- eggs, milk\n- bread; butter\n- tea\n" * 20,
    ],
)
def test_sentences_with_commas_are_not_a_table(text):
    for passage in split_page(text, 200, 40):
        assert passage.text in text  # nothing was added in front


def test_line_numbers_are_those_of_the_page():
    text = "Title\n\nOne. Two. Three. Four.\n\nFifth line here.\n\nSixth."
    found = [(passage.line_start, passage.line_end) for passage in split_page(text, 30, 6)]
    assert found == [(1, 3), (3, 5), (7, 7)]


@pytest.mark.parametrize("seed", range(20))
def test_no_word_is_lost_or_cut(seed):
    rng = random.Random(seed)
    words = [f"w{n}" for n in range(1500)]
    text = "".join(
        word + rng.choice([" ", " ", " ", ". ", "\n", "\n\n", ", ", "؟ ", "\t"]) for word in words
    )
    passages = split_page(text, rng.choice([120, 500, 1000]), rng.choice([0, 24, 100]))
    found = {word.strip(".,؟") for passage in passages for word in passage.text.split()}
    assert found == set(words)
    lines = text.split("\n")
    for passage in passages:
        part = "\n".join(lines[passage.line_start - 1 : passage.line_end])
        assert passage.text in part


def test_a_word_longer_than_a_passage_is_still_kept():
    assert "".join(p.text for p in split_page("x" * 1000, 300, 0)) == "x" * 1000

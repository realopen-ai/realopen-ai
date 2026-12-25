"""Markdown as models write it, in the Word file and in the PDF."""

import html
import re

import pytest
from docx import Document
from docx.oxml.ns import qn

from app.services.artifacts import report_gen
from app.services.artifacts.report_markdown import block_text, markdown_blocks, markdown_to_html


def word(tmp_path, body):
    path = tmp_path / "report.docx"
    report_gen._generate_docx(f"# Title\n\n{body}", path)
    return Document(str(path))


def body_texts(doc):
    texts = [paragraph.text for paragraph in doc.paragraphs]
    return texts[texts.index("") + 1 :]


def test_a_list_or_table_right_under_a_sentence_is_kept():
    html = markdown_to_html(
        "Key points:\n- one\n- two\n\nTotals:\n\n| a | b |\n|---|---|\n| 1 | 2 |"
    )
    assert html.count("<li>") == 2 and "<table>" in html
    assert "- one" not in html


def test_nested_lists_keep_their_levels(tmp_path):
    body = "- A\n  - B\n    - C\n\n1. One\n   1. Inner\n2. Two"
    doc = word(tmp_path, body)
    styles = {p.text: p.style.name for p in doc.paragraphs}
    assert [styles[name] for name in "ABC"] == ["List Bullet", "List Bullet 2", "List Bullet 3"]
    assert styles["Inner"] == "List Number 2" and styles["Two"] == "List Number"
    assert markdown_to_html(body).count("<ul>") == 3


def test_each_numbered_list_starts_at_its_own_number(tmp_path):
    doc = word(tmp_path, "1. A\n2. B\n\nText\n\n1. C\n\nText\n\n4. D")
    numbers = {
        p.text: p._p.pPr.numPr.numId.val for p in doc.paragraphs if p.style.name == "List Number"
    }
    assert numbers["A"] == numbers["B"]
    assert len({numbers["A"], numbers["C"], numbers["D"]}) == 3
    lists = {num.numId: num for num in doc.part.numbering_part.element.num_lst}
    start = next(lists[numbers["D"]].iter(qn("w:startOverride")))
    assert start.get(qn("w:val")) == "4"


def test_links_are_real_links(tmp_path):
    doc = word(tmp_path, "See [the **full** page](https://example.com/a) or [this](notes.md).")
    paragraph = next(p for p in doc.paragraphs if p.text.startswith("See"))
    assert paragraph.text == "See the full page or this."
    (link,) = paragraph.hyperlinks
    assert (link.text, link.address) == ("the full page", "https://example.com/a")


@pytest.mark.parametrize(
    "markdown,text",
    [
        ("5 * 3 * 2 = 30", "5 * 3 * 2 = 30"),
        (r"Price \*without\* tax", "Price *without* tax"),
        ("***Both*** and ~~old~~", "Both and old"),
        ("One\ntwo", "One two"),
        ("R&amp;D <b>team</b><!-- note -->", "R&D team"),
        ("- [x] Done", "☑ Done"),
        ("#### Detail", "Detail"),
        ("[1] First\n[2] Second", "[1] First\n[2] Second"),
    ],
)
def test_text_is_neither_changed_nor_left_raw(tmp_path, markdown, text):
    assert text in body_texts(word(tmp_path, markdown))


def test_table_cells(tmp_path):
    doc = word(tmp_path, "| A | B |\n|:--|--:|\n| x \\| y | **1**<br>2 |\n| z |")
    (table,) = doc.tables
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["A", "B"],
        ["x | y", "1\n2"],
        ["z", ""],
    ]
    assert table.cell(1, 1).paragraphs[0].alignment == 2


def test_headings_in_code_and_ampersands_in_the_contents(tmp_path):
    body = "## R&D\nText\n\n```\n## Not a heading\n```"
    entries = report_gen._extract_toc_entries(markdown_to_html(body))
    assert [text for _level, _anchor, text in entries] == ["R&D"]
    texts = [p.text for p in word(tmp_path, body).paragraphs]
    assert texts.count("R&D") == 2 and texts.count("## Not a heading") == 1


def test_html_of_a_model_cannot_load_files():
    html = markdown_to_html('<img src="file:///etc/passwd"> <style>p{}</style>\n\n<iframe src="x">')
    assert "<img" not in html and "<style" not in html and "<iframe" not in html


def test_repeated_titles_have_their_own_anchor():
    html = markdown_to_html("## Results\n\n## Results\n\n## النتائج")
    assert 'id="results"' in html and 'id="results-2"' in html and 'id="النتائج"' in html


def test_table_columns_follow_the_reading_direction():
    html = markdown_to_html("| A | B |\n|:--|--:|\n| 1 | 2 |")
    assert html.count("text-align:start") == 2 and html.count("text-align:end") == 2


@pytest.mark.parametrize(
    "markdown, address",
    [
        ("See https://example.com/a.", "https://example.com/a"),
        ("(source: https://example.com/a_b_c?x=1&y=2), then", "https://example.com/a_b_c?x=1&y=2"),
        ("- https://en.wikipedia.org/wiki/Tea_(meal)", "https://en.wikipedia.org/wiki/Tea_(meal)"),
        ("| Site |\n|---|\n| http://example.com/ |", "http://example.com/"),
        ("**https://example.com/a**", "https://example.com/a"),
        ("انظر https://example.com/a، ثم", "https://example.com/a"),
    ],
)
def test_plain_addresses_are_links(markdown, address):
    links = re.findall(r'<a href="([^"]*)">([^<]*)</a>', markdown_to_html(markdown))
    assert [(html.unescape(href), html.unescape(text)) for href, text in links] == [(address, address)]


@pytest.mark.parametrize(
    "markdown, links",
    [
        ("`https://example.com`", 0),
        ("```\nhttps://example.com\n```", 0),
        ("https:// and example.com", 0),
        ("[https://example.com](https://example.com/a)", 1),
        ("<https://example.com>", 1),
        ("https://a.com and https://b.com!", 2),
    ],
)
def test_other_text_is_left_alone(markdown, links):
    assert markdown_to_html(markdown).count("<a ") == links


def test_plain_addresses_are_links_in_word(tmp_path):
    doc = word(tmp_path, "1. Tea board, https://example.com/a.")
    (link,) = [link for paragraph in doc.paragraphs for link in paragraph.hyperlinks]
    assert (link.text, link.address) == ("https://example.com/a", "https://example.com/a")
    assert any(p.text == "Tea board, https://example.com/a." for p in doc.paragraphs)


def _table(markdown):
    [table] = [block for block in markdown_blocks(markdown) if block.type == "table"]
    return [
        [block_text(cell) for cell in row.children] for part in table.children for row in part.children
    ]


def test_cells_beyond_the_header_are_kept():
    assert _table("| Item | Cost |\n|---|---|\n| Rent | 900 | paid |\n| Food | 300 |") == [
        ["Item", "Cost", ""],
        ["Rent", "900", "paid"],
        ["Food", "300", ""],
    ]
    assert _table("Item | Cost\n--- | ---\nRent | 900 | paid")[1] == ["Rent", "900", "paid"]
    # An empty cell at the end is no reason for another column.
    assert _table("| A | B |\n|---|---|\n| 1 | 2 | |") == [["A", "B"], ["1", "2"]]


def test_a_pipe_in_code_does_not_end_a_cell():
    assert _table("| Command | Use |\n|---|---|\n| `ps | grep x` | find |") == [
        ["Command", "Use"],
        ["ps | grep x", "find"],
    ]


def test_tables_in_quotes_keep_their_cells():
    [quote] = markdown_blocks("> | A | B |\n> |---|---|\n> | 1 | 2 | 3 |")
    assert "3" in block_text(quote.children[0].children[1].children[0].children[2])


def test_images_show_their_description_and_are_never_loaded():
    page = markdown_to_html("Before ![Sales <2026>](http://localhost:8000/api/x?q=1) after")
    assert "<em>Sales &lt;2026&gt;</em>" in page
    assert "<img" not in page and "localhost" not in page

"""Markdown as models write it, in the Word file and in the PDF."""

import html
import re

import pytest
from docx import Document
from docx.oxml.ns import qn

from app.services.artifacts import report_gen
from app.services.artifacts.report_markdown import (
    block_text,
    inline_text,
    markdown_blocks,
    markdown_to_html,
)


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


def notes_of(markdown):
    """The report as text, with <n> for the marks, and its notes."""
    page = markdown_to_html(markdown)
    body, _, notes = page.partition('<ol class="notes">')
    body = re.sub(r'<sup><a href="#footnote-(\d+)">[^<]*</a></sup>', r"{\1}", body)
    items = re.findall(r'<li id="footnote-\d+">(.*?)</li>', notes, re.DOTALL)
    return html.unescape(re.sub(r"<[^>]+>", "", body)).split("\n"), [
        html.unescape(re.sub(r"<[^>]+>", "", item)).strip() for item in items
    ]


def test_footnotes_are_numbered_and_listed(tmp_path):
    markdown = (
        "Costs fell[^cost] in 2024[^1], see [1].\n[^1]: Smith, *Tea*, https://example.com/a\n"
        "[^cost]: Price list,\n  second line\n\n    More.\n\n## End\n\nAgain[^cost][^1].\n\n"
        "[^extra]: Never used."
    )
    body, notes = notes_of(markdown)
    assert "Costs fell{1} in 2024{2}, see [1]." in body and "Again{1}{2}." in body
    assert notes == ["Price list,\nsecond line\nMore.", "Smith, Tea, https://example.com/a", "Never used."]
    doc = word(tmp_path, markdown)
    paragraph = next(p for p in doc.paragraphs if p.text.startswith("Costs fell"))
    assert paragraph.text == "Costs fell1 in 20242, see [1]."
    assert [run.text for run in paragraph.runs if run.font.superscript] == ["1", "2"]
    assert any(p.text == "Again1, 2." for p in doc.paragraphs)
    listed = [p.text for p in doc.paragraphs if p.style.name in ("List Number", "List Continue")]
    assert listed == [
        "Price list, second line", "More.", "Smith, Tea, https://example.com/a", "Never used."
    ]


def test_notes_stay_under_their_own_heading():
    page = markdown_to_html("Text[^1]\n\n## Notes\n\n- [^1]: One\n- [^2]: Two\n\n## Annex\n\nEnd")
    assert page.index("Notes</h2>") < page.index('<ol class="notes">') < page.index("Annex</h2>")
    assert "<ul>" not in page and "<hr" not in page
    page = markdown_to_html("## Costs\n\n[^1]: One\n\nText[^1]\n\n## Annex\n\nEnd")
    assert page.index("End") < page.index("<hr") < page.index('<ol class="notes">')


def test_each_chapter_can_number_its_own_notes():
    body, notes = notes_of("## A\n\nOne[^1]\n\n[^1]: First\n\n## B\n\nTwo[^1]\n\n[^1]: Second")
    assert "One{1}" in body and "Two{2}" in body
    assert notes == ["First", "Second"]


@pytest.mark.parametrize(
    "markdown",
    ["Text[^1] without a note", "`[^1]`\n\n[^2]: Note", "```\na[^1]\n[^1]: b\n```", "Text [1]\n\n[1] Source"],
)
def test_other_marks_are_not_footnotes(markdown):
    assert "footnote-1" not in markdown_to_html(markdown).partition('<ol class="notes">')[0]
    assert re.search(r"\[\^?1\]", markdown_to_html(markdown))


def test_footnotes_in_titles(tmp_path):
    source = "# Report[^1]\n\n*Study[^1]*\n\n## Costs[^1]\n\nText\n\n[^1]: Note"
    title, subtitle, body = report_gen._parse_title(source)
    assert (title, subtitle) == ("Report", "Study")
    page = markdown_to_html(body)
    assert 'id="costs"' in page
    assert [entry[2] for entry in report_gen._extract_toc_entries(page)] == ["Costs"]
    texts = [p.text for p in word(tmp_path, body).paragraphs]
    assert "Costs" in texts and "Costs1" in texts


def shown(markdown):
    """A paragraph as text, with ^{ } and _{ } for raised and lowered parts."""
    page = markdown_to_html(markdown).strip().removeprefix("<p>").removesuffix("</p>")
    page = re.sub(r'<span class="formula">(.*?)</span>', r"\1", page)
    page = re.sub(r"<sup>(.*?)</sup>", r"^{\1}", page)
    return html.unescape(re.sub(r"<sub>(.*?)</sub>", r"_{\1}", page))


@pytest.mark.parametrize(
    "markdown, text",
    [
        ("$E = mc^2$", "E = mc^{2}"),
        (r"$\alpha \leq 2\pi r$ and $H_2O$", "α ≤ 2πr and H_{2}O"),
        (r"\(a_1 * b_2 * c\)", "a_{1} * b_{2} * c"),
        ("$n$ and the $k$-means of $f(x)$", "n and the k-means of f(x)"),
        (r"$10^{-6}$, $90^\circ$, $\bar{x}$", "10^{−6}, 90°, x̄"),
        (r"$F_{net} = \sum_{i=1}^{n} F_i$", "F_{net} = ∑_{i=1}^{n} F_{i}"),
        (r"$$x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}$$", "x = (−b ± √(b^{2} − 4ac))/(2a)"),
        ("$$\na\n+ b\n= c\n$$", "a + b = c"),
        (r"\[ \frac{\Delta y}{\Delta t} \to 0 \]", "Δy/Δt → 0"),
        # The meaning must not change without the fraction bar.
        (r"$\frac{a}{b}c + 2\frac{a}{b}$", "(a/b)c + 2(a/b)"),
        (r"$a \div \frac{b}{c}$", "a ÷ (b/c)"),
        (r"$\sin \frac{a}{b}$", "sin (a/b)"),
        (r"${\frac{a}{b}}c$", "(a/b)c"),
        (r"$\sqrt{x}y$", "√(x)y"),
    ],
)
def test_simple_formulas_are_readable(markdown, text):
    assert shown(markdown) == text


@pytest.mark.parametrize(
    "markdown",
    [
        "From $5 and $10 to US$20, or 5$",
        "$5-$10, $5, or US$",
        "cheap ($) to dear ($$$)",
        "($$) and ($$$)",
        "$20 (price=low) in US$",
        "$HOME/$USER with $PATH=$HOME",
        "$total = $price * $qty",
        "$user_name$ and $x_max$",
        "$5_000 and $6_000",
        # Too complex for one line of text.
        r"$\begin{pmatrix} a & b \\ c & d \end{pmatrix}$",
        r"$1\frac{1}{2}$",
        r"$\sqrt{x}^2$",
        r"$\mathcal{L}_{a} * x * y_{b}$",
    ],
)
def test_prices_and_complex_formulas_stay_as_typed(markdown):
    assert shown(markdown) == markdown


def test_formulas_leave_code_and_escaped_brackets_alone():
    assert shown("`$x^2$`") == "<code>$x^2$</code>"
    assert markdown_to_html("```\n$$\nx^2\n$$\n```").count("$$") == 2
    assert shown(r"\[1\] Source \(see below\) \$5 and \$6") == "[1] Source (see below) $5 and $6"


def test_formulas_in_word_titles_and_slides(tmp_path):
    doc = word(tmp_path, "## Area $r^2$\n\nWater is $H_2O$.\n\n| A |\n|---|\n| $x^2$ |")
    paragraph = next(p for p in doc.paragraphs if p.text == "Water is H2O.")
    assert [run.text for run in paragraph.runs if run.font.subscript] == ["2"]
    assert [p.text for p in doc.paragraphs].count("Area r²") == 2
    assert doc.tables[0].cell(1, 0).text == "x2"
    entries = report_gen._extract_toc_entries(markdown_to_html("## Area $r^2$"))
    assert entries[0][2] == "Area r²"
    assert inline_text("$x_1 + e^{-kt}$ costs $5, the 1<sup>st</sup> m<sup>2</sup>") == (
        "x₁ + e^(−kt) costs $5, the 1st m²"
    )


def test_wide_tables_stay_on_the_page(tmp_path):
    names = "Responsibility Communication Infrastructure Sustainability Transformation".split() * 2
    row = "| " + " | ".join(names) + " |\n"
    wide = row + "|" + "---|" * 10 + "\n" + row
    page = markdown_to_html(f"{wide}\n| A | Text |\n|---|---|\n| 1 | {'some words ' * 20} |")
    assert page.count('<table class="wide">') == 1 and page.count("<table>") == 1
    widths = [float(width) for width in re.findall(r"width:([\d.]+)%", page)]
    assert len(widths) == 10 and sum(widths) == pytest.approx(100, abs=1)

    doc = word(tmp_path, f"| N | Text |\n|---|---|\n| 1 | {'some words ' * 20} |\n| 2 | b |")
    (table,) = doc.tables
    number, text = (column.width for column in table.columns)
    section = doc.sections[0]
    assert number < text / 4
    assert number + text <= section.page_width - section.left_margin - section.right_margin
    # The header is repeated on every page of a long table.
    repeated = [row._tr.trPr.find(qn("w:tblHeader")) is not None for row in table.rows]
    assert repeated == [True, False, False]


def test_deep_lists_keep_moving_in(tmp_path):
    doc = word(tmp_path, "- A\n  - B\n    - C\n      - D\n        - E")
    indents = {p.text: p.paragraph_format.left_indent for p in doc.paragraphs}
    assert indents["C"] is None and 0 < indents["D"] < indents["E"]


def test_long_code_starts_under_its_heading():
    page = report_gen._markdown_to_html("```\n" + "x < 1\n" * 60 + "```\n\n```\nshort\n```")
    assert page.count('<pre class="long">') == 1 and page.count("<pre>") == 1


def test_contents_show_the_level_of_each_title():
    entries = report_gen._extract_toc_entries(markdown_to_html("## One\n\n### Two"))
    page = report_gen._build_toc_html(entries)
    assert 'class="lvl2"' in page and 'class="lvl3"' in page
    assert all(f".toc-list li.{name}" in report_gen._PDF_CSS for name in ("lvl2", "lvl3"))


def test_a_note_does_not_hold_the_next_one():
    body, notes = notes_of("Text[^1][^2]\n\n[^1]: One\n\n    [^2]: Two\n\n[^3]: [^4]: Odd")
    assert "Text{1}{2}" in body
    assert notes == ["One", "Two", "[^4]: Odd"]


def test_a_wide_table_keeps_its_amounts_whole():
    header = ["Internationalization"] * 6 + ["Revenue", "Costs"]
    row = ["Telecommunications"] * 6 + ["$1,200,000", "$10,450,000"]
    lines = [header, ["---"] * 8, row]
    markdown = "\n".join("| " + " | ".join(line) + " |" for line in lines)
    table = next(block for block in markdown_blocks(markdown) if block.type == "table")
    assert table.attrs["class"] == "wide"
    *words, revenue, costs = table.meta["shares"]
    # 120 letters fit across the page, and a cell needs the room of 3 around its text.
    assert revenue * 120 >= len("$1,200,000") + 3 and costs * 120 >= len("$10,450,000") + 3
    assert max(words) < costs * 1.3

    # Only amounts, and too many of them: every column still gets its part.
    many = ["$1,200,000,000"] * 12
    lines = [many, ["---"] * 12, many]
    markdown = "\n".join("| " + " | ".join(line) + " |" for line in lines)
    table = next(block for block in markdown_blocks(markdown) if block.type == "table")
    assert all(abs(share - 1 / 12) < 1e-9 for share in table.meta["shares"])


def test_tables_and_code_in_a_list_start_under_their_item(tmp_path):
    table = "| a | b |\n|---|---|\n| 1 | 2 |\n"
    inner = "\n".join(f"  {line}" for line in table.splitlines())
    doc = word(
        tmp_path, f"- One\n\n{inner}\n\n  - Two\n\n    ```\n    code\n    ```\n\nText\n\n{table}\n```\nplain\n```"
    )
    nested, normal = doc.tables[-2:]
    indent = nested._tbl.tblPr.find(qn("w:tblInd"))
    assert indent.get(qn("w:w")) == "360" and normal._tbl.tblPr.find(qn("w:tblInd")) is None
    widths = [sum(column.width for column in item.columns) for item in (nested, normal)]
    assert widths[1] - widths[0] == pytest.approx(18 * 12700, abs=1300)
    indents = {p.text: p.paragraph_format.left_indent for p in doc.paragraphs}
    assert indents["code"].pt == 36 and indents["plain"] is None

    arabic = word(tmp_path, "- البند الأول في القائمة\n\n  ```\n  code\n  ```")
    (code,) = (p.paragraph_format for p in arabic.paragraphs if p.text == "code")
    assert code.right_indent.pt == 18 and code.left_indent is None

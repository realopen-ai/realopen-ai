"""The forms of words that a search compares."""

import pytest

from app.db.models import DocumentChunk
from app.services.retrieval.words import RANKED, stems


@pytest.mark.parametrize(
    ("asked", "written"),
    [
        ("traitement", "Traitements"),
        ("préclampsie", "preclampsie"),  # a scan often loses accents
        ("invoices", "invoice"),
        ("اللجنة", "لجنة"),
        ("النباتات", "نباتات"),
        ("n°42-B", "42 b"),
    ],
)
def test_forms_of_a_word_are_the_same(asked, written):
    assert stems(asked)[:1] == stems(written)[:1] != []


@pytest.mark.parametrize(
    ("one", "other"), [("2024001", "2024002"), ("rent", "rend"), ("lease", "least")]
)
def test_different_words_stay_different(one, other):
    assert stems(one) != stems(other)


def test_a_word_cannot_change_the_query():
    assert stems("rent' | 'x & !y <-> (z):*") == ["rent"]


def test_the_stems_are_saved_with_every_passage():
    column = DocumentChunk.__table__.c.search_words
    assert column.default is not None
    assert column.type.process_bind_param("The Rents", None) == "the rent"


def test_only_ready_documents_in_reach_are_ranked():
    assert RANKED.index("digestion_status = 'ready' {scope}") < RANKED.index("hits AS")

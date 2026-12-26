"""Temporary chats find the passages of attached files by their words."""

import uuid
from collections import Counter

import pytest

from app.services.chat.temporary import Attachment, TemporaryChat
from app.services.retrieval.rag import Chunk
from app.services.retrieval.words import rank, stems


def _chat(*texts):
    chunks = [(uuid.uuid4(), Chunk(text, n, page_number=n)) for n, text in enumerate(texts, 1)]
    item = Attachment(uuid.uuid4(), "file.pdf", b"", False, 0, chunks, len(texts))
    chat = TemporaryChat(uuid.uuid4())
    chat.attachments.append(item)
    return chat, item


FILLER = "Le bail est le contrat de la maison et de la cour."


@pytest.mark.parametrize(
    "question",
    ["Quel est le loyer ?", "loyers", "LOYER:", "le montant de l'loyer"],
)
def test_the_passage_is_found_whatever_the_form_of_the_word(question):
    chat, item = _chat(FILLER, FILLER + " le le le", "Loyer mensuel : 950 euros.")
    found = chat.search(question, 2, document_ids=[item.id])
    assert found[0].page_number == 3
    assert found[0].score > 0


def test_accents_do_not_matter():
    chat, item = _chat(FILLER, "Le préavis est de trois mois.")
    assert chat.search("duree du preavis", 1, document_ids=[item.id])[0].page_number == 2


def test_without_a_match_the_first_passages_are_given():
    chat, item = _chat("one", "two", "three")
    found = chat.search("summarize", 2, document_ids=[item.id])
    assert [source.page_number for source in found] == [1, 2]


def test_a_table_of_contents_comes_after_the_answer():
    titles = ["Loyer", "Charges", "Loyer impayé", "Garage", "Travaux", "Révision du loyer", "Départ"]
    contents = "\n".join(f"{n}. {title}\t\t{n * 4}" for n, title in enumerate(titles, 1))
    chat, item = _chat(contents, "Le loyer est de 950 euros, payable au début du mois.", FILLER)
    found = chat.search("loyer", 3, document_ids=[item.id])
    assert [source.page_number for source in found][:2] == [2, 1]


def test_exact_text_and_other_files_are_still_respected():
    chat, item = _chat("Loyer 950", "Loyer 700")
    assert chat.search("loyer", 5, document_ids=[]) == []
    found = chat.search("loyer", 5, document_ids=[item.id], exact_text="loyer 700")
    assert [source.page_number for source in found] == [2]


def test_a_rare_word_counts_more_than_a_common_one():
    passages = [Counter(stems(text)) for text in ("rent rent", "rent garage", "rent", "rent")]
    scores = rank(passages, {"rent", "garag"})
    assert max(scores) == scores[1]
    assert rank([], {"rent"}) == []

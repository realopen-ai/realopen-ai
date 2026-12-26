"""Search by words: the forms of a word that are compared, and their ranking."""

import math
import re
import unicodedata
from collections import Counter

from sqlalchemy import Text, func, literal_column, type_coerce
from sqlalchemy.types import TypeDecorator


def stems(text: str) -> list[str]:
    """The words of a text, without accents and endings, in any language.

    Endings are cut by length alone. "traitement" then finds "traitements",
    and a scan that lost its accents is still found.
    """
    folded = "".join(
        char
        for char in unicodedata.normalize("NFD", text.lower())
        if not unicodedata.combining(char)
    )
    result = []
    for word in re.findall(r"[^\W_]+", folded):
        if word.startswith("ال") and len(word) > 4:
            word = word[2:]  # the Arabic article is written as part of the word
        if not word.isdigit():
            if len(word) > 4 and word[-1] in "sx" and word[-2] != "s":
                word = word[:-1]
            word = word[: max(5, math.ceil(len(word) * 0.75))]
        if len(word) > 1:
            result.append(word)
    return result


def rank(passages: list[Counter[str]], wanted: set[str]) -> list[float]:
    """Score counted stems like RANKED does, for passages that are not in the database."""
    average = sum(len(passage) for passage in passages) / max(len(passages), 1) or 1
    weights = {}
    for word in wanted:
        having = sum(word in passage for passage in passages)
        weights[word] = math.log(1 + (len(passages) - having + 0.5) / (having + 0.5))
    return [
        sum(
            weight * passage[word] * 2.2
            / (passage[word] + 1.2 * (0.25 + 0.75 * len(passage) / average))
            for word, weight in weights.items()
            if word in passage
        )
        for passage in passages
    ]


class Stems(TypeDecorator):
    """A tsvector column that is given a text and keeps the stems of its words."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else " ".join(stems(value))

    def bind_expression(self, bindvalue):
        return func.to_tsvector(literal_column("'simple'"), type_coerce(bindvalue, self))


# BM25: a word counts more when few passages have it, and a short passage counts
# more than a long one. :words are the quoted stems joined by " | ", :list the
# same stems with spaces between them.
RANKED = """
    WITH scope AS (
        SELECT dc.id, dc.search_words, length(dc.search_words) AS size
        FROM document_chunks dc JOIN documents d ON d.id = dc.document_id
        WHERE d.digestion_status = 'ready' {scope}
    ), hits AS (
        SELECT scope.id, scope.size, word.lexeme, cardinality(word.positions) AS times
        FROM scope, unnest(scope.search_words) AS word
        WHERE scope.search_words @@ CAST(:words AS tsquery)
          AND word.lexeme = ANY(string_to_array(:list, ' '))
    ), spread AS (
        SELECT lexeme, count(*) AS passages FROM hits GROUP BY lexeme
    ), whole AS (
        SELECT count(*) AS passages, greatest(avg(size), 1) AS size FROM scope
    ), ranked AS (
        SELECT hits.id, sum(
            ln(1 + (whole.passages - spread.passages + 0.5) / (spread.passages + 0.5))
            * hits.times * 2.2
            / (hits.times + 1.2 * (0.25 + 0.75 * hits.size / whole.size))
        ) AS rank
        FROM hits JOIN spread USING (lexeme) CROSS JOIN whole
        GROUP BY hits.id
        ORDER BY rank DESC
        LIMIT :lim
    )
    SELECT dc.id, dc.document_id, dc.text, dc.page_number, dc.line_start, dc.line_end,
           dc.chunk_type, dc.image_path, d.filename AS doc_filename, ranked.rank
    FROM ranked
    JOIN document_chunks dc ON dc.id = ranked.id
    JOIN documents d ON d.id = dc.document_id
    ORDER BY ranked.rank DESC
"""

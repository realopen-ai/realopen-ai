"""Ask the tables of a document with SQL.

Document search returns a few passages, so it cannot add up a column or list
every row. This tool shows which tables a document holds, then runs one reading
query over all of their rows.
"""

import asyncio
import time
import uuid
from typing import List, Optional

from app.agent.base import BaseTool, ToolCall, ToolResult, ToolType
from app.services.documents.data_tables import Answer, DataTable, bare, fold, query
from app.services.documents.document_tables import (
    Source,
    readable_sources,
    tables_of,
)

_MAX_TABLES = 12
_MAX_COLUMNS = 30
_MAX_DOCUMENTS = 30
_MAX_CELL = 80
_MAX_KNOWN_VALUES = 20


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        value = round(value, 6)
        value = int(value) if value.is_integer() else value
    text = " ".join(str(value).split()).replace("|", "\\|")
    return text if len(text) <= _MAX_CELL else text[: _MAX_CELL - 1] + "…"


def _markdown(columns: List[str], rows) -> str:
    lines = ["| " + " | ".join(map(_cell, columns)) + " |", "|" + " --- |" * len(columns)]
    return "\n".join(lines + ["| " + " | ".join(map(_cell, row)) + " |" for row in rows])


def _place(table: DataTable) -> str:
    first, last = table.pages
    return f"page {first}" if first == last else f"pages {first}-{last}"


def describe(source: Source, tables: List[DataTable]) -> str:
    """The tables with their columns and first rows, for writing a query."""
    parts = [f"Tables of {source.filename}:"]
    for table in tables[:_MAX_TABLES]:
        columns = []
        for column in table.columns[:_MAX_COLUMNS]:
            kind = f"{column.kind} in {column.unit}" if column.unit else column.kind
            label = f', "{column.label}"' if fold(column.label) != column.name else ""
            columns.append(f"{column.name} ({kind}{label})")
        more = len(table.columns) - _MAX_COLUMNS
        parts.append(
            f'\nTable {table.name} (title "{table.title}"), {_place(table)}, {len(table.rows)} rows\n'
            f"Columns: {', '.join(columns)}{f' and {more} more' if more > 0 else ''}\n"
            + _markdown(
                [column.name for column in table.columns[:_MAX_COLUMNS]],
                [row[:_MAX_COLUMNS] for row in table.rows[:2]],
            )
        )
        parts += [f"Note: {note}" for note in table.notes[:5]]
    if len(tables) > _MAX_TABLES:
        parts.append(f"\n{len(tables) - _MAX_TABLES} more tables are not shown.")
    parts.append(
        "\nIf these columns do not answer the question, search the text of all documents "
        "with rag_search."
    )
    return "\n".join(parts)


def _known_values(tables: List[DataTable], sql: str) -> List[str]:
    """What the text columns of a query hold, for a query that found nothing."""
    asked = bare(sql)
    lines = []
    for table in tables:
        for index, column in enumerate(table.columns):
            if column.kind != "text" or bare(column.name) not in asked:
                continue
            values = list(dict.fromkeys(_cell(row[index]) for row in table.rows if row[index]))
            if values and len(values) <= _MAX_KNOWN_VALUES:
                lines.append(f"Values of {column.name} in {table.name}: {', '.join(values)}")
    if lines:
        lines.append("If the query spelled a value in another way, ask again with these words.")
    return lines


def _result(source: Source, tables: List[DataTable], answer: Answer, sql: str) -> str:
    used = [table for table in tables if table.name in answer.tables]
    where = ", ".join(f"{table.name} ({_place(table)})" for table in used)
    parts = [
        f"Result from {source.filename}, {where or 'no table'}:",
        _markdown(answer.columns, answer.rows) if answer.rows else "No rows match.",
    ]
    # A sum of no rows is empty, a count of them 0.
    if not any(value for row in answer.rows for value in row):
        parts += _known_values(used, sql)
    if len(answer.rows) > 1 and not answer.more:
        parts.append(
            "Do not add up, count or average these rows yourself: that needs its own query."
        )
    if answer.more:
        parts.append(
            f"Only the first {len(answer.rows)} rows are shown. "
            "Count or add up in the query instead of from these rows."
        )
    parts += [f"Note: {note}" for table in used for note in table.notes[:5]]
    return "\n".join(parts)


class QueryTablesTool(BaseTool):
    """Totals, counts, filters and full lists from the tables of a document."""

    name = "query_tables"
    provides_evidence = True
    runs_unloaded = True
    display_name = "Table Queries"
    description = (
        "Ask the tables in the user's documents (Excel, CSV, PDF, Word) with SQL: totals, "
        "averages, counts, the highest or lowest, filters, or every row that matches. "
        "Use it instead of rag_search when the answer needs many rows of a table. "
        "First call it without sql to see the tables and their columns, then with one "
        "SQLite SELECT query. Report its notes, such as values that could not be read."
    )
    tool_type = ToolType.TABLES
    param_aliases = {"query": "sql", "file": "document", "filename": "document"}

    def get_parameters(self) -> dict:
        return {
            "document": {
                "type": "string",
                "description": "Filename or ID of the document. Needed when several have tables.",
            },
            "sql": {
                "type": "string",
                "maxLength": 4000,
                "description": "One SELECT query, with the table and column names that were shown.",
            },
        }

    def get_required_params(self) -> List[str]:
        return []

    async def execute(
        self,
        *,
        document: Optional[str] = None,
        sql: Optional[str] = None,
        conversation_id: Optional[str] = None,
        **kwargs,
    ) -> ToolResult:
        start = time.time()
        sql = (sql or "").strip()
        call = ToolCall(
            id=f"tc-tables-{uuid.uuid4()}",
            type=self.tool_type,
            name=self.name,
            title="Reading tables",
            language="sql",
            code=sql or None,
            started_at=start,
        )

        def done(output: str, success: bool = True) -> ToolResult:
            call.status = "completed" if success else "error"
            call.completed_at = time.time()
            call.output = output
            call.exit_code = 0 if success else 1
            if not success:
                call.error = output
            return ToolResult(
                success=success,
                output=output,
                tool_call=call,
                failure_kind=None if success else "execution",
            )

        try:
            sources = await readable_sources(
                conversation_id, kwargs.get("_attachment_ids"), kwargs.get("_temporary_chat")
            )
            if not sources:
                return done("None of the documents of this chat has a table.")
            source = self._choose(sources, document)
            if source is None:
                names = "\n".join(
                    f"- {item.filename} (ID {item.id})" for item in sources[:_MAX_DOCUMENTS]
                )
                missing = f'No document with tables is called "{document}". ' if document else ""
                return done(f"{missing}Choose one of these documents:\n{names}", not document)
            call.title = f"Reading tables of {source.filename}"
            tables = await tables_of(source)
        except ValueError as error:
            return done(f"The tables could not be read: {error}", False)
        if not tables:
            return done(f"No table was found in {source.filename}. Use rag_search for its text.")
        if not sql:
            return done(describe(source, tables))
        try:
            answer = await asyncio.to_thread(query, tables, sql)
        except ValueError as error:
            return done(f"The query failed: {error}\n\n{describe(source, tables)}", False)
        return done(_result(source, tables, answer, sql))

    @staticmethod
    def _choose(sources: List[Source], wanted: Optional[str]) -> Optional[Source]:
        if not wanted:
            return sources[0] if len(sources) == 1 else None
        name = fold(wanted.strip())
        same = [item for item in sources if name in (str(item.id), fold(item.filename))]
        close = same or [item for item in sources if name and name in fold(item.filename)]
        return close[0] if same or len(close) == 1 else None

"""Read the same named values, such as a date or a total, out of one or more documents."""

import re
import time
import uuid
from typing import List, Optional

from app.agent.base import BaseTool, ToolCall, ToolResult, ToolType
from app.agent.tools.query_tables import _markdown
from app.services.documents.data_tables import fold
from app.services.documents.document_tables import Source, pages_of, readable_sources
from app.services.documents.fields import INSTRUCTIONS, MAX_FIELDS, Found, read_fields
from app.services.inference import model_prefs, providers

MAX_DOCUMENTS = 10
MAX_SECONDS = 600
_ID_LIKE = re.compile(r"\s*[0-9a-fA-F-]{20,}\s*$")
_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def _choose(sources: List[Source], wanted: List[str]) -> tuple:
    """The documents with these names, and the names that fit none or several."""
    chosen, unknown = [], []
    for item in wanted:
        name = fold(item.strip())
        # Models also write "ID:filename".
        ident = _ID.search(name)
        ident = ident.group() if ident else name
        same = [one for one in sources if str(one.id) == ident or fold(one.filename) == name][:1]
        close = same or [one for one in sources if name and name in fold(one.filename)]
        if len(close) == 1:
            chosen += [one for one in close if one not in chosen]
        else:
            unknown.append(item)
    return chosen, unknown


def _report(names: List[str], results: List[tuple]) -> str:
    rows, checks, notes = [], [], []
    for source, found in results:
        if isinstance(found, str):
            notes.append(f"{source.filename} was not read: {found}")
            continue
        row = [source.filename]
        for name in names:
            values = found.values[name]
            # The pages stand below: in the cells they ended up in Excel files.
            row.append("; ".join(value.text for value in values))
            checks += [
                f'- {source.filename}, {name}, page {value.page}: "{value.near}"'
                for value in values
            ]
        rows.append(row)
        notes += [f"{source.filename}: {note}" for note in found.notes]
    parts = []
    if rows:
        parts.append(_markdown(["Document", *names], rows))
        parts.append(
            "An empty cell means that the value was not found. Never fill it with a guess."
        )
    if checks:
        parts.append("Where each value stands, to check that it is the right one:")
        parts.append("\n".join(checks[: MAX_DOCUMENTS * MAX_FIELDS]))
    return "\n\n".join(parts + [f"Note: {note}" for note in notes])


class ExtractFieldsTool(BaseTool):
    """Named values of documents without tables, with the page of each."""

    name = "extract_fields"
    provides_evidence = True
    display_name = "Field Extraction"
    description = (
        "Copy named values out of the user's documents, page by page: for example the date, "
        "number, supplier and total of invoices, or the parties and end date of a contract. "
        "Gives one row per document and the page of each value, and leaves empty what is not there. "
        "Call it once for all documents, also before making an Excel file or report of them. "
        "Use query_tables instead for the rows of a table."
    )
    tool_type = ToolType.FIELDS
    param_aliases = {"document": "documents", "names": "fields"}

    def get_parameters(self) -> dict:
        texts = {"type": "array", "items": {"type": "string", "maxLength": 200}}
        return {
            "fields": {
                **texts,
                "minItems": 1,
                "maxItems": MAX_FIELDS,
                "description": 'The values to copy, such as ["Invoice date", "Total with tax"].',
            },
            "documents": {
                **texts,
                "maxItems": MAX_DOCUMENTS,
                "description": "Filenames. Leave out to read all documents of this chat.",
            },
        }

    def get_required_params(self) -> List[str]:
        return ["fields"]

    async def execute(
        self,
        *,
        fields=None,
        documents=None,
        conversation_id: Optional[str] = None,
        **kwargs,
    ) -> ToolResult:
        call = ToolCall(
            id=f"tc-fields-{uuid.uuid4()}",
            type=self.tool_type,
            name=self.name,
            title="Reading values from documents",
            started_at=time.time(),
        )
        fields = re.split(r"\s*[,;\n]\s*", fields) if isinstance(fields, str) else fields or []
        names = list(dict.fromkeys(" ".join(str(name).split())[:100] for name in fields))
        names = [name for name in names if name]
        if not names or len(names) > MAX_FIELDS:
            return self.invalid_arguments(f"Name 1 to {MAX_FIELDS} fields.", call)
        wanted = [documents] if isinstance(documents, str) else documents or []

        def done(output: str, success: bool = True) -> ToolResult:
            call.status = "completed" if success else "error"
            call.completed_at = time.time()
            call.output = output
            call.error = None if success else output
            return ToolResult(success, output, call, None if success else "execution")

        sources = await readable_sources(
            conversation_id,
            kwargs.get("_attachment_ids"),
            kwargs.get("_temporary_chat"),
            tables=False,
        )
        if not sources:
            return done("This chat has no documents to read.")
        chosen, unknown = _choose(sources, list(map(str, wanted))) if wanted else (sources, [])
        filenames = [source.filename for source in sources]
        # Small models mix up long IDs, so one is shown only where the name is not enough.
        listed = "\n".join(
            f"- {source.filename}"
            + (f" (ID {source.id})" if filenames.count(source.filename) > 1 else "")
            for source in sources[:30]
        )
        mixed_up = unknown and not chosen and all(_ID_LIKE.match(item) for item in unknown)
        if mixed_up and len(sources) <= MAX_DOCUMENTS:
            chosen, unknown = sources, []
        if unknown and not chosen:
            return done(
                f"No single document fits: {', '.join(unknown)}. Choose from:\n{listed}", False
            )
        if len(chosen) > MAX_DOCUMENTS:
            return done(
                f"At most {MAX_DOCUMENTS} documents can be read at once. Name them in "
                f"documents, and call again for the others:\n{listed}",
                False,
            )

        model = (
            kwargs.get("model")
            or kwargs.get("_chat_model")
            or await model_prefs.resolve_task_model("chat")
        )

        async def ask(question: str, schema: dict) -> str:
            response = await providers.chat_once(
                model,
                [
                    {"role": "system", "content": INSTRUCTIONS},
                    {"role": "user", "content": question},
                ],
                format="json" if providers.is_groq_model(model) else schema,
                think=False,
                timeout=180,
                options={"temperature": 0, "num_predict": 1500},
            )
            return response.get("message", {}).get("content", "")

        queue = kwargs.get("_event_queue")
        results: List[tuple] = []
        start = time.monotonic()
        for index, source in enumerate(chosen):
            if time.monotonic() - start > MAX_SECONDS:
                results.append((source, "the time was used up by the other documents. Ask again."))
                continue

            async def progress(completed: int, total: int, index=index, source=source) -> None:
                if queue is None:
                    return
                title = f"Reading {source.filename} ({index + 1}/{len(chosen)})"
                step = {"stage": "batches", "completed": completed, "total": total}
                await queue.put(
                    {
                        "id": kwargs.get("_parent_tool_call_id", call.id),
                        "title": title,
                        "progress": step,
                    }
                )

            try:
                pages = await pages_of(source)
            except ValueError as error:
                results.append((source, str(error)))
                continue
            results.append((source, await read_fields(pages, names, ask, progress)))
        read = any(isinstance(found, Found) for _, found in results)
        report = _report(names, results)
        if unknown:
            report += f"\n\nNo single document fits: {', '.join(unknown)}."
        others = [source.filename for source in sources if source not in chosen]
        if others:
            report += (
                f"\n\nNot read, because documents did not name them: {', '.join(others[:30])}. "
                "If the user asked for all documents, call again for these before going on."
            )
        return done(report, read)

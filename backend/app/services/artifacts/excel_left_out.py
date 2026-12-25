"""Tell the user which items of a request a template left out."""

from typing import Any

MAX_LISTED = 5


def _plain(text: str) -> str:
    # Templates may cut long names and replace commas and quotes.
    return "".join(char for char in text.casefold() if char.isalnum())[:30]


def _names(entries: list, written: str) -> list[str]:
    """The names of the entries: their texts that differ most and are shown."""
    if all(isinstance(entry, str) for entry in entries):
        columns = [entries]
    else:
        rows = [entry for entry in entries if isinstance(entry, dict)]
        columns = [
            [row[key] for row in rows if isinstance(row.get(key), str)]
            for key in dict.fromkeys(key for row in rows for key in row)
        ]
    best: list[str] = []
    for column in columns:
        texts = {
            plain: text.strip()
            for text in column
            if len(text) <= 120 and any(char.isalpha() for char in text) and (plain := _plain(text))
        }
        if len(texts) > len(best) and any(plain in written for plain in texts):
            best = list(texts.values())
    return best


def left_out(params: dict[str, Any], spec: dict[str, Any]) -> list[str]:
    """Names in the lists of *params* that appear nowhere in the workbook."""
    # The separator keeps two neighbouring texts from forming a name.
    texts: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, str):
            texts.append("".join(char for char in value.casefold() if char.isalnum()))

    collect(spec)
    written = "\n".join(texts)
    missing: dict[str, None] = {}
    for value in params.values():
        if isinstance(value, list) and len(value) > 1:
            missing.update(
                (name, None) for name in _names(value, written) if _plain(name) not in written
            )
    return list(missing)


def left_out_warning(names: list[str]) -> str:
    more = len(names) - MAX_LISTED
    return (
        "Not everything fits this template. Left out: "
        + ", ".join(names[:MAX_LISTED])
        + (f" and {more} more." if more > 0 else ".")
    )

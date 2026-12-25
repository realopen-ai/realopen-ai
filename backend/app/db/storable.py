"""Make any text fit for PostgreSQL.

It refuses the null character and half of a surrogate pair. Both come from
model output, scripts, files and web pages, and a single one would otherwise
lose the whole answer, note or memory that holds it.
"""

import json
import re

_REFUSED = re.compile("[\x00\ud800-\udfff]")
_REFUSED_ESCAPE = re.compile(r"\\u(?:0000|d[89a-f])")


def storable_text(value: str) -> str:
    if not _REFUSED.search(value):
        return value
    # Two halves next to each other are joined, and a lone one is marked.
    joined = value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return joined.replace("\x00", "")


def _storable(value):
    if isinstance(value, str):
        return storable_text(value)
    if isinstance(value, dict):
        return {_storable(key): _storable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_storable(item) for item in value]
    return value


def to_json(value) -> str:
    """Serialize a JSON column."""
    text = json.dumps(value)
    # Emoji are written as two halves too, so this only selects what to look at.
    return json.dumps(_storable(value)) if _REFUSED_ESCAPE.search(text) else text


def _row(values):
    if isinstance(values, dict):
        return {
            key: storable_text(item) if isinstance(item, str) else item
            for key, item in values.items()
        }
    return tuple(storable_text(item) if isinstance(item, str) else item for item in values)


def clean_parameters(connection, cursor, statement, parameters, context, executemany):
    """SQLAlchemy's before_cursor_execute event, used with retval=True."""
    if not parameters:
        return statement, parameters
    # Rows added together may also come as one statement with one list of values.
    if executemany and isinstance(parameters[0], (dict, list, tuple)):
        return statement, [_row(row) for row in parameters]
    return statement, _row(parameters)

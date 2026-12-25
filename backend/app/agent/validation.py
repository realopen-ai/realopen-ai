"""Small preflight validator for the JSON Schema subset exposed by our tools.

Application/business validation remains inside each tool. Never rewrite model
arguments or fabricate missing values to get a call to pass.
"""

import json
import re


def split_malformed_items(text, schema):
    """Keep complete objects from a malformed JSON array, and the rest as raw text.

    Raw items still fail validation, so the model corrects only those and
    nothing is guessed. Requires a closed array: a cut-off one may be missing
    items that no diagnostic would mention.
    """
    fields = schema.get("properties")
    text = text.strip()
    if not fields or not (text.startswith("[") and text.endswith("]")):
        return None
    keys = "|".join(map(re.escape, fields))
    # Quotes inside JSON strings are escaped, so this matches real item starts.
    boundary = re.compile(r',\s*(?=\{\s*"(?:' + keys + r')"\s*:)')
    decoder = json.JSONDecoder(strict=False)
    items, position, end = [], 1, len(text) - 1
    while True:
        while position < end and text[position].isspace():
            position += 1
        if position >= end:
            break
        try:
            item, stop = decoder.raw_decode(text, position)
            rest = re.compile(r"\s*(?:,\s*|(?=\]\Z))").match(text, stop)
            if not isinstance(item, dict) or not rest:
                raise ValueError("not one complete item")
            position = rest.end()
        except ValueError:
            following = boundary.search(text, position)
            item = text[position : following.start() if following else end].strip()
            position = following.end() if following else end
        items.append(item)
    if not any(isinstance(item, dict) for item in items):
        return None
    return items if any(isinstance(item, str) for item in items) else None


def restore_list_brackets(text, schema):
    """Put back the "[" that small models forget: "options": "A", "B"].

    Several strings after one key and a "]" are never valid JSON, and can only
    be a list. Only keys that hold a list of strings are looked at.
    """
    fields = schema.get("items", schema).get("properties") or {}
    keys = "|".join(
        re.escape(key)
        for key, field in fields.items()
        if field.get("type") == "array" and field.get("items", {}).get("type") == "string"
    )
    if fields:
        # A list closed and opened again between two items: "}], [{".
        names = "|".join(map(re.escape, fields))
        text = re.sub(
            rf'\}}\s*\]\s*,\s*\[\s*(?=\{{\s*"(?:{names})"\s*:)', "}, ", text
        )
    if not keys:
        return text
    string = r'"(?:[^"\\]|\\.)*"'
    # The closing one: "options": ["A", "B", "answer": ...
    text = re.sub(
        rf'(?<!\\)("(?:{keys})"\s*:\s*\[\s*{string}(?:\s*,\s*{string})*?)'
        rf'(?=\s*,\s*"(?:{"|".join(map(re.escape, fields))})"\s*:)',
        r"\1]",
        text,
    )
    return re.sub(
        rf'(?<!\\)("(?:{keys})"\s*:\s*)(?={string}(?:\s*,\s*{string})+\s*\])', r"\1[", text
    )


def normalize_structured_arguments(value, schema):
    """Decode only valid JSON where the declared type is an array/object.

    Some providers/models encode nested values as JSON strings. This is an
    encoding normalization, not a content repair: malformed JSON stays as text
    and fails validation, scalars are never coerced, and the original call
    remains in the transcript.
    """
    if isinstance(value, str) and schema.get("type") in ("array", "object"):
        try:
            decoded = json.loads(value)
        except ValueError:
            repaired = restore_list_brackets(value, schema)
            try:
                # Line breaks inside texts are common, and harmless.
                decoded = json.loads(repaired, strict=False)
            except ValueError:
                decoded = None
                if schema["type"] == "array":
                    decoded = split_malformed_items(repaired, schema.get("items", {}))
            if decoded is None:
                return value
        if (schema["type"] == "array" and isinstance(decoded, list)) or (
            schema["type"] == "object" and isinstance(decoded, dict)
        ):
            value = decoded
    if isinstance(value, dict):
        return {
            key: normalize_structured_arguments(
                item, schema.get("properties", {}).get(key, {})
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            normalize_structured_arguments(item, schema.get("items", {}))
            for item in value
        ]
    return value


def argument_errors(value, schema, path="arguments"):
    return [
        f"{path}{''.join('.' + str(part) for part in issue['path'])}: {issue['message']}"
        for issue in argument_issues(value, schema)[:8]
    ]


def argument_issues(value, schema, path=(), *, fields=None):
    """Return exact typed field locations; never reconstruct paths from prose.

    *fields* describes the properties when *schema* only states a condition.

    Every issue is returned, so a correction round can ask for all of them.
    """
    errors = []

    def issue(message, parts=path):
        return {"path": list(parts), "message": message}

    if "not" in schema and not argument_issues(value, schema["not"], path):
        errors.append(issue(f"matches forbidden schema {json.dumps(schema['not'])}"))
    types = {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "null": lambda v: v is None,
    }
    expected = schema.get("type")
    names = [expected] if isinstance(expected, str) else expected or []
    if names and not any(types.get(name, lambda _: True)(value) for name in names):
        error = f"expected {' or '.join(names)}, got {type(value).__name__}"
        if isinstance(value, str) and expected in ("array", "object"):
            try:
                json.loads(value)
            except ValueError as exc:
                error += f"; JSON decoding failed: {exc}"
        return [issue(error)]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(issue(f"allowed values are {json.dumps(schema['enum'])}"))
    if isinstance(value, dict):
        required = schema.get("required", [])
        for key in required:
            if key not in value:
                # Say what belongs there: small models otherwise repeat the call.
                hint = (fields or schema.get("properties", {})).get(key, {})
                hint = hint.get("description")
                errors.append(
                    issue(
                        "required field is missing" + (f" ({hint})" if hint else ""),
                        (*path, key),
                    )
                )
        for key, field in schema.get("properties", {}).items():
            if key in value and not (value[key] is None and key not in required):
                errors.extend(argument_issues(value[key], field, (*path, key)))
        # Conditional requirements (e.g. MC answers versus short answers).
        for condition in schema.get("allOf", []):
            if not argument_issues(value, condition.get("if", {}), path):
                errors.extend(
                    argument_issues(
                        value,
                        condition.get("then", {}),
                        path,
                        fields=schema.get("properties"),
                    )
                )
    if isinstance(value, list):
        for constraint, op in (
            ("minItems", lambda n: len(value) < n),
            ("maxItems", lambda n: len(value) > n),
        ):
            if constraint in schema and op(schema[constraint]):
                errors.append(
                    issue(f"{constraint}={schema[constraint]}, got {len(value)} items")
                )
        for index, item in enumerate(value):
            errors.extend(
                argument_issues(item, schema.get("items", {}), (*path, index))
            )
    if isinstance(value, str):
        for constraint, op in (
            ("minLength", lambda n: len(value) < n),
            ("maxLength", lambda n: len(value) > n),
        ):
            if constraint in schema and op(schema[constraint]):
                errors.append(issue(f"{constraint}={schema[constraint]}"))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for constraint, op in (
            ("minimum", lambda n: value < n),
            ("maximum", lambda n: value > n),
        ):
            if constraint in schema and op(schema[constraint]):
                errors.append(issue(f"{constraint}={schema[constraint]}"))
    return errors

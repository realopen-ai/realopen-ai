"""Tell the user which items and amounts of a request a template left out."""

from typing import Any, Iterator

from app.services.artifacts.excel_labels import LABELS
from app.services.patterns.timesheet import _DAY_KEYS, _to_hours
from app.services.patterns.utils import to_amount, to_iso_date, to_number, without_accents

MAX_LISTED = 5

# Numbers that the templates calculate with. The totals may also be written as "4 x 90".
_TOTALS = frozenset(
    "amount cost price total value estimated_cost deposit_paid deposit budget_total budget".split()
)
_NUMBERS = _TOTALS | frozenset(
    "unit_price unit_cost quantity qty opening_balance paid_amount purchase_price current_value "
    "average_cost current_price rate hourly_rate hours overtime_hours overtime_multiplier "
    "deductions tax_rate vat_rate discount min_stock have_at_home plus_ones guest_count travelers "
    "probability annual_leave_days carried_over interval_days max_score sets weight payment "
    "monthly_payment current_saved annual_return target_profit".split()
)
_DAYS = frozenset(name for names in _DAY_KEYS for name in names)
_NOTES = {
    "en": "Left out of the calculations, because the value is not a single number: {}.",
    "fr": "Non compté dans les calculs, car la valeur n'est pas un nombre unique : {}.",
    "ar": "لم يُحتسب في العمليات الحسابية لأن القيمة ليست رقمًا واحدًا: {}.",
}


def _plain(text: str) -> str:
    # Templates may cut long names and replace commas and quotes.
    return "".join(char for char in text.casefold() if char.isalnum())[:30]


# Words that the templates replace by their own, such as "Buy" for "achat".
_CHOICES = frozenset("type status direction cycle pay_basis unit condition rsvp".split())


def _names(entries: list, written: str) -> list[str]:
    """The names of the entries: their texts that differ most and are shown."""
    if all(isinstance(entry, str) for entry in entries):
        columns = {"": entries}
    else:
        rows = [entry for entry in entries if isinstance(entry, dict)]
        columns = {
            key: [row[key] for row in rows if isinstance(row.get(key), str)]
            for key in dict.fromkeys(key for row in rows for key in row)
        }
    best: list[str] = []
    for key, column in sorted(columns.items(), key=lambda item: item[0] in _CHOICES):
        if best and key in _CHOICES:
            break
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


def _unread(key: str, value: Any, pattern: str) -> Iterator[str]:
    """The texts of a param that should be a number but hold several: "90 - 120"."""
    if key in ("scores", "responses") and isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            # A score may be written "15/20".
            if isinstance(item, str):
                yield from _unread("quantity", item.split("/")[0], pattern)
    if not isinstance(value, str) or not any(char.isdigit() for char in value):
        return
    if pattern == "timesheet" and without_accents(key) in _DAYS:
        number = _to_hours(value)
    elif key in _NUMBERS:
        number = to_amount(value) if key in _TOTALS else to_number(value)
    else:
        return
    if number is None:
        yield value.strip()[:40]


def _entry_texts(entry: dict) -> list[str]:
    """The texts that can name an entry, the most telling one first."""
    keys = ("name", "item", "description", "provider", "activity", "product", "customer")
    return [
        text.strip()[:60]
        for key in dict.fromkeys((*keys, *entry))
        if key not in _NUMBERS
        and isinstance(text := entry.get(key), str)
        and any(char.isalpha() for char in text)
        and to_iso_date(text) is None
    ]


def add_unread(
    params: dict[str, Any], missing: list[str], pattern: str, language: str = "en"
) -> tuple[list[str], list[str]]:
    """Add the numbers that could not be read to the *missing* names.

    Returns all names to report, and those with such a number: "Ferry (90 - 120)".
    """
    unread: list[str] = []
    for key, value in params.items():
        label = key.replace("_", " ")
        pair = LABELS.get(label.title())
        if pair and language in ("fr", "ar"):
            label = pair[language == "ar"]
        unread += [f"{label} ({text})" for text in _unread(key, value, pattern)]
        for entry in value if isinstance(value, list) else []:
            if not isinstance(entry, dict):
                continue
            found = [text for k, v in entry.items() for text in _unread(k, v, pattern)]
            if not found:
                continue
            names = _entry_texts(entry)
            # A row left out for this number is named once.
            name = next((name for name in names if name in missing), names[0] if names else "")
            missing = [other for other in missing if other != name]
            unread.append(f"{name} ({', '.join(found)})".strip())
    return missing + unread, unread


def unread_note(names: list[str], language: str) -> str:
    """A sentence for the workbook itself, which may be opened without the chat."""
    return _NOTES.get(language, _NOTES["en"]).format(", ".join(names))


def left_out_warning(names: list[str]) -> str:
    more = len(names) - MAX_LISTED
    return (
        "Not everything fits this template. Left out: "
        + ", ".join(names[:MAX_LISTED])
        + (f" and {more} more." if more > 0 else ".")
    )

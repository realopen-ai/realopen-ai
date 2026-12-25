"""Hours of shifts written as times, labels or codes that were not declared."""

import pytest

from app.services.artifacts import excel_gen, excel_recalc
from app.services.documents import libreoffice
from app.services.patterns import PATTERN_BUILDERS
from app.services.patterns.shift_schedule import _shift_hours, coerce_shift_schedule_params


@pytest.mark.parametrize(
    "text, hours",
    [
        ("9-17", 8),
        ("09:00-17:00", 8),
        ("0900-1700", 8),
        ("9am-5pm", 8),
        ("9 a.m. to 5 p.m.", 8),
        ("9h-17h", 8),
        ("9h30 à 17h", 7.5),
        ("9H30 À 17H", 7.5),
        ("22-6", 8),
        ("22:00–06:30", 8.5),
        ("10pm-6am", 8),
        ("10-6am", 8),
        ("9-5", 8),
        ("9-5pm", 8),
        ("9am-5", 8),
        ("1-5pm", 4),
        ("12-5pm", 5),
        ("9pm-12", 3),
        ("12-8", 8),
        ("12:30-5", 4.5),
        ("16-00:00", 8),
        ("9-00:00", 15),
        ("00:00-08:00", 8),
        ("9-12 / 14-18", 7),
        ("9-12, 1-5", 7),
        ("9-12 14-18", 7),
        ("٩-١٧", 8),
        ("من 9 إلى 17", 8),
    ],
)
def test_the_hours_of_a_time_range(text, hours):
    assert _shift_hours(text) == hours


@pytest.mark.parametrize(
    "text", ["", "M", "OFF", "8", "9-", "9-17-5", "25-30", "9:75-17", "9-17 (1h break)", "N1-A", None]
)
def test_other_texts_are_not_time_ranges(text):
    assert _shift_hours(text) is None


def _codes(params):
    result = coerce_shift_schedule_params(params)
    return {code: hours for code, _, hours in result["shift_codes"]}, result["staff"]


def test_a_range_in_the_declared_code_gives_its_hours():
    codes, _ = _codes(
        {
            "shift_codes": {
                "D": "09:00-17:00",
                "E": {"label": "Evening (14-22)"},
                "L": {"label": "Late", "start": "12:00", "end": "18:00"},
                "S": {"label": "9-17", "hours": 7},
                "9-13": "Short",
                "X1": "Day",
                "X2": "Long day 11h",
                "X3": "Team 5",
            }
        }
    )
    assert codes == {"D": 8, "E": 8, "L": 6, "S": 7, "9-13": 4, "X1": None, "X2": 11, "X3": None}


def test_labels_become_codes_and_unknown_codes_are_listed():
    codes, staff = _codes(
        {
            "staff": [
                {"name": "A", "mon": "Morning", "tue": "off", "wed": "Leave", "thu": "T", "fri": 8}
            ]
        }
    )
    assert staff[0]["days"] == ["M", "O", "LEAVE", "T", "8", None, None]
    # T has no known hours: an empty cell, not a wrong 0
    assert codes == {"M": 8, "E": 8, "N": 10, "O": 0, "LEAVE": 0, "T": None, "8": 8}


def test_every_code_of_the_rota_is_listed():
    staff = [{"name": f"P{i}", "mon": f"{i % 12}:{i:02d}-20"} for i in range(59)]
    codes, people = _codes({"staff": staff})
    assert all(person["days"][0] in codes for person in people)


@pytest.mark.skipif(not libreoffice.is_available(), reason="LibreOffice is not installed")
@pytest.mark.asyncio
async def test_the_calculated_rota(tmp_path, monkeypatch, excel_calculation):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    week = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    rota = {
        "times": (["9-17", "9am-5pm", "9h30 à 17h", "22-6", "9-12 / 14-18", "09:00-17:00"], 46.5),
        "codes": (["NIGHT", "night", "Day", "D", "off", "REST"], 36),
        "wildcards": (["N*", "N?", "~N", "8", "8h", "TRAINING"], 22),
    }
    spec = PATTERN_BUILDERS["shift_schedule"](
        {
            "shift_codes": {
                "NIGHT": {"label": "Night", "hours": 10},
                "D": {"label": "Day", "hours": 8},
                "N*": 1,
                "N?": 2,
                "~N": 3,
            },
            "staff": [{"name": n, **dict(zip(week, days))} for n, (days, _) in rota.items()],
        }
    )
    errors, _ = excel_gen.validate_workbook_spec(spec)
    assert errors == []
    path = tmp_path / "rota.xlsx"
    excel_gen._build_xlsx(excel_gen._normalize_spec(spec), path)
    cells = await excel_recalc.calculate(path)
    assert not [cell for cell, value in cells.items() if excel_recalc.is_error(value)]
    assert [cells["Rota", f"J{row}"] for row in (5, 6, 7)] == [h for _, h in rota.values()]
    assert cells["Rota", "J8"] == sum(h for _, h in rota.values())
    assert cells["Rota", "C8"] == 8 + 10 + 1  # Monday

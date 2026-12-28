"""Reading ``date:``, ``before:`` and ``after:`` values, and filters among words (no database)."""

from datetime import date

import pytest

from . import dates, operators
from .record_filters import FilterProblem


@pytest.mark.parametrize("name, value, expected", [
    ("date", "2024-02", (date(2024, 2, 1), date(2024, 2, 29))),
    ("date", "2025", (date(2025, 1, 1), date(2025, 12, 31))),
    ("date", "2025-3-4", (date(2025, 3, 4), date(2025, 3, 4))),
    ("date", "2025-03..2025-05", (date(2025, 3, 1), date(2025, 5, 31))),
    ("date", "2025..", (date(2025, 1, 1), None)),
    ("before", "2025-03", (None, date(2025, 3, 31))),
    ("after", "2025-03", (date(2025, 3, 1), None)),
    ("date", "statement", (None, None)),
])
def test_periods(name, value, expected):
    assert dates.check(name, value) == expected


@pytest.mark.parametrize("value", [
    "2025-13", "2025-02-29", "march", "25", "2025-01-01-01", "0000", "..", "2025..2024",
    "2025-00", "2025-00-30", "2025-02-00", "2025-00..2025-02",
])
def test_wrong_dates_are_refused(value):
    with pytest.raises(FilterProblem):
        dates.check("date", value)


def test_filters_come_out_of_the_words_cleanly():
    p = operators.parse('late AND person:"A B" AND (x OR y) -date:2025 NOT claim:A1', {"event"})
    assert p.text == "late (x OR y)" and p.problems == [] and p.scopes == [("person", "A B")]
    assert p.excluded == [("date", "2025"), ("claim", "A1")]
    assert p.applied[1] == {"name": "date", "value": "2025", "excluded": True}
    for q in ("person:a OR x", "x OR person:a", "(x person:a)", "( person:a )", "(claim:A1 x)"):
        assert operators.parse(q, set()).problems == [operators.WORDS_ONLY], q
    assert operators.parse("candidate:x update: 3pm", set()).problems == []


def test_words_that_only_leave_something_out():
    assert operators.only_exclusions('NOT draft NOT "old copy"') == 'draft OR "old copy"'
    assert operators.only_exclusions("NOT draft* AND NOT b") == "draft* OR b"
    assert operators.only_exclusions("late NOT draft") is None
    assert operators.only_exclusions("late") is None and operators.only_exclusions("") is None

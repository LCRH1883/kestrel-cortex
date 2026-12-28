"""A date in a declaration must be complete before any reader may say which day it names."""

from datetime import date

import pytest

from .services import date_wording, mention_candidates, suggestion_dates


@pytest.mark.parametrize(("wording", "day"), [
    ("twenty-third of November, two thousand twenty-four", "2024-11-23"),
    ("twenty first day of February, two thousand and fifteen", "2015-02-21"),
    ("FIRST DAY OF DECEMBER TWO THOUSAND", "2000-12-01"),
    ("thirty‑first of October, nineteen hundred and ninety-nine", "1999-10-31"),
    ("July fourth, nineteen eighty six", "1986-07-04"),
    ("seventeenth of September 2009", "2009-09-17"),
    ("June the thirtieth, twenty twenty-five", "2025-06-30"),
    ("twenty-ninth day of February two thousand and twenty", "2020-02-29"),
])
def test_complete_spelled_dates_have_one_reading_and_exact_source_offsets(wording, day):
    original = f"📜 Signed on the {wording}."
    start = original.index(wording)
    mention, = mention_candidates.find_dates(original)
    assert (mention.start, mention.end, mention.written) == (start, start + len(wording), wording)
    assert mention.readings == (day,) and mention.precision == "day"
    exact = date.fromisoformat(day)
    check = date_wording.read(date_wording.plain(original), exact, False)
    assert [(s.start, s.end, s.readings) for s in check.days] == [
        (start, start + len(wording), ((exact.year, exact.month, exact.day),))
    ]
    assert suggestion_dates.compare(exact, original)[0] == suggestion_dates.GIVEN


@pytest.mark.parametrize("text", [
    "The first day of November.", "Twenty-third of November, two thousand ten thousand dollars.",
    "thirty-first of April two thousand and twenty-five", "twenty-ninth of February, two thousand and one",
    "The first of April two thousand dollars became due.", "The first of April two thousand and seven dollars.",
    "Take the first of three boxes in March 2025.", "The officer may first ask two thousand residents.",
    "The twenty-first of May is a holiday.", "The twenty-first of May two thousand and twenty-eleven.",
])
def test_do_not_build_days_out_of_partial_dates_amounts_or_malformed_numbers(text):
    assert not [m for m in mention_candidates.find_dates(text) if m.precision == "day"]


@pytest.mark.parametrize("text", [
    "Leave ran Dec. 20, 2024 – Jan. 6, 2025.", "Dated December 20, 2024-January 6, 2025.",
    "From 20 December 2024 to 6 January 2025.", "20 Dec 2024–6 Jan 2025.",
    "Dec 20th 2024 - Jan 6th 2025.",
])
def test_a_calendar_range_does_not_move_the_second_month_into_the_first_year(text):
    wording = date_wording.read(date_wording.plain(text), date(2025, 1, 6), False)
    assert [w.readings for w in wording.days] == [((2024, 12, 20),), ((2025, 1, 6),)]
    assert suggestion_dates.compare(date(2025, 1, 6), text)[0] == suggestion_dates.GIVEN
    assert suggestion_dates.compare(date(2024, 1, 6), text)[0] != suggestion_dates.GIVEN

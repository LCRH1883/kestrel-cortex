"""The one date rule, and the file and page marks. Pure; made-up dates only."""

from datetime import date, time

import pytest

from .account_marks import source_marks
from .date_compare import compare

VAN, TOR = "America/Vancouver", "America/Toronto"


def d(start, precision="day", end=None, meaning="lasted", qualifier="on", at=None, zone=""):
    return {"precision": precision, "date_start": start and date.fromisoformat(start),
            "date_end": end and date.fromisoformat(end), "range_meaning": meaning, "date_qualifier": qualifier,
            "time": at and time.fromisoformat(at), "timezone": zone}


MARCH, YEAR = d("2024-03-01", "month"), d("2024-01-01", "year")


@pytest.mark.parametrize(("a", "b", "mark", "days", "hint"), [
    # the same, at the same exactness
    (d("2024-03-12"), d("2024-03-12"), "same_date", None, None),
    (MARCH, MARCH, "same_date", None, None),
    (YEAR, YEAR, "same_date", None, None),
    (d("2024-03-12", end="2024-03-14"), d("2024-03-12", end="2024-03-14"), "same_date", None, None),
    # one day is a difference; counted between the nearest days
    (d("2024-03-12"), d("2024-03-13"), "different_date", 1, None),
    (d("2024-03-12"), d("2024-03-26"), "different_date", 14, None),
    (MARCH, d("2024-04-02"), "different_date", 2, None),
    (MARCH, d("2024-02-29"), "different_date", 1, None),
    (YEAR, d("2025-01-01"), "different_date", 1, None),
    (d("2023-12-01", "month"), YEAR, "different_date", 1, None),
    # some day fits both
    (MARCH, d("2024-03-18"), "less_exact", None, None),
    (YEAR, MARCH, "less_exact", None, None),
    (d("2024-03-10", end="2024-03-20"), d("2024-03-15"), "less_exact", None, None),
    (d("2024-03-10", end="2024-03-20", meaning="between"), d("2024-03-15"), "less_exact", None, None),
    (d("2024-03-10", end="2024-03-20"), d("2024-03-21"), "different_date", 1, None),
    # about is never called different; unknown gets no mark
    (d("2024-03-12", qualifier="about"), d("2024-06-01"), "approximate", None, None),
    (d(None, "unknown"), d("2024-03-12"), None, None, None),
    # before and after leave out the day, month or year they name
    (d("2024-03-01", "month", qualifier="before"), d("2024-02-29"), "less_exact", None, None),
    (d("2024-03-01", "month", qualifier="before"), d("2024-03-01"), "different_date", 1, None),
    (d("2024-03-01", "month", qualifier="after"), d("2024-04-01"), "less_exact", None, None),
    (d("2024-03-01", "month", qualifier="after"), d("2024-03-31"), "different_date", 1, None),
    (d("2024-03-01", qualifier="before"), d("2024-03-01", qualifier="before"), "same_date", None, None),
    # two periods that lasted: by start and by end
    (d("2024-03-10", end="2024-03-20"), d("2024-03-10", end="2024-03-22"), "different_date", 2, None),
    (d("2024-03-10", end="2024-03-20"), d("2024-03-25", end="2024-03-30"), "different_date", 5, None),
    (d("2024-03-01", "month", end="2024-05-01"), d("2024-03-10", end="2024-05-20"), "less_exact", None, None),
    # a period and a day somewhere inside a range can both be right
    (d("2024-03-10", end="2024-03-20"), d("2024-03-18", end="2024-03-30", meaning="between"), "less_exact", None, None),
    # times
    (d("2024-03-12", at="09:00", zone=VAN), d("2024-03-12", at="09:30", zone=VAN), "different_time", None, None),
    (d("2024-03-12", at="09:00"), d("2024-03-12", at="09:30"), "different_time", None, None),
    (d("2024-03-12", at="09:00:41"), d("2024-03-12", at="09:00"), "same_date", None, None),
    (d("2024-03-12", at="09:00:41"), d("2024-03-12", at="09:00:42"), "different_time", None, None),
    (d("2024-03-12", at="09:00"), d("2024-03-12"), "less_exact", None, None),
    # both zones known: the moment
    (d("2024-05-07", at="23:30", zone=VAN), d("2024-05-08", at="02:30", zone=TOR), "same_date", None, None),
    (d("2024-05-07", at="23:30", zone=VAN), d("2024-05-08", at="23:30", zone=VAN), "different_date", 1, None),
    # one zone missing: only the days, and never a guess
    (d("2024-05-07", at="23:30", zone=VAN), d("2024-05-08"), "different_date", 1, "check_time_zone"),
    (d("2024-05-07", at="23:30", zone=VAN), d("2024-05-08", at="02:30"), "different_date", 1, "check_time_zone"),
    (d("2024-05-07", at="23:30", zone=VAN), d("2024-05-09"), "different_date", 2, None),
    (d("2024-05-07", at="09:00", zone=VAN), d("2024-05-07", at="12:00"), "less_exact", None, "check_time_zone"),
    # 3 November 2024, 01:30 happens twice in Vancouver (08:30 and 09:30 UTC); either reading may match
    (d("2024-11-03", at="01:30", zone=VAN), d("2024-11-03", at="08:30", zone="UTC"), "same_date", None, None),
    (d("2024-11-03", at="01:30", zone=VAN), d("2024-11-03", at="09:30", zone="UTC"), "same_date", None, None),
    (d("2024-11-03", at="01:30", zone=VAN), d("2024-11-03", at="10:30", zone="UTC"), "different_time", None, None),
    # 10 March 2024: clocks go forward in Vancouver, 03:30 is 10:30 UTC
    (d("2024-03-10", at="03:30", zone=VAN), d("2024-03-10", at="10:30", zone="UTC"), "same_date", None, None),
])
def test_every_row_of_the_rule_both_ways_round(a, b, mark, days, hint):
    expected = {"mark": mark, "days_apart": days, "hint": hint}
    assert compare(a, b) == expected
    assert compare(b, a) == expected


def test_file_and_page_marks():
    def s(anchor, item=1, version=1, start=5, end=5):
        return {"anchor_id": anchor, "item_id": item, "version": version, "page_start": start, "page_end": end}

    assert source_marks([s(1)], [s(1)]) == {"file": None, "page": "shared_passage"}
    assert source_marks([s(1, start=3, end=6)], [s(2, start=6, end=None)]) == {"file": None, "page": "same_page"}
    assert source_marks([s(1)], [s(2, start=9, end=9)]) == {"file": None, "page": None}
    assert source_marks([s(1)], [s(2, version=2)]) == {"file": "different_version", "page": None}
    # The other side also cites the same version: not a different version.
    assert source_marks([s(1), s(3, version=2, start=9)], [s(2, version=2)]) == {"file": None, "page": None}
    assert source_marks([s(1)], [s(2, item=2)]) == source_marks([s(1)], [None]) == {"file": None, "page": None}

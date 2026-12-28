"""A proposed year can be compatible with the text without being written in full."""

from datetime import date

import pytest

from caseorg_core.ai.services import date_wording, suggestion_dates


@pytest.mark.parametrize(("text", "expected"), [
    ("Stamped 13/06/72.", ((1972, 6, 13), (2072, 6, 13))),
    ("Sent 18 May '23.", ((1923, 5, 18), (2023, 5, 18))),
    ("Shipped Jun 4/24.", ((1924, 6, 4), (2024, 6, 4))),
    ("수리일은 03년 9월 17일이다.", ((1903, 9, 17), (2003, 9, 17))),
    ("수리일 99/12/31", ((1999, 12, 31), (2099, 12, 31))),
    ("24. 5. 8. 작성", ((1924, 5, 8), (2024, 5, 8))),
    ("Received 03/04/24", ((1924, 3, 4), (1924, 4, 3), (2024, 3, 4), (2024, 4, 3))),
    ("Dated 29/02/00", ((2000, 2, 29),)),
    ("Dated 29/02/1900", ()),
    ("Returned 2 January 1942.", ((1942, 1, 2),)),
])
def test_short_year_retains_every_possible_day(text, expected):
    for year in (1924, 2001, 2024, 2072):
        words = date_wording.read(date_wording.plain(text), date(year, 5, 8), suggestion_dates.language(text) == "ko")
        assert tuple(day for w in words.days for day in w.readings) == expected
        assert words.impossible == (not expected)


@pytest.mark.parametrize(("text", "day"), [
    ("Returned 17 Sep '25. Replaced on 18 October.", date(2025, 10, 18)),
    ("수리일은 24년 2월 7일. 반품일은 3월 9일이다.", date(1924, 3, 9)),
])
def test_short_year_cannot_supply_the_century_for_a_different_day(text, day):
    assert suggestion_dates.compare(day, text)[0] == suggestion_dates.UNSURE


def test_a_full_year_can_still_supply_the_year_and_a_short_year_can_still_conflict():
    text = "Returned 17 Sep 2025. Replaced on 18 October."
    assert suggestion_dates.compare(date(2025, 10, 18), text)[0] == suggestion_dates.GIVEN
    assert suggestion_dates.compare(date(2025, 9, 17), "Returned 17 Sep '24.")[0] == suggestion_dates.ABSENT
    assert suggestion_dates.compare(date(2024, 3, 4), "Sent 03/04/24.") == (
        suggestion_dates.TWO_WAYS, {"written": "03/04/24", "first": "2024-03-04", "second": "2024-04-03"})


@pytest.mark.parametrize(("day", "text", "answer"), [
    (date(2024, 4, 3), "Signed on 03/04/24, that is 4 March '24.", suggestion_dates.UNSURE),
    (date(2024, 3, 4), "Signed on 03/04/24, that is 4 March '24.", suggestion_dates.GIVEN),
    (date(2024, 3, 4), "Signed on 03/04/24. Serviced 4 March 2019.", suggestion_dates.TWO_WAYS),
    (date(2024, 3, 4), "Signed on 03/04/24. Serviced 4 March 1924.", suggestion_dates.TWO_WAYS),
    (date(1924, 5, 17), "From 15 May '24 to 19 May '24.", suggestion_dates.UNSURE),
    (date(2024, 5, 17), "From 15 May '24 to 19 May '24.", suggestion_dates.UNSURE),
    (date(1994, 5, 17), "From 15 May '24 to 19 May '24.", suggestion_dates.ABSENT),
    (date(2000, 1, 1), "From 31 December '99 to 3 January '00.", suggestion_dates.UNSURE),
    (date(1824, 5, 18), "Paid 18 May '24.", suggestion_dates.UNSURE),
    (date(1824, 5, 18), "Paid 18 May 1924.", suggestion_dates.ABSENT),
    (date(2025, 10, 18), "In 2025 we logged 17 Sep '25 and 18 October.", suggestion_dates.GIVEN),
])
def test_day_order_and_short_ranges_do_not_invent_a_century(day, text, answer):
    assert suggestion_dates.compare(day, text)[0] == answer


def test_short_year_does_not_swallow_a_following_day():
    text = "Filed 17 Sep '25 and 18 October."
    words = date_wording.read(date_wording.plain(text), date(2025, 10, 18), False)
    assert [text[w.start:w.end].rstrip(".") for w in words.days] == ["17 Sep '25", "18 October"]
    assert words.days[-1].readings == ((None, 10, 18),)

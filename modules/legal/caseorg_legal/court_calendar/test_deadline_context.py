"""Verify an English scheduling proposal in its own sentence, including qualifications outside a short quote."""

import pytest

from .deadline_reading import check, check_all, sentences


def read(text, quote=None, day="2027-03-12", clock="", worked=""):
    raw = {"passage": 1, "quote": quote if quote is not None else text, "date": day,
           "time": clock, "worked_out": worked}
    return check(raw, [{"label": "COR-1", "quote": text}], {"COR-1": "2027-03-01"})


@pytest.mark.parametrize("text", [
    "The hearing on 12 March 2027 is cancelled.",
    "The conference set for 12 March 2027 was called off.",
    "The trial listed for 12 March 2027 has been adjourned.",
    "No hearing will take place on 12 March 2027.",
    "Our filing deadline of 12 March 2027 no longer applies.",
    "We withdrew the deadline for 12 March 2027.",
    "The deadline for 12 March 2027 was extended.",
    "The deadline expired on 12 March 2027.",
    "The hearing took place on 12 March 2027.",
    "The trial was originally set for 12 March 2027.",
    "The hearing on 12 March 2027 is postponed until further notice.",
    "The hearing is scheduled for 12 March 2027 or 13 March 2027.",
    "You must file within 7 business days of 12 March 2027.",
    "The hearing is set for 12 March 2027 at 9:45 am.",
    "The hearing is set for 12 March 2027 at 10:63.",
    "The hearing is set for 12 March 2027 at noon.",
])
def test_a_short_quote_must_not_discard_context(text):
    assert read(text, "12 March 2027") is None


def test_a_day_cannot_be_taken_from_inside_another_day():
    assert read("The hearing is set for 12 March 2027.", "2 March 2027", day="2027-03-02") is None
    assert read("Hearing at 19:30 on 12 March 2027.", "9:30 on 12 March 2027", clock="09:30") is None


@pytest.mark.parametrize("clock", ["9:90 am", "19:65", "12:5 pm", "10:30:45", "24:00", "15:30 pm", "2–4 pm",
                                    "9 am or 11 am", "midnight", "9:15 a.m. to 11:30 a.m."])
def test_a_bad_or_indeterminate_time_does_not_become_an_all_day_entry(clock):
    text = f"The hearing is scheduled for 12 March 2027 at {clock}."
    assert not check_all({"passage": 1}, [{"label": "COR-1", "quote": text}], selection=True)


@pytest.mark.parametrize("clock, expected", [
    ("noon", "12:00"), ("12 noon", "12:00"), ("12:00 p.m.", "12:00"),
    ("12:15 am", "00:15"), ("9.15 a.m.", "09:15"), ("09:15", "09:15"), ("16:50", "16:50"),
])
def test_one_visible_time(clock, expected):
    sentence = f"The hearing is set for 12 March 2027 at {clock}."
    assert read(sentence, clock=expected)
    item, = check_all({"passage": 1}, [{"label": "COR-1", "quote": sentence}], selection=True)
    assert item["time"] == expected


@pytest.mark.parametrize("text", [
    "The hearing has been rescheduled to 12 March 2027.",
    "The deadline has been extended to 12 March 2027.",
    "Please respond no later than 12 March 2027.",
    "You must deliver the response not later than 12 March 2027.",
    "The trial is set for 12 March 2027.",
])
def test_direct_new_day_remains_eligible(text):
    assert read(text)
    assert read(text, "12 March 2027")


def test_calculation_must_use_the_same_number_of_days_and_source():
    for text in ("You must respond within 14 days of this letter or within 21 days of service.",
                 "You no longer need to respond within 14 days of this letter.",
                 "You must respond within 14 days of this letter, unless you ask for more time."):
        assert read(text, "within 14 days of this letter", "2027-03-15", worked="14 days") is None
    assert read("You must respond within 14 days of this letter.", "within 14 days of this letter",
                "2027-03-15", worked="14 days")


def test_a_cancelled_hearing_does_not_suppress_a_separate_current_deadline():
    text = "The hearing set for 1 March 2027 is cancelled. Please file by 12 March 2027."
    assert read(text, "12 March 2027")
    selected = sentences([{"quote": text, "label": "COR-1"}])
    assert not check_all({"passage": 1}, selected, selection=True)
    next_item, = check_all({"passage": 2}, selected, selection=True)
    assert next_item["date"] == "2027-03-12"


@pytest.mark.parametrize("text", [
    "The hearing on 12 March 2027\nis cancelled.",
    "The hearing on 12 March 2027. It has been cancelled.",
    "The hearing previously set for 12 March 2027 is no longer on the list.",
    "Please disregard the hearing notice for 12 March 2027.",
    "The trial was moved from 12 March 2027.",
    "The hearing is tentatively set for 12 March 2027, subject to confirmation.",
    "The hearing is set for 12 March 2027 or 13 March.",
    "The hearing is set for 11–12 March 2027.",
    "You must file within seven business days of 12 March 2027.",
    "File within 14 days of service of the notice dated 12 March 2027.",
    "File within 14 days from the date of this letter, dated 12 March 2027.",
    "Please respond before close of business on 12 March 2027.",
    "> The hearing is set for 12 March 2027.",
])
def test_other_qualifiers_or_uncertain_start_dates(text):
    assert read(text, "12 March 2027") is None
    parts = sentences([{"quote": text, "label": "COR-1"}])
    assert all(not check_all({"passage": i}, parts, {"COR-1": "2027-03-01"}, selection=True)
               for i in range(1, len(parts) + 1))


def test_due_day_after_explicit_date_and_direct_hour():
    result = read("Please respond within 11 calendar days after 1 March 2027 at 3 pm.",
                  clock="15:00", worked="11 days")
    assert result and result["worked_out"] == "11 calendar days after 2027-03-01"


def test_same_date_in_a_different_sentence_cannot_supply_the_context():
    text = "The hearing on 12 March 2027 was cancelled. The response is due 12 March 2027."
    assert read(text, "12 March 2027") is None
    assert read(text, "response is due 12 March 2027")["quote"] == "The response is due 12 March 2027."


def test_a_wrapped_time_is_preserved_and_cannot_be_dropped_by_a_short_quote():
    text = "The hearing on 12 March 2027\nat 9 am."
    assert read(text, "12 March 2027") is None
    parts = sentences([{"quote": text, "label": "COR-1"}])
    result, = check_all({"passage": 1}, parts, selection=True)
    assert result["time"] == "09:00"
    assert result["quote"] == "The hearing on 12 March 2027 at 9 am."


@pytest.mark.parametrize("text", [
    "The trial was to be held on 12 March 2027.",
    "Please file within a week of 12 March 2027.",
    "The trial on 12 March 2027 is postponed to next month.",
    "The hearing is set for 12 March 2027. This hearing was cancelled.",
    "The hearing is set for 12 March 2027 at 3pm. Cancelled.",
    "The hearing is on 12 March 2027 at 9 am – 10.",
    "The hearing is on 12 March 2027 at 10.30.",
    "The hearing on 12 March 2027 is tentative.",
])
def test_no_half_range_or_superseded_day_even_when_the_model_selects_the_first_line(text):
    parts = sentences([{"quote": text, "label": "COR-1"}])
    assert not check_all({"passage": 1}, parts, selection=True)


@pytest.mark.parametrize("text", ["Hearing on 12 March 2027 noon.", "The trial is set for 12 March 2027 at noon."])
def test_noon_immediately_after_the_date(text):
    assert read(text, clock="12:00")

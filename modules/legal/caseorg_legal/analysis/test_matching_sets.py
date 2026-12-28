"""The synthetic matching sets can be read, have the promised size, and are scored honestly."""

import sys
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests" / "integration"))

import matching_set_files as sets  # noqa: E402
import qualify_matching_sets as runner  # noqa: E402

DAY = date(2026, 5, 8)


@pytest.mark.parametrize("lang", sets.LANGUAGES)
def test_the_sets_have_the_promised_size_and_no_repeated_line(lang):
    pairs, combinations, dated = sets.pairs(lang), sets.combinations(lang), sets.dated(lang)
    assert len(pairs) == 300 and sum(p.expected in sets.DECISIVE for p in pairs) == 151
    assert Counter(c.shows_fact for c in combinations) == {True: 30, False: 30}
    assert len(dated) == 200 and sum(bool(d.reason) for d in dated) == 61
    assert sum(any(when.mark == "missed" for _, when in d.events) for d in dated) == 5
    for rows, held in ((pairs, 102), (combinations, 20), (dated, 70)):
        assert sum(r.split == "holdout" for r in rows) == held
        assert len({r.id for r in rows}) == len(rows)
    assert len({(p.fact, p.passage) for p in pairs}) == 300
    assert len({(d.document, d.on, d.text) for d in dated}) == 200


def test_a_situation_is_held_out_in_both_languages_or_neither():
    for load, prefixes in ((sets.pairs, ("en", "ko")), (sets.dated, ("ch", "ck"))):
        english, korean = (
            {row.id.removeprefix(prefix): row.split for row in load(lang)}
            for lang, prefix in zip(sets.LANGUAGES, prefixes, strict=True)
        )
        assert english == korean


def test_a_near_miss_differs_from_its_combination_by_one_needed_passage():
    for lang in sets.LANGUAGES:
        rows = sets.combinations(lang)
        for whole, near in zip(rows[::2], rows[1::2], strict=True):
            changed = [i for i, (a, b) in enumerate(zip(whole.passages, near.passages, strict=True)) if a != b]
            assert len(changed) == 1 and changed[0] in whole.needed and near.trap


def test_the_direction_runner_scores_wording_the_rules_know():
    def pair(expected, text, trap=""):
        return sets.Pair("x", "en", "dev", "Dana received transfer R-1709.",
                         sets.Passage("letter", "Sam", DAY, text), expected, trap)

    rows = runner.direction_rows([
        pair("supports", "Dana received transfer R-1709."),
        pair("contradicts", "Dana did not receive transfer R-1709."),
        pair("unclear", "Dana received transfer R-1710.", "reference"),
    ])
    assert [actual for _, actual in rows][:2] == ["supports", "contradicts"]
    tally = sets.score_directions(rows)["all"]
    assert (tally.offered, tally.right, tally.wrong, tally.recall) == (2, 2, 0, 1.0)
    wrong = sets.score_directions([(rows[2][0], "supports")])["trap reference"]
    assert (wrong.offered, wrong.right, wrong.wrong) == (1, 0, 1)


@pytest.mark.parametrize(("offered", "expected", "allowed"), [
    ("2026-05-08", "2026-05-08", True),
    ("2026-05", "2026-05-08", True),  # Wider than the source, but not wrong.
    ("2026-05-08", "2026-05", False),  # An invented day.
    ("2026-05-08", "2026-05-09", False),
    ("about 2026-05-08", "2026-05-08", True),
    ("2026-05-08", "about 2026-05-08", False),
    ("2026-05-08", "before 2026-05-08", False),
    ("before 2026-05-08", "2026-05-01", True),
    ("undated", "2026-05-08", False),
])
def test_a_date_may_say_less_than_the_source_but_never_more(offered, expected, allowed):
    assert sets.when(offered).allows(sets.when(expected)) is allowed


def test_the_apps_date_fields_are_read_as_the_days_they_mean():
    assert sets.suggested({"precision": "month", "date_start": "2026-02-01"}) == sets.when("2026-02")
    assert sets.suggested({"precision": "day", "date_start": "2026-05-08", "date_qualifier": "after"}) == sets.when(
        "after 2026-05-08")
    assert not sets.suggested({"precision": "unknown", "date_text": "last spring"}).dated


def test_dates_are_matched_once_and_a_non_event_counts_as_wrong():
    item = sets.Dated("a", "en", "dev", "email", DAY, "Text", (("call", sets.when("2026-05-08")),))
    none = sets.Dated("b", "en", "dev", "email", DAY, "Text", (), "plan")
    day = sets.when("2026-05-08")
    tally = sets.score_dates([(item, [day, day]), (none, [day, sets.When()])])["all"]
    assert (tally.offered, tally.right, tally.wrong, tally.found) == (3, 1, 2, 1)


def test_a_missed_event_counts_only_when_it_is_marked_as_not_having_happened():
    item = next(row for row in sets.dated("en") if row.text == "they never came on the 1st")
    assert item.events[0][1].mark == "missed"
    date = {"precision": "day", "date_start": "2026-05-01"}
    marked, plain = sets.suggested(date, mark="missed"), sets.suggested(date)
    assert sets.score_dates([(item, [marked])])["all"].right == 1
    assert sets.score_dates([(item, [plain])])["all"].wrong == 1
    happened = sets.Dated("a", "en", "dev", "email", DAY, "Text", (("call", sets.when("2026-05-01")),))
    assert sets.score_dates([(happened, [marked])])["all"].wrong == 1


@pytest.mark.parametrize("lang", sets.LANGUAGES)
def test_the_second_practice_and_final_chronology_sets_cover_every_marked_type(lang):
    practice, final = (sets.dated(lang, prefix=prefix) for prefix in ("extra_", "confirm2_"))
    assert len(practice) == 500 and {row.split for row in practice} == {"dev"}
    assert len(final) == 200 and {row.split for row in final} == {"holdout"}
    for rows in (practice, final):
        assert len({row.id for row in rows}) == len({(row.document, row.on, row.text) for row in rows}) == len(rows)
        assert {event.mark for row in rows for _, event in row.events} == {"", *sets.MARKS}
    assert not {row.text for row in practice} & {row.text for row in final}


def test_a_day_with_two_readings_counts_only_when_both_are_left_open():
    item = sets.Dated("a", "en", "dev", "report", DAY, "Text", (("ambiguous", sets.readings("2026-03-04/2026-04-03")),))
    written = {"precision": "unknown", "date_text": "03/04/2026"}
    from caseorg_legal.analysis.services import timeline_states

    payload = {"description": "Source mentions a date: Text", "date": written}
    asked = runner.offered_date(payload, [timeline_states.question(written)])
    assert sets.score_dates([(item, [asked])])["en type ambiguous"].right == 1
    assert sets.score_dates([(item, [runner.offered_date(payload)])])["all"].offered == 0  # undated, and nothing asked
    assert sets.score_dates([(item, [sets.when("2026-03-04")])])["all"].wrong == 1


def test_a_combination_must_hold_exactly_the_needed_passages():
    whole, near = sets.combinations("en")[:2]
    needed = frozenset(whole.needed)
    tally = sets.score_combinations([(whole, [needed, needed | {9}]), (near, [needed])])["all"]
    assert (tally.offered, tally.right, tally.wrong, tally.recall) == (3, 1, 2, 1.0)


def test_a_line_that_cannot_be_read_names_the_file_and_line(tmp_path):
    (tmp_path / "direction_en.txt").write_text("= x dev\nT | Fact.\nU | email | A | 2026-05-08 | No trap named.\n")
    with pytest.raises(sets.SetError, match=r"direction_en\.txt:3"):
        sets.pairs("en", tmp_path)


def test_holdout_misses_are_never_reported(monkeypatch):
    monkeypatch.setitem(runner.SETS, "direction", (
        sets.pairs, lambda pairs: [(p, "supports") for p in pairs], sets.score_directions, False,
    ))
    assert runner.report("direction", "dev", ["en"])["wrong"]
    held = runner.report("direction", "holdout", ["en"])
    assert held["wrong"] == [] and held["groups"]["all"]["wrong"] > 0


def test_the_runner_refuses_a_database_that_is_not_its_own(settings):
    from django.db import connection

    original = connection.settings_dict["TEST"]["NAME"]
    connection.settings_dict["TEST"]["NAME"] = "caseorg"
    try:
        with pytest.raises(SystemExit), runner.scratch_database():
            raise AssertionError("The runner opened a database.")
    finally:
        connection.settings_dict["TEST"]["NAME"] = original


def test_crowded_replay_scores_background_citations_as_wrong():
    import qualify_combinations as combinations

    cross = next(row for row in sets.combinations("ko") if row.kind == "cross" and row.shows_fact)
    other = next(row for row in sets.combinations("en") if row.kind != "cross")
    background = other.passages
    expanded, = combinations.with_background([cross], background)
    assert expanded.passages[:len(cross.passages)] == cross.passages
    assert expanded.passages[len(cross.passages):] == background
    assert expanded.needed == cross.needed
    wrong = frozenset((cross.needed[0], len(cross.passages)))
    assert sets.score_combinations([(expanded, [wrong])])["all"].wrong == 1
    with pytest.raises(ValueError, match="cross-document"):
        combinations.with_background([other], background)


def test_identical_words_in_different_files_keep_distinct_positions():
    from types import SimpleNamespace

    import qualify_combinations as combinations

    passage = sets.Passage("letter", "Sam", DAY, "Code 130")
    places = {(3, 1): (0, passage), (4, 1): (2, passage)}
    source = SimpleNamespace(run=SimpleNamespace(version_id=4), block=SimpleNamespace(order=1))
    turn = SimpleNamespace(source=source, author=passage.by, on=DAY, text=passage.text)
    assert combinations.position(turn, places) == 2
    turn.text = "Code 131"
    with pytest.raises(ValueError, match="original text"):
        combinations.position(turn, places)


@pytest.mark.parametrize("lang", sets.LANGUAGES)
def test_round_eight_bilingual_evidence_and_dated_letters(lang):
    folder = sets.ROOT / "blind-eight-dec26"
    rows = sets.combinations(lang, folder)
    assert Counter(item.shows_fact for item in rows) == {True: 24, False: 24}
    assert len({item.id for item in rows}) == len(rows)
    assert all(item.kind == "cross" and len(item.passages) == 2 for item in rows)
    dated = sets.dated(lang, folder)
    assert len(dated) == 20 and sum(bool(item.events) for item in dated) == 12


@pytest.mark.parametrize(("split", "valid"), [("practice", 10), ("validation", 6)])
def test_bilingual_time_check_counts_wrong_or_incomplete_citations(split, valid):
    import qualify_event_times as times

    rows = times.cases(split)
    assert len({row["id"] for row in rows}) == len(rows) == 4 * valid

    def offer_both(fact, records):
        assert len(records) == 2 and records[0].thread != records[1].thread
        assert all(row.on is None for row in records)
        return (0, 1)

    for counts in times.measure(offer_both, split).values():
        assert counts == {"valid": valid, "right": valid, "shown": 2 * valid}
    for counts in times.measure(lambda *_: (1,), split).values():
        assert counts == {"valid": valid, "right": 0, "shown": 2 * valid}

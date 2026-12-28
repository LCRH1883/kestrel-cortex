"""A search that is only a date finds that day however it is written."""

import re

import pytest

from caseorg_core.cases.models import Proceeding

from .service import search
from .test_advanced_search import make_text_source, world  # noqa: F401
from .written_dates import WrittenDate, read

DAY = WrittenDate(3, 14, 2026)
WRITTEN = ["14 March 2026", "14th March, 2026", "14th day of March, 2026", "March 14, 2026", "Mar. 14 2026", "2026-03-14",
           "2026. 3. 14.", "2026/03/14", "14/03/2026", "03-14-2026", "2026년 3월 14일", "2026년3월14일"]
NUMBERS_ONLY = re.compile(r"[\d./ -]+")


@pytest.mark.parametrize("text", [*WRITTEN[:2], *WRITTEN[3:], "14 mar 2026", "14 of March 2026"])
def test_one_day_is_read_from_every_form(text):
    assert read(text) == DAY


@pytest.mark.parametrize("text", ["03/04/2026", "2026-02-30", "2026-03", "March 2026", "14", "from 14 March 2026", "EV-0314",
                                  "14 Marches 2026", "2026-03/14", ""])
def test_anything_else_is_searched_as_typed(text):
    assert read(text) is None


def test_days_without_a_year_and_days_that_read_two_ways():
    assert read("March 14") == read("3월 14일") == WrittenDate(3, 14)
    assert read("05/05/2026") == WrittenDate(5, 5, 2026)
    april = read("2026-04-09")
    assert april.pattern.search("on April 9, 2026.") and not april.pattern.search("on 09/04/2026")
    for near in ("114 March 2026", "14 March 20261", "March 14, 2025", "2026-03-141", "2026-13-14"):
        assert not DAY.pattern.search(near), near


@pytest.mark.parametrize("text", [
    "Key K-2026-03-14-B", "File QA/2026/03/14", "2026-03-14-R", "2026-03-14_code",
    "ID.2026.03.14.2", "14-03-2026-A", "2026/03/14/rev", "No. 2026-03-14-30",
])
def test_a_serial_number_is_not_a_calendar_hit(text):
    assert DAY.pattern.search(text) is None


@pytest.mark.parametrize("sep", ["-", "–", "—", " ~ ", " - "])
def test_find_either_endpoint_of_a_date_range_separately(sep):
    text = f"Closed 2026-03-14{sep}2026-03-17."
    for d in ("2026-03-14", "2026-03-17"):
        assert read(d).pattern.search(text).group() == d
    assert DAY.pattern.search(f"14 March 2026{sep}17 March 2026").group() == "14 March 2026"


@pytest.mark.django_db
def test_search_finds_every_form_and_only_that_day(world):  # noqa: F811
    user, proceeding, _client = world
    texts = [f"The parties met on {written} at the site." for written in WRITTEN]
    for number, text in enumerate(texts):
        make_text_source(user, proceeding, f"EV-{3200 + number}", [text])
    make_text_source(user, proceeding, "EV-3299", ["On 15 March 2026 there were 14 people."])
    for asked in ("2026-03-14", "14 March 2026", "2026년 3월 14일", "March 14"):
        hits = search(user, Proceeding.objects.get(pk=proceeding.pk), asked, kinds={"evidence_passage"}, limit=50)["results"]
        found = {WRITTEN[int(h["label"].removeprefix("EV-32"))] for h in hits}
        # Without a year, a number form such as 03-14-2026 is not offered: it names a day of one year.
        assert found == {w for w in WRITTEN if asked != "March 14" or not NUMBERS_ONLY.fullmatch(w)}, asked
        assert all(h["match"] == ["date"] and h["highlights"] for h in hits)
        start, end = hits[0]["highlights"][0]
        assert read(hits[0]["excerpt"][start:end]) or "day of" in hits[0]["excerpt"][start:end]


@pytest.mark.parametrize("text", [
    "14th day of March, 2026", "14-MAR-2026", "Mar-14-2026", "이천이십육년 삼월 십사일", "2026–03–14",
])
def test_complete_date_forms_work_both_as_query_and_in_source(text):
    assert read(text) == DAY
    match = DAY.pattern.search("📅 " + text + "!")
    assert match and match.span() == (2, 2 + len(text))


@pytest.mark.parametrize("query", ["0000-03-14", "March 14, 0000", "20260314", "2026-03/14", "2026-03-14T23:00"])
def test_do_not_expand_a_reference_or_a_specific_time_to_a_whole_day(query):
    assert read(query) is None


@pytest.mark.django_db
def test_date_search_uses_verified_file_words_and_exact_offsets(world):  # noqa: F811
    user, proceeding, _client = world
    examples = [
        ("Sent 2026-03-14T18:02:17Z.", "2026-03-14"),
        ("등록일(YYYYMMDD) 칸에 20260314를 적었다.", "20260314"),
        ("Paid 20260314 in YYYYMMDD format.", "20260314"),
        ("Report 20260314 (year, month, day).", "20260314"),
        ("가입일자 여덟 자리 숫자는 20260314이다.", "20260314"),
        ("이천이십육년 삼월 십사일에 서명했다.", "이천이십육년 삼월 십사일"),
        ("Invoice 14-Mar-2026.", "14-Mar-2026"),
        ("📦 Mar-14-2026.", "Mar-14-2026"),
        ("Batch 20260314. Actual date (YYYYMMDD) 20260314.", "20260314"),
        ("Closed 2026-03-14-2026-03-17.", "2026-03-14"),
        ("Closed 2026-03-12-2026-03-14.", "2026-03-14"),
    ]
    refs = ["접수 제 2026-03-14 호", "Ref. 20260314", "The code was 2026-03/14", "No. 2026-03-14-31",
            "계좌번호 여덟 자리 숫자는 20260314이다.", "신청일 8자리 20260314원",
            "2026-03-14TAB", "2026-03-14.30", "연월일 8자리 20260314원", "열쇠 번호 K-2026-03-14-B"]
    for index, text in enumerate([t for t, _ in examples] + refs):
        make_text_source(user, proceeding, f"EV-{3400 + index}", [text])
    make_text_source(user, Proceeding.objects.get(code="C3"), "EV-3499", [examples[0][0]])
    for q in ("2026-03-14", "이천이십육년 삼월 십사일", "14th day of March, 2026"):
        hits = search(user, proceeding, q, kinds={"evidence_passage"}, limit=50)["results"]
        assert {hit["label"] for hit in hits} == {f"EV-{3400 + i}" for i in range(len(examples))}
        for hit in hits:
            assert hit["match"] == ["date"]
            text, expected = examples[int(hit["label"][3:]) - 3400]
            assert hit["excerpt"] == text
            a = text.rindex(expected)
            assert hit["highlights"] == [[a, a + len(expected)]]


@pytest.mark.django_db
def test_note_title_in_another_date_format_is_found_even_if_the_body_has_no_date(world):  # noqa: F811
    user, proceeding, client = world
    title = "Follow up on 14 March 2026"
    note = client.post("/api/proceedings/C1/drafts", {"title": title, "format": "markdown"}, format="json").json()
    found = search(user, proceeding, "2026-03-14", kinds={"draft"}, include_notes=True)["results"]
    hit, = found
    assert hit["id"] == note["id"] and hit["match"] == ["date"]
    assert hit["excerpt"] == title and hit["highlights"] == [[title.index("14"), len(title)]]


@pytest.mark.django_db
def test_search_spelled_out_days_in_a_file_by_words_or_figures(world):
    user, case, _ = world
    examples = ["twenty-third day of November, two thousand and twenty-four", "November the twenty third, 2024",
                "twenty-third of November, twenty twenty-four", "23 November 2024"]
    wrong = ["twenty-third of November two thousand twenty-five", "November third, two thousand and twenty-four",
             "twenty-third day of November, two thousand and twenty-four dollars"]
    for i, text in enumerate(examples + wrong):
        make_text_source(user, case, f"EV-{7100 + i}", ["🎦 Recorded on the " + text + "."])
    for term in [*examples, "2024-11-23"]:
        hits = search(user, case, term, kinds={"evidence_passage"})["results"]
        assert {hit["label"]: hit["quote"] for hit in hits} == {f"EV-{7100 + i}": s for i, s in enumerate(examples)}


@pytest.mark.django_db
def test_no_verified_date_never_falls_back_to_parts_of_an_identifier(world):
    user, case, client = world
    serial = "열쇠 번호 K-2026-03-14-B"
    version = make_text_source(user, case, "EV-7385", [serial, "March 14 came before the 2026 schedule."])
    item = version.evidence_item
    item.title = serial
    item.save(update_fields=["title"])
    client.post("/api/proceedings/C1/drafts", {"title": serial, "format": "markdown"}, format="json")
    for term in ("2026-03-14", "March 14, 2026"):
        assert not search(user, case, term, kinds=["evidence_passage", "evidence_item", "draft"])["results"]
    # Asking for the actual text can still locate the label.
    assert search(user, case, '"2026-03-14"', kinds=["evidence_passage"])["results"]

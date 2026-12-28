"""Problems that go on, things not done by a day, documents named by date, days with two readings, and clipped notes."""

from types import SimpleNamespace

import pytest

from caseorg_core.chronology.models import Event
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .models import GraphSuggestion
from .services import timeline_discovery as discovery, timeline_states as states
from .services.timeline_dates import clauses
from .services.timeline_more_dates import written
from .services.timeline_notes import joined
from .services.timeline_passages import Earlier, dated_line, relative_line
from .services.timeline_titles import suggestion_title
from .test_evidence_matching import receipt_case  # noqa: F401

WRITTEN = "2026-06-17"  # a Wednesday
NOT_OFFERED = ("Source records a denial or condition:", "Source reports a future date:")


@pytest.fixture(autouse=True)
def switched_on(settings):
    settings.CASEORG_CHRONOLOGY_STATES_LANGUAGES = "en,ko"


def offered(line, written_on=WRITTEN):
    """(kind of day, start, end) for each date the app would offer."""
    rows = list(dated_line(line, written_on)) if written(line) else [row[:2] for row in relative_line(
        line, previous=None, earlier=Earlier(), block=1, written_on=written_on)]
    return [(states.kind_of(label) or "event", value.get("date_start"), value.get("date_end"))
            for value, label in rows if not label.startswith(NOT_OFFERED)]


@pytest.mark.parametrize(("line", "start"), [
    ("The bathroom ceiling has been dripping since May 3, 2026.", "2026-05-03"),
    ("Since May 3, 2026 we have had no access to the yard.", "2026-05-03"),
    ("The rattling began on May 3 and has not stopped.", "2026-05-03"),
    ("no internet since friday", "2026-06-12"),
    ("Boiler out of action since 3 May 2026. Part ordered.", "2026-05-03"),
    ("2026년 5월 3일부터 화장실 천장에서 물이 떨어지고 있습니다.", "2026-05-03"),
    ("2026. 5. 3. 이후 보일러 가동 중단 상태임.", "2026-05-03"),
    ("금요일부터 인터넷이 안 돼", "2026-06-12"),
])
def test_a_problem_that_goes_on_has_a_start_and_no_end(line, start):
    assert offered(line) == [("ongoing", start, None)]


@pytest.mark.parametrize(("line", "day"), [
    ("As of June 5, 2026 the bond had not been returned.", "2026-06-05"),
    ("By June 5, 2026 the roofer had still not started.", "2026-06-05"),
    ("2026년 6월 5일 현재 보증금이 반환되지 않았습니다.", "2026-06-05"),
    ("2026. 6. 5. 기준 허가증 미발급.", "2026-06-05"),
])
def test_a_day_of_checking_is_not_the_day_of_an_event(line, day):
    assert offered(line) == [("notyet", day, None)]


@pytest.mark.parametrize(("line", "day"), [
    ("Under the lease dated March 3, 2026, the tenant must insure the shop.", "2026-03-03"),
    ("I refer to your letter of March 3, 2026.", "2026-03-03"),
    ("2026년 3월 3일자 임대차계약에 따라 임차인은 보험에 가입하여야 합니다.", "2026-03-03"),
])
def test_a_document_named_by_its_date_is_marked_as_a_document(line, day):
    assert offered(line) == [("document", day, None)]


@pytest.mark.parametrize("line", [
    # still waiting, with no day of checking
    "We still have not received the keys.", "To date nobody has replied to our letter.", "서명된 계약서를 아직 받지 못했습니다.", "부품 아직도 안 왔어",
    # standing facts about a business, a member or a rule
    "Our bakery has been open on this street since May 3, 1998.", "She has been a member of the club since May 3, 2011.",
    "저희 가게는 1998년부터 이 자리에서 영업하고 있습니다.",
    # conditions and plans
    "If the keys have not arrived by June 10, 2026, we will cancel.", "The new lease will be dated July 1, 2026.",
    "2026년 6월 10일까지 열쇠가 도착하지 않으면 계약을 취소하겠습니다.", "차기 회의: 2026년 7월 14일 오후 7시.",
    "Do you have a copy of the lease dated March 3, 2026?",
])
def test_no_day_is_offered_for_waiting_standing_facts_plans_and_questions(line):
    assert offered(line) == []


def test_a_problem_that_ended_is_an_ordinary_event():
    assert offered("From May 3, 2026 to May 9, 2026 the lift was out of service.") == [("event", "2026-05-03", "2026-05-09")]
    assert offered("The parts did not arrive until May 5, 2026.")[:1] != [("notyet", "2026-05-05", None)]


def test_a_letter_and_the_day_it_came_are_two_days():
    assert offered("Your letter dated May 4, 2026 reached us on May 7, 2026.") == [
        ("document", "2026-05-04", None), ("event", "2026-05-07", None)]
    # What was done by the letter is an event on its date.
    assert offered("By letter dated May 4, 2026 we cancelled the contract.") == [("event", "2026-05-04", None)]


@pytest.mark.parametrize(("line", "expected"), [
    ("Leak in the plant room between 19 and 21 April 2026.", ("event", "2026-04-19", "2026-04-21")),
    ("i moved out 28 feb", ("event", "2026-02-28", None)),
    ("6/2 철근 12톤 반입.", ("event", "2026-06-02", None)),
    ("그가 돈을 빌려 간 것은 2026년 5월 3일입니다.", ("event", "2026-05-03", None)),
    ("6월 10일에 돈을 보냈는데 영수증은 언제 나오나요?", ("event", "2026-06-10", None)),
])
def test_clipped_and_chatty_wording_gives_the_day_it_says(line, expected):
    assert offered(line) == [expected]


def test_a_second_day_takes_its_year_from_the_first():
    assert offered("저는 2024년 8월 14일 매매계약을 체결하고 9월 2일 장비를 인도받았습니다.") == [
        ("event", "2024-08-14", None), ("event", "2024-09-02", None)]


def test_a_plan_and_the_short_sentence_that_it_failed_stay_together():
    text = "he was supposed to come friday. no show\nWe met on May 3, 2026. It rained."
    assert [part for _, _, part in joined(clauses(text), text)] == [
        "he was supposed to come friday. no show", "We met on May 3, 2026.", "It rained."]


def test_each_language_has_its_own_switch(settings):
    english, korean = "The tap has been leaking since May 3, 2026.", "2026년 5월 3일부터 물이 새고 있습니다."
    settings.CASEORG_CHRONOLOGY_STATES_LANGUAGES = "ko"
    assert [row[0] for row in offered(english)] in ([], ["event"]) and offered(korean)[0][0] == "ongoing"
    settings.CASEORG_CHRONOLOGY_STATES_LANGUAGES = ""
    assert "ongoing" not in [row[0] for row in offered(korean)]


@pytest.mark.parametrize("line", ["The tap has been leaking since May 3, 2026.", "2026년 5월 3일부터 물이 새고 있습니다."])
def test_the_title_says_what_the_day_is(line):
    (value, label), = dated_line(line, WRITTEN)
    name = suggestion_title(SimpleNamespace(payload={"description": label, "date": value}))
    assert name.startswith(label.split("“")[0]) and len(name) <= 80 and states.split(label)[1] == line


def test_a_day_with_two_readings_is_left_for_the_user(user, receipt_case, client):  # noqa: F811
    lines = ["On 03/04/2026 the ceiling fell in.", "The heating has been off since May 3, 2026."]
    run = process(ingest(user, ("\n\n".join(lines) + "\n").encode(), "report.md"))
    assert discovery.discover(user, receipt_case, run) is None
    open_day, ongoing = GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk")
    assert open_day.payload["date"]["precision"] == "unknown" and not open_day.payload["date"].get("date_start")
    assert open_day.unresolved_questions == [
        "The date “03/04/2026” can mean March 4, 2026 or April 3, 2026. Which one is right? Choose it when you accept."]
    assert [s.citations.get().anchor.quote for s in (open_day, ongoing)] == lines
    assert ongoing.unresolved_questions == [] and ongoing.status == GraphSuggestion.Status.PROPOSED and not Event.objects.exists()
    response = client.post(f"/api/proceedings/{receipt_case.code}/analysis/suggestions/{ongoing.local_id}/review",
                           {"revision": ongoing.revision, "action": "accept"}, format="json")
    assert response.status_code == 200, response.content
    event = Event.objects.get()
    assert event.description == f"Ongoing since this date. “{lines[1]}”"
    assert event.date_start.isoformat() == "2026-05-03" and event.date_end is None

    url = f"/api/proceedings/{receipt_case.code}/analysis/suggestions/"
    assert client.get(url + ongoing.local_id).json()["date_choices"] == []
    choices = client.get(url + open_day.local_id).json()["date_choices"]
    assert [choice["label"] for choice in choices] == ["March 4, 2026", "April 3, 2026"]
    response = client.post(f"{url}{open_day.local_id}/review", {
        "revision": open_day.revision, "action": "accept", "edits": {"date": choices[1]["date"]}}, format="json")
    assert response.status_code == 200, response.content
    chosen = Event.objects.exclude(pk=event.pk).get()
    assert (chosen.date_start.isoformat(), chosen.precision, chosen.date_text) == ("2026-04-03", "day", "03/04/2026")


@pytest.mark.parametrize("line", [
    "작성일: 2026-04-14", "작성일: 2026년 4월 14일", "Date: April 14, 2026",  # the document's own date
    "Site trenching ran April 14–10, 2026.",  # backwards, so neither day can be trusted
    "Next meeting: April 14, 2026 at 7 p.m.",
    "2025년 7월 31일까지 원상복구가 이루어지지 않는다면 보증금에서 공제하겠습니다.",
])
def test_not_an_event_even_when_the_source_has_no_date_of_its_own(line):
    assert offered(line, None) == []

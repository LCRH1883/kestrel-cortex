"""What might be wrong with a suggestion: each check found, not found and could not run. Made-up people and text."""

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.ai.models import DocumentTranslation, Proposal, Snippet
from caseorg_core.ai.services import proposals, snippets
from caseorg_core.ai.services import suggestion_checks as checks
from caseorg_core.ai.services.suggestion_checks import FOUND, NOT_RUN, NOTHING, Subject
from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.citations.services import Segment, create_region_anchor, create_text_anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.sync.identity import uuid_for

EN = "Your request of 18 April 2024 for the balcony work remains under review."
KO = "2024년 4월 18일 발코니 공사 신청은 아직 검토 중입니다."


SHIPPED = checks.OFF


@pytest.fixture(autouse=True)
def _every_check_on(monkeypatch):
    """Tested as they work when they are on, also while the app keeps some of them off."""
    monkeypatch.setattr(checks, "OFF", frozenset())


@pytest.fixture
def case(db):
    return Proceeding.objects.create(code="S1", label="Made-up case")


@pytest.fixture
def user(db):
    return get_user_model().objects.create_superuser("checks-reviewer", password="unused-test-password")


def _passage(user, case, text=EN, label="EV-0001", origin="embedded"):
    _, version, _ = make_source(user, case, label, [(text, origin)])
    return create_text_anchor(version=version, segments=[Segment(page=1, start=0, end=len(text))], user=user)


def _reread(version, text):
    """A newer finished reading of the same file."""
    run = ExtractionRun.objects.create(version=version, generation=version.extraction_runs.count() + 1, profile="test",
                                       status=ExtractionRun.Status.READY, page_count=1)
    SourceBlock.objects.create(run=run, order=1, page=1, origin="ocr", text=text, search_text=text)


def _person(case, name):
    party = Party.objects.create(name=name, kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=case, party=party, role=ProceedingParty.Role.WITNESS)
    return party


def _cite(*anchors, **more):
    return tuple({"anchor_id": a.pk, "quote": a.quote, "quote_check": "matches", **more} for a in anchors)


def _of(user, case, *citations, **more):
    out = checks.findings(user, case, [Subject("one", citations=citations, **more)])
    return out["one"]


def _codes(findings):
    return [c.code for c in findings.found]


# ------------------------------------------------------------------ quotes


def test_a_quote_that_could_not_be_compared_is_pointed_out(user, case):
    _, version, _ = make_source(user, case, "EV-0001", [("The crew was on standby.", "embedded")])
    version.extraction_runs.update(status=ExtractionRun.Status.FAILED)  # the file has no text yet
    proposals.create_proposal(
        user, case, kind=Proposal.Kind.CLAIM, title="Standby", payload={"title": "Standby"},
        citations=[{"label": "EV-0001", "version": 1, "page": 1, "quote": "The crew was never told."}],
    )
    row, = proposals.list_proposals(user, case)
    assert "quote_check" not in row["citations"][0] and not row["accept_blocked"]  # nothing says it was not compared
    result = checks.findings(user, case, [checks.from_proposal(row)])[f"proposal:{row['id']}"]
    check, = result.found
    assert (check.code, check.level, check.short) == ("quote_unchecked", "warning", "Quote not compared.")
    assert check.text == "The app could not compare these words with the document. Open it and look for them."


def test_a_compared_quote_is_quiet_and_a_corrected_one_is_a_note(user, case):
    anchor = _passage(user, case)
    fine = _of(user, case, *_cite(anchor))
    assert fine.found == () and "quote" in fine.compared
    corrected = _of(user, case, *_cite(anchor, quote_check="corrected"))
    assert [(c.code, c.level) for c in corrected.found] == [("quote_corrected", "note")]


def test_words_taken_from_the_file_are_not_called_uncompared(user, case):
    anchor = _passage(user, case)
    bare = {"anchor_id": anchor.pk, "quote": anchor.quote}
    result = _of(user, case, bare, words_from_file=True)
    assert result.found == () and "quote" not in result.compared  # and not claimed as compared either


# ------------------------------------------------------------------ dates


@pytest.mark.parametrize(("day", "words", "state", "code"), [
    ("2024-04-18", EN, NOTHING, ""),
    ("2024-04-18", KO, NOTHING, ""),
    ("2024-01-15", EN, FOUND, "date_not_in_words"),
    ("2024-01-15", KO, FOUND, "date_not_in_words"),
    ("2024-04-01", "Work stopped in April 2024.", FOUND, "date_not_in_words"),
    ("2024-04-01", "2024년 4월에 공사가 멈췄다.", FOUND, "date_not_in_words"),
    ("2024-03-04", "We met on 4 March.", FOUND, "date_no_year"),
    ("2024-03-04", "3월 4일에 만났다.", FOUND, "date_no_year"),
    ("2024-03-04", "In 2024 we met on 4 March.", NOTHING, ""),
    ("2024-05-08", "Dated 2024/5/8.", NOTHING, ""),
    ("2024-05-08", "Paid 8 may 2024", NOTHING, ""),
    ("2024-05-09", "On site 9-12 May 2024.", NOTHING, ""),
    ("2024-03-04", "Signed on 03/04/2024.", FOUND, "date_two_ways"),
    ("2024-03-04", "Signed on 03/04/24.", FOUND, "date_two_ways"),
    ("2024-03-04", "Signed on 03/04/2024 (4 May).", FOUND, "date_two_ways"),  # another day settles nothing
    ("2024-03-04", "Signed on 03/04/2024. Built 4 March 2019.", FOUND, "date_two_ways"),
    ("2024-04-13", "Signed on 13/04/24.", NOTHING, ""),
    ("2024-05-08", "24. 5. 8. 작성", NOTHING, ""),  # Korean puts the year first
    ("2024-03-04", "Signed on 03/04/2024, that is 4 March 2024.", NOTHING, ""),
    ("2023-03-04", "Signed on 03/04/2024.", FOUND, "date_not_in_words"),
    # Written in a way the app does not read as a date: it says nothing rather than something false.
    ("2024-05-08", "24. 5. 8. written", NOT_RUN, ""),
    ("2024-05-08", "He called 8 may be late", NOT_RUN, ""),
    ("2024-05-08", "scan_20240508.pdf", NOT_RUN, ""),
    ("2024-05-08", "Call on 5/8 at noon", NOT_RUN, ""),
    ("2024-05-10", "On site 9-12 May 2024.", NOT_RUN, ""),
    ("2024-05-09", "", NOT_RUN, ""),
])
def test_the_date_is_looked_for_in_the_words(day, words, state, code):
    result = checks.written_day(day, [words])
    assert (result.state, result.check.code if result.check else "") == (state, code)


def test_the_date_sentences():
    def text(day, words):
        return checks.written_day(day, [words]).check.text

    assert text("2024-01-15", EN) == (
        "The date 15 January 2024 is not written in the quoted words. Check where it comes from.")
    assert text("2024-03-04", "We met on 4 March.") == "The words give 4 March but no year. Check the year 2024."
    assert text("2024-03-04", "Signed 03/04/2024.") == "“03/04/2024” can mean 4 March 2024 or 3 April 2024."


def test_an_event_without_a_date_says_so_and_a_task_without_one_does_not(user, case):
    anchor = _passage(user, case)
    event = proposals.create_proposal(user, case, kind="event", title="Request", payload={
        "description": "A request was made", "anchor_id": anchor.pk})
    proposals.create_proposal(user, case, kind="task", title="Call", payload={}, citations=[{"anchor_id": anchor.pk}])
    dated = proposals.create_proposal(user, case, kind="event", title="Request", payload={
        "description": "A request was made", "anchor_id": anchor.pk, "date_start": "2024-01-15"})
    task = proposals.create_proposal(user, case, kind="task", title="Reply", payload={"due_date": "2024-04-19"},
                                     citations=[{"anchor_id": anchor.pk}])
    # A synced event keeps only the passage, without its words.
    Proposal.objects.filter(pk=dated.pk).update(citations=[{"anchor_id": anchor.pk}])
    out = checks.findings(user, case, map(checks.from_proposal, proposals.list_proposals(user, case)))
    codes = {key: _codes(result) for key, result in out.items()}
    assert codes.pop(f"proposal:{event.pk}") == ["no_date"]
    assert codes.pop(f"proposal:{dated.pk}") == ["date_not_in_words"]
    assert codes.pop(f"proposal:{task.pk}") == ["date_not_in_words"]
    assert list(codes.values()) == [[]]


def test_a_source_that_was_never_named_is_a_note(user, case):
    named = _passage(user, case)
    proposals.create_proposal(user, case, kind="claim", title="Late", payload={"title": "Late"})
    proposals.create_proposal(user, case, kind="claim", title="Later", payload={"title": "Later"},
                              citations=[{"anchor_id": named.pk}])
    rows = {r["title"]: r for r in proposals.list_proposals(user, case)}
    out = checks.findings(user, case, map(checks.from_proposal, rows.values()))
    assert _codes(out[f"proposal:{rows['Late']['id']}"]) == ["no_source"]
    assert _codes(out[f"proposal:{rows['Later']['id']}"]) == []


# ------------------------------------------------------------------ versions and readings


def test_a_newer_version_is_named_only_when_this_case_may_see_it(user, case):
    anchor = _passage(user, case)
    assert _of(user, case, *_cite(anchor)).found == ()
    item, version, copy = make_source(user, case, "EV-0001", [("Corrected letter.", "embedded")], blob_seed="second")
    assert version.number == 2
    check, = _of(user, case, *_cite(anchor)).found
    assert (check.code, check.text) == ("newer_version", "EV-0001 has a newer version. This suggestion uses version 1.")
    by_label, = _of(user, case, {"label": "EV-0001", "version": 1}).found
    assert by_label.code == "newer_version"
    assert _of(user, case, {"label": "EV-0001", "version": 2}).found == ()
    UseGrant.objects.filter(acquisition=copy).update(status=UseGrant.Status.REVOKED)
    hidden = _of(user, case, *_cite(anchor))
    assert hidden.found == () and "version" in hidden.compared


def test_text_read_again_after_the_passage_was_taken(user, case):
    anchor = _passage(user, case)
    _reread(anchor.version, "Your request of 13 April 2024")
    assert _codes(_of(user, case, *_cite(anchor))) == ["new_reading"]
    DocumentVersion.objects.filter(pk=anchor.version_id).update(kind=DocumentVersion.Kind.CHAT)
    assert _of(user, case, *_cite(anchor)).found == ()  # chats compare their own readings


def test_without_a_finished_reading_the_version_is_not_said_to_be_compared(user, case):
    anchor = _passage(user, case)
    anchor.version.extraction_runs.update(status=ExtractionRun.Status.FAILED)
    result = _of(user, case, *_cite(anchor))
    assert result.found == () and "version" not in result.compared


# ------------------------------------------------------------------ names


@pytest.mark.parametrize(("name", "words", "other"), [
    ("Jordan Lee", "Jordan Lee signed the form.", "Robin Park"),
    ("이서준", "이서준이 서류에 서명했다.", "박민지"),
])
def test_two_people_with_one_recorded_name(user, case, name, words, other):
    anchor = _passage(user, case, words)
    first = _person(case, name)
    alone = _of(user, case, *_cite(anchor))
    assert alone.found == () and "names" in alone.compared
    _person(case, name)
    _person(case, other)
    check, = _of(user, case, *_cite(anchor)).found
    assert check.text == f"2 records in this case have the name “{name}”. Check which one is meant."
    assert _codes(_of(user, case, title=f"{name}?")) == ["same_name"]  # the title counts too
    assert _of(user, case, title=other).found == ()
    ProceedingParty.objects.filter(party=first).delete()  # the other person is no longer in this case
    assert _of(user, case, *_cite(anchor)).found == ()


def test_a_shared_name_inside_a_longer_name_is_not_ambiguous(user, case):
    _person(case, "Jordan")
    _person(case, "Jordan")
    _person(case, "Jordan Lee")
    assert _of(user, case, title="Jordan Lee signed").found == ()
    assert _codes(_of(user, case, title="Jordan signed")) == ["same_name"]


def test_without_recorded_people_names_are_not_said_to_be_compared(user, case):
    assert "names" not in _of(user, case, *_cite(_passage(user, case))).compared


# ------------------------------------------------------------------ numbers in translations


@pytest.mark.parametrize(("original", "translation", "into", "state", "says"), [
    ("합계는 4,500달러입니다.", "The total is $4,500.", "en", NOTHING, ""),
    ("합계는 4,500달러입니다.", "The total is $4500.00.", "en-CA", NOTHING, ""),
    ("합계는 4,500달러입니다.", "The total is $5,400.", "en", FOUND, "4,500"),
    ("합계는 450달러입니다.", "The total is $4,500.", "en", FOUND, "450"),
    ("The total is $4,500 for 215 tiles.", "타일 251장의 합계는 5,400달러입니다.", "ko", FOUND, "4,500 and 215"),
    ("타일 215장의 합계는 450만 원이다. 14일 안에 낸다.", "The total for 251 tiles is 45 million won, due within 41 days.", "en", FOUND,
     "215, 450만 and 14"),
    # Large numbers are compared by value.
    ("합계는 450만 원입니다.", "The total is 4,500,000 won.", "en", NOTHING, ""),
    ("합계는 450만 원입니다.", "The total is 45 million won.", "en", FOUND, "450만"),
    ("합계는 3억 5000만 원입니다.", "The total is 350 million won.", "en", NOTHING, ""),
    ("합계는 이천오백만 원입니다.", "The total is twenty-five million won.", "en", NOTHING, ""),
    ("He owes $15,000.", "그 사람은 1만 5천 달러를 빚졌습니다.", "ko", NOTHING, ""),
    ("He owes $15,000.", "그 사람은 15만 달러를 빚졌습니다.", "ko", FOUND, "15,000"),
    ("The price is $1.2 million.", "가격은 120만 달러입니다.", "ko", NOTHING, ""),
    ("500~700만 원을 냈다.", "She paid 5 to 7 million won.", "en", NOTHING, ""),
    # Dates, times, lengths and fractions in another form.
    ("회의는 14시 45분에 시작했다.", "The meeting started at 2:45 p.m.", "en", NOTHING, ""),
    ("회의는 14시 45분에 시작했다.", "The meeting started at 2:35 p.m.", "en", FOUND, "14시 45분"),
    ("4시 45분에 떠났다.", "She left at a quarter to five.", "en", NOTHING, ""),
    ("24. 11. 23.에 왔다.", "It came on November 23, 2024.", "en", NOTHING, ""),
    ("2024년 11월 23일", "November 23, 2024", "en", NOTHING, ""),
    ("2024년 11월 23일", "November 23, 2023", "en", FOUND, "2024"),
    ("She waited 48 hours.", "이틀을 기다렸습니다.", "ko", NOTHING, ""),
    ("1년 6개월 동안 살았다.", "She lived there for eighteen months.", "en", NOTHING, ""),
    ("30일을 쉬었다.", "He was off for a month.", "en", NOTHING, ""),
    ("이자는 100분의 12이다.", "The interest is 12%.", "en", NOTHING, ""),
    ("50%를 먼저 냈다.", "Half was paid first.", "en", NOT_RUN, ""),
    ("무게는 1.5톤이다.", "It weighs 1,500 kg.", "en", NOTHING, ""),
    # Two digits and decimals: another number of the same unit, or the only one left over.
    ("14일 안에 내야 한다.", "It is due within 41 days.", "en", FOUND, "14"),
    ("농도는 0.8mg이다.", "The concentration is 8 mg.", "en", FOUND, "0.8"),
    ("방에 12명이 있었다.", "There were twelve people in the room.", "en", NOTHING, ""),
    ("65번 문이다.", "It is door sixty-five.", "en", NOTHING, ""),
    # One digit and number words only in such a pair; found again, they do not make "all there".
    ("세 명이 왔다.", "Five people came.", "en", FOUND, "세"),
    ("She called seven times.", "네 번 전화했다.", "ko", FOUND, "seven"),
    ("세 명이 왔다.", "Three people came.", "en", NOT_RUN, ""),
    ("첫 번째 방에 세 명이 있었다.", "There were three people in room one.", "en", NOT_RUN, ""),
    # A number that is there less often may have become another one.
    ("먼저 25%, 다음에 25%, 끝에 50%를 낸다.", "Pay 25% first, then 50% and 50% at the end.", "en", NOT_RUN, ""),
    # Numbers in groups are one number, however they are grouped.
    ("전화 02-555-0142", "Tel. 025550142", "en", NOTHING, ""),
    ("전화 010-4455-6677", "Tel. +82 10 4455 6677", "en", NOTHING, ""),
    ("전화 010-4455-6677", "Tel. 010-4455-6776", "en", FOUND, "010-4455-6677"),
    # Rates, midnight, tenths, halves beside a large number, ages, clauses and teams.
    ("연 2회 점검한다.", "It is inspected twice a year.", "en", NOT_RUN, ""),
    ("주 40시간 일한다.", "She works a forty-hour week.", "en", NOTHING, ""),
    ("6개월마다 48쪽을 낸다.", "48 pages come out twice a year.", "en", NOT_RUN, ""),
    ("0시 15분에 잠들었다.", "He fell asleep fifteen minutes after midnight.", "en", NOTHING, ""),
    ("She came at ten minutes to midnight.", "밤 11시 50분에 왔다.", "ko", NOTHING, ""),
    ("0시 15분에 잠들었다.", "He fell asleep at 1:15 a.m.", "en", FOUND, "0시 15분"),
    ("It left at 0725 hours.", "오전 7시 25분에 떠났다.", "ko", NOTHING, ""),
    ("값이 2할 내렸다.", "The price fell by 20 percent.", "en", NOTHING, ""),
    ("값이 2할 내렸다.", "The price fell by 30 percent.", "en", FOUND, "2할"),
    ("He borrowed half a million dollars.", "50만 달러를 빌렸다.", "ko", NOTHING, ""),
    ("250만 원을 냈다.", "He paid two and a half million won.", "en", NOTHING, ""),
    ("He borrowed half a million dollars.", "5억 달러를 빌렸다.", "ko", FOUND, "half a million"),
    ("80만 원의 절반인 40만 원을 냈다.", "She paid 400,000 won, half of the 800,000.", "en", NOTHING, ""),
    ("만 31세였다.", "He was 31 years of age.", "en", NOTHING, ""),
    ("The victim, aged 31, was at home.", "피해자(31세)는 집에 있었다.", "ko", NOTHING, ""),
    ("만 31세였다.", "He was 13 years old.", "en", FOUND, "31"),
    ("This breaches clause 7.4.", "제7.4조를 어겼다.", "ko", NOTHING, ""),
    ("2인 1조로 순찰한다.", "They patrol in pairs.", "en", NOT_RUN, ""),
    ("80년대 노래다.", "It is a song from the 1980s.", "en", NOTHING, ""),
    ("101동 1502호", "Apt. 101-1502", "en", NOTHING, ""),
    # Too many to compare each with each.
    ("1,234원 " * 600, "KRW 1,234 " * 600, "en", NOT_RUN, ""),
    # Nothing to compare, or a language with number words the app does not know.
    ("숫자가 없다.", "There is no number.", "en", NOT_RUN, ""),
    ("The total is $4,500.", "Le total est de 5 400 $.", "fr", NOT_RUN, ""),
    ("合計は4500円です。これは領収書です。", "The total is 5,400 yen.", "en", NOT_RUN, ""),
    ("", "The total is $4,500.", "en", NOT_RUN, ""),
])
def test_numbers_missing_from_a_translation(original, translation, into, state, says):
    result = checks.missing_numbers(original, translation, into)
    assert result.state == state
    if says:
        assert result.check.text == f"The original has {says}. The translation does not."


def _translation(user, case, version, text, page=None, language="en"):
    p = Proposal.objects.create(
        proceeding=case, kind=Proposal.Kind.TRANSLATION, title="Translation", created_by=user,
        payload={"version_uuid": str(uuid_for(version)), "page": page, "language": language},
        citations=[{"label": version.evidence_item.label, "version": version.number, "page": page}])
    DocumentTranslation.objects.create(proceeding=case, version=version, proposal=p, text=text, made_by=user, page=page,
                                       language=language)
    return p


def test_a_translation_is_compared_with_its_own_page_in_the_newest_reading(user, case, monkeypatch):
    _, version, _ = make_source(user, case, "EV-0001", [("합계는 4,500달러입니다.", "embedded"), ("상자는 215개입니다.", "embedded")])
    pages = [_translation(user, case, version, "There are 215 boxes.", page=n) for n in (1, 2)]
    whole = _translation(user, case, version, "The total is $4,500. There are 215 boxes.")

    def answers():
        return checks.findings(user, case, map(checks.from_proposal, proposals.list_proposals(user, case)))

    out = answers()
    assert [c.text for c in out[f"proposal:{pages[0].pk}"].found] == ["The original has 4,500. The translation does not."]
    for fine in (pages[1], whole):
        assert out[f"proposal:{fine.pk}"].found == () and "numbers" in out[f"proposal:{fine.pk}"].compared
    few = list(map(checks.from_proposal, proposals.list_proposals(user, case)))
    with CaptureQueriesContext(connection) as three:
        checks.findings(user, case, few)
    for _ in range(4):
        _translation(user, case, version, "The total is $4,500.", page=1)
    more = list(map(checks.from_proposal, proposals.list_proposals(user, case)))
    with CaptureQueriesContext(connection) as seven:
        assert len(checks.findings(user, case, more)) == 7
    assert len(seven) == len(three)
    monkeypatch.setattr(checks, "OFF", frozenset({("number_missing", "ko")}))  # a Korean original
    assert answers()[f"proposal:{pages[0].pk}"].found == () and "numbers" in answers()[f"proposal:{whole.pk}"].skipped
    monkeypatch.setattr(checks, "OFF", frozenset())
    UseGrant.objects.filter(proceeding=case).update(status=UseGrant.Status.REVOKED)
    assert answers() == {}


# ------------------------------------------------------------------ scans


def test_a_scan_is_a_note_and_a_line_the_computer_doubted_is_a_warning(user, case):
    typed, scanned = _passage(user, case), _passage(user, case, KO, "EV-0002", "ocr")
    clear = _of(user, case, *_cite(typed))
    assert clear.found == () and "scan" in clear.compared
    assert [(c.code, c.level) for c in _of(user, case, *_cite(scanned)).found] == [("scan", "note")]

    block = SourceBlock.objects.get(run=scanned.run)

    def lines(*rows):
        block.geometry = {"pdf_review": {"lines": list(rows)}}
        block.save(update_fields=["geometry"])
        return _codes(_of(user, case, *_cite(scanned)))

    unsure = {"start": 0, "end": 5, "uncertain": True}
    assert lines(unsure) == ["scan_unsure"]  # instead of the note, not beside it
    assert lines({**unsure, "uncertain": False}) == ["scan"]
    assert lines({**unsure, "start": len(KO), "end": len(KO) + 5}) == ["scan"]  # another line of the page
    assert lines({**unsure, "reviewed_from": "2O24년"}) == ["scan"]  # a person has corrected it since


def test_an_area_of_a_page_has_no_text_to_judge(user, case):
    version = _passage(user, case).version
    area = create_region_anchor(version=version, page=1, rect=[0.1, 0.1, 0.4, 0.4], description="A stamp", user=user)
    result = _of(user, case, {"anchor_id": area.pk})
    assert result.found == () and "scan" not in result.compared


# ------------------------------------------------------------------ who is told what


def test_a_suggestion_with_a_hidden_source_gets_no_answer(user, case):
    _person(case, "Jordan Lee")
    _person(case, "Jordan Lee")
    anchor = _passage(user, case)
    proposals.create_proposal(user, case, kind="claim", title="Jordan Lee was late", payload={"title": "x"},
                              citations=[{"anchor_id": anchor.pk}])
    passage, _ = snippets.propose_snippet(user, case, anchor_ids=[anchor.pk], explanation="Jordan Lee")
    before, = proposals.list_proposals(user, case)
    assert _codes(checks.findings(user, case, [checks.from_proposal(before)])[f"proposal:{before['id']}"]) == ["same_name"]
    note, = snippets.list_snippets(user, case, destination="ui")
    assert _codes(checks.findings(user, case, [checks.from_snippet(note)])[f"snippet:{passage.pk}"]) == ["same_name"]
    UseGrant.objects.filter(proceeding=case).update(status=UseGrant.Status.REVOKED)
    after, = proposals.list_proposals(user, case)
    assert checks.from_proposal(after) is None
    # Even a row read before the file was hidden gives nothing away.
    assert checks.findings(user, case, [checks.from_proposal(before), checks.from_snippet(note)]) == {}
    assert checks.findings(user, case, [Subject("one", citations=({"label": "EV-0001", "version": 1},))]) == {}


def test_a_file_of_another_case_gives_no_answer(user, case):
    other = Proceeding.objects.create(code="S2", label="Another made-up case")
    anchor = _passage(user, other)
    assert checks.findings(user, case, [Subject("one", citations=_cite(anchor))]) == {}


def test_decided_suggestions_have_no_checks(user, case):
    anchor = _passage(user, case)
    p = proposals.create_proposal(user, case, kind="claim", title="Late", payload={"title": "Late"})
    proposals.reject_proposal(p, user)
    row, = proposals.list_proposals(user, case)
    snippets.propose_snippet(user, case, anchor_ids=[anchor.pk])
    Snippet.objects.update(status=Snippet.Status.REJECTED)
    note, = snippets.list_snippets(user, case, destination="ui")
    assert checks.from_proposal(row) is None and checks.from_snippet(note) is None


def test_warnings_come_first_in_the_fixed_order(user, case):
    _person(case, "Jordan Lee")
    _person(case, "Jordan Lee")
    anchor = _passage(user, case, origin="ocr")
    make_source(user, case, "EV-0001", [("Corrected letter.", "embedded")], blob_seed="second")
    result = _of(user, case, *_cite(anchor, quote_check="corrected"), title="Jordan Lee asked", day="2024-01-15")
    assert _codes(result) == ["date_not_in_words", "newer_version", "same_name", "quote_corrected", "scan"]
    assert [c.level for c in result.found] == ["warning"] * 3 + ["note"] * 2


def test_the_cost_does_not_grow_with_the_list(user, case):
    _person(case, "Jordan Lee")
    anchors = [_passage(user, case, f"Page {n}. {EN}", f"EV-{n:04d}", "ocr") for n in range(1, 13)]
    subjects = [Subject(f"s{n}-{i}", title="Jordan Lee", citations=_cite(a), day="2024-04-18")
                for n in range(9) for i, a in enumerate(anchors)]
    checks.findings(user, case, subjects[:1])
    with CaptureQueriesContext(connection) as one:
        checks.findings(user, case, subjects[:1])
    with CaptureQueriesContext(connection) as many:
        assert len(checks.findings(user, case, subjects)) == 108
    assert len(many) == len(one)


def test_the_words_hold_no_product_terms():
    wordings = [w for w in vars(checks).values() if isinstance(w, checks.Wording)]
    assert len(wordings) == 13 and len({w.order for w in wordings}) == 13
    text = " ".join(f"{w.short} {w.text}" for w in wordings).casefold()
    assert not any(word in text for word in ("court", "judge", "litig", "plead", "exhibit", "privilege"))


@pytest.mark.parametrize(("day", "words", "code"), [
    ("2024-06-01", "이천이십사년 유월 일일부터 효력이 있다.", None),
    ("2024-03-04", "Sent (YYYYMMDD): 20240304", None),
    ("2024-06-04", "Period 2024/06/04–2024/06/09", None),
    ("2024-06-09", "Period 2024/06/04–2024/06/09", None),
    # Found with the measuring set of tests/fixtures/suggestion-checks: a year of two digits is still a year.
    ("2023-03-22", "경비 업체는 23년 3월 22일에 출동했습니다.", None),
    ("2022-03-22", "경비 업체는 23년 3월 22일에 출동했습니다.", "date_not_in_words"),
    ("2023-02-26", "청구서는 23.2.26에 발행되었습니다.", None),
    ("2023-02-27", "청구서는 23.2.26에 발행되었습니다.", "date_not_in_words"),
    ("2023-11-24", "울타리 건은 11. 24.에 말씀드린 대로입니다.", "date_no_year"),
    ("2022-02-12", "트럭은 2/12에 견인되었습니다. 건물은 2016년에 문을 열었습니다.", "date_no_year"),
    ("2023-05-11", "업체는 2024. 5. 11. 새벽에 출동했습니다.", "date_not_in_words"),
    ("2022-02-12", "2022년 일지. 트럭은 2/12에 견인되었습니다.", None),
    ("2023-06-17", "It was reported on the seventeenth of June 2023.", None),
    ("2023-06-17", "It was reported on the sixteenth of June 2023.", "date_not_in_words"),
    ("2023-06-01", "It was reported on the twenty-first of June 2023.", "date_not_in_words"),
])
def test_dates_as_people_write_them(day, words, code):
    result = checks.written_day(day, [words])
    assert (result.check and result.check.code) == code


W = "2024-06-04"


@pytest.mark.parametrize(("day", "words", "code"), [
    # A year of two digits, after the day.
    ("2024-06-04", "Rec'd Jun 4/24, thanks", None),
    ("2025-06-04", "Rec'd Jun 4/24, thanks", "date_not_in_words"),
    ("2024-06-04", "Roof done Jun 4 '24", None),
    ("2025-06-04", "Roof done Jun 4 '24", "date_not_in_words"),
    ("2024-06-04", "'24.6.4 지붕 수리", None),
    # Day and month changed places, and the words can only be read one way.
    ("2024-04-06", "Review: 2024-06-04, 11:00, Room 210.", "date_not_in_words"),
    ("2024-04-06", "2024년 6월 4일에 붙어 있었다.", "date_not_in_words"),
    ("2024-04-06", "입주일은 24년 6월 4일 정오입니다.", "date_not_in_words"),
    # A year inside the number of something, an amount or a car is not the year of the day.
    (W, "Order No. 2024-118. Due by June 4.", "date_no_year"),
    (W, "Room 2024. We meet June 4.", "date_no_year"),
    (W, "It is $2,024 from June 4.", "date_no_year"),
    (W, "The 2019 van was fixed on June 4.", "date_no_year"),
    (W, "주문 번호 2024-118. 6월 4일까지 입금 바랍니다.", "date_no_year"),
    # The text says which way round its figures are.
    (W, "Dates are DD/MM/YYYY.\n04/06/2024 paid", None),
    ("2024-04-06", "Dates are DD/MM/YYYY.\n04/06/2024 paid", "date_not_in_words"),
    (W, "(일/월/년 순 표기)\n04/06/2024 입금", None),
])
def test_dates_that_are_read_since_the_first_blind_set(day, words, code):
    result = checks.written_day(day, [words])
    assert result.state != NOT_RUN and (result.check and result.check.code) == code


@pytest.mark.parametrize(("day", "words"), [
    # A scan with a letter in the year, or a month it misread.
    (W, "Heard on June 4, 2O24."), (W, "Heard on Ju1y 4, 2024."), (W, "일시: 2O24. 6. 4."), (W, "Heard June 4, 20 24."),
    # Days in words, and days counted from another day.
    (W, "Sent June 3, 2024. Tomorrow at 10 works."), (W, "2024년 6월 3일 보냄. 내일 오전 괜찮습니다."),
    ("2024-02-29", "It ends on the last day of February 2024."), ("2024-02-29", "2024년 2월 말일까지로 한다."),
    ("2024-06-01", "이천이십사년 유월 첫날부터 효력이 있다."), (W, "Dated June 4, two thousand and twenty-four."),
    ("2024-06-06", "Period 2024/06/04–2024/06/09"), ("2024-06-06", "Filed (YYYYMMDD) 20240230"),
    (W, "Reply within 14 days of May 21, 2024."), (W, "2024년 5월 21일 받은 날부터 14일 이내"),
    (W, "May 28, 2024. We ask for a reply by the 4th of next month."), ("2024-12-25", "He came at Christmas 2024."),
    (W, "Closed June 3-7, 2024."), (W, "2024. 6. 3. ~ 6. 7. 휴무"), (W, "Il est venu; 4 giugno 2024."),
    # A year in words. The year of the document must not pass for it either.
    ("2025-01-10", "작성일 2024.12.18. 검진은 내년 1월 10일입니다."), ("2024-01-17", "2024년 12월 19일: 심리는 내년 1월 17일입니다."),
    ("2025-01-06", "작성일 2025년 2월 3일. 작년 1월 6일 복직하였다."), ("2025-01-10", "Dec 18, 2024. The visit is January 10 next year."),
    ("2025-01-10", "Letter of 20 December 2024. We reply by January 10."),
    # Something shows which way round the figures are, but the text does not say it.
    (W, "Tuesday, 06/04/2024: moved out."), (W, "Paid 04/06/2024. Returned 25/06/2024."), (W, "Received 24-06-04, two boxes."),
    (W, "They stayed June 3/4."),
    # The same day in words settles the order of the figures, with or without its year.
    (W, "Sale on 04/06/2024 (4 June), rain or shine."), ("2024-04-06", "Sale on 04/06/2024 (4 June), rain or shine."),
    (W, "판매일 04/06/2024 (6월 4일)"), (W, "Sale on 04/06/2024, that is April 6, 2024."),
    # Letters or figures set apart.
    (W, "N O T I C E   4   J u n e   2 0 2 4"), (W, "Sale day: J u n e 4, 2024"), (W, "Held on June 0 4."),
    ("2024-06-14", "Sale day 1 4 June, all welcome."), ("2024-06-14", "공 고 일  2 0 2 4 년  6 월  1 4 일"),
    ("2024-06-14", "개업일은 6월 1 4 일입니다."), ("2024-06-14", "공 고 일 : 2 0 2 4 . 0 6 . 1 4"),
])
def test_what_the_app_cannot_work_out_counts_as_not_run(day, words):
    assert checks.written_day(day, [words]).state == NOT_RUN


def test_a_label_set_apart_does_not_hide_a_date():
    assert checks.written_day("2024-06-15", ["공 고 일 자 : 2024년 6월 14일"]).state == FOUND
    assert checks.written_day("2024-06-15", ["D A T E : June 14, 2024"]).state == FOUND


@pytest.mark.parametrize(("day", "words", "code", "says"), [
    ("2024-04-18", EN, None, "compared"), ("2024-04-18", KO, None, "compared"),
    ("2024-01-15", EN, "date_not_in_words", "compared"), ("2024-01-15", KO, "date_not_in_words", "compared"),
    ("2024-06-04", "Paid on 04/06/2024.", "date_two_ways", "compared"),
    ("2024-06-04", "04/06/2024에 입금했다.", "date_two_ways", "compared"),
    ("2024-06-04", "Sent June 3, 2024. Tomorrow works.", None, "skipped"),  # not worked out: never "nothing to point out"
    ("2024-06-04", "2024년 6월 3일 보냄. 내일 괜찮습니다.", None, "skipped"),
    ("", "Sent June 3, 2024. Tomorrow works.", None, None),  # it would save no date, so nothing is said of one
])
def test_what_is_said_of_the_date_with_the_checks_as_the_app_has_them(user, case, monkeypatch, day, words, code, says):
    monkeypatch.setattr(checks, "OFF", SHIPPED)
    result = _of(user, case, *_cite(_passage(user, case, words)), day=day)
    assert _codes(result) == ([code] if code else [])
    assert ("dates" in result.compared, "dates" in result.skipped) == (says == "compared", says == "skipped")


def test_every_check_is_on_in_both_languages(user, case, monkeypatch):
    assert SHIPPED == frozenset()
    monkeypatch.setattr(checks, "OFF", SHIPPED)
    _, version, _ = make_source(user, case, "EV-0001", [("There are 215 boxes.", "embedded"), ("상자는 215개입니다.", "embedded")])
    rows = [_translation(user, case, version, text, page=page, language=into) for text, page, into in
            (("상자는 251개입니다.", 1, "ko"), ("상자는 215개입니다.", 1, "ko"), ("There are 251 boxes.", 2, "en"))]
    out = checks.findings(user, case, map(checks.from_proposal, proposals.list_proposals(user, case)))
    wrong, right, korean = (out[f"proposal:{p.pk}"] for p in rows)
    assert _codes(wrong) == ["number_missing"]
    assert right.found == () and "numbers" in right.compared
    assert _codes(korean) == ["number_missing"] and "numbers" in korean.compared


@pytest.mark.parametrize(("day", "words", "code"), [
    ("2024-04-18", EN, None), ("2024-01-15", EN, None), ("2024-06-04", "We met on 4 June.", "date_no_year"),
])
def test_the_date_does_not_count_as_compared_while_the_main_check_is_off(user, case, monkeypatch, day, words, code):
    monkeypatch.setattr(checks, "OFF", frozenset({("date_not_in_words", "en")}))
    result = _of(user, case, *_cite(_passage(user, case, words)), day=day)
    assert _codes(result) == ([code] if code else [])
    assert "dates" not in result.compared and "dates" in result.skipped


def test_a_check_that_is_off_in_a_language_counts_as_not_run_there(monkeypatch):
    monkeypatch.setattr(checks, "OFF", frozenset({("date_no_year", "ko")}))
    assert checks.written_day("2024-04-18", ["4월 18일에 왔습니다."]).state == NOT_RUN
    assert checks.read_day("2024-04-18", ["4월 18일에 왔습니다."]).state == FOUND
    assert checks.written_day("2024-04-18", ["It came on 18 April."]).state == FOUND
    # The dates were not fully compared there, so it may not say that there is nothing to point out.
    assert checks.written_day("2024-04-18", [KO]).state == NOT_RUN and checks.written_day("2024-04-18", [EN]).state == NOTHING

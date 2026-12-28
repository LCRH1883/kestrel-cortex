"""Counts and "last mentioned" for the people of a case (invented data)."""

import json
from datetime import date

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.cases import merge
from caseorg_core.cases.models import NameRejection, Proceeding, ProceedingParty
from caseorg_core.chats.models import ChatMention, ChatMessage, ChatParticipant
from caseorg_core.documents.details_models import EvidenceDetails
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.arguments.api_records import set_link
from caseorg_legal.register.correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion
from caseorg_legal.testimony.models import Excerpt, ExcerptIssue

from . import summary
from .summary_world import NOW, World, at, seal, trash

pytestmark = pytest.mark.django_db
ZERO = {"files": 0, "emails": 0, "letters": 0, "chat_messages": 0, "received": 0, "events": 0, "claims": [],
        "tied": {}, "statements": [], "last": None}
OWEN, MIA = "owen@example.test", "mia@example.test"


@pytest.fixture
def w():
    return World()


def row(w, party, case=None):
    return summary.for_case(case or w.case, now=NOW)[party.pk]


def last(w, party):
    found = row(w, party)["last"]
    return found and (found["date"], found["label"], found["kind"])


def test_someone_with_nothing_recorded_is_there_with_zeros(w):
    owen = w.person("Owen Tran")
    assert row(w, owen) == ZERO


# ------------------------------------------------------------------ files


def test_files_counts_each_file_once_whatever_the_reasons(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen")
    both = w.file()
    w.name(owen, both)
    w.name(owen, both, place="page:2")
    event = w.event(date(2024, 1, 2), roles=[(owen, "actor")])
    w.account(event, mia, both)
    only_source = w.file()
    w.account(event, None, only_source)
    w.transcript(owen)
    linked = w.file()
    set_link(w.user, w.case, ("person", owen), ("evidence", linked.evidence_item), linked=True)
    assert row(w, owen)["files"] == 4
    assert row(w, mia)["files"] == 2  # an account is as good as a role


def test_unconfirmed_names_emails_and_chats_are_not_files(w):
    owen = w.person("Owen Tran", OWEN)
    w.name(None, w.file(), outcome="none_of_them")
    w.name(owen, w.email("x@example.test", at=at(2024, 5, 1, 12)))
    w.name(owen, w.chat(("Someone", None, 4, at(2024, 5, 1, 12))).version)
    assert row(w, owen)["files"] == 0
    assert last(w, owen) == ("2024-05-01", "May 1, 2024", "email")  # but their name was confirmed in that email


def test_the_newest_decision_about_a_name_holds(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen")
    version = w.file()
    w.name(owen, version)
    w.name(mia, version)  # the same place, decided again on a later reading
    assert (row(w, owen)["files"], row(w, mia)["files"]) == (0, 1)


def test_a_name_ruled_out_since_is_not_carried_to_a_new_reading(w):
    owen = w.person("Owen Tran")
    version = w.file()
    w.name(owen, version, term="tran")
    NameRejection.objects.create(proceeding=w.case, party=owen, term="tran", created_by=w.user)
    assert row(w, owen)["files"] == 1  # decided on this very reading
    ExtractionRun.objects.create(version=version, generation=2, profile="test", status="ready")
    assert row(w, owen)["files"] == 0  # back with the reviewer


# ------------------------------------------------------------------ messages


def test_messages_are_what_they_sent_and_received_ones_are_apart(w):
    owen, mia = w.person("Owen Tran", "Owen@Example.test"), w.person("Mia Chen", MIA)
    w.email("OWEN@example.test", [MIA], at(2024, 5, 1, 12))
    w.email(OWEN, [OWEN, MIA], at(2024, 5, 2, 12))  # a copy to himself is not one he received
    w.email("stranger@example.test", at=at(2024, 5, 3, 12), name="Owen Tran")  # the name only
    w.chat(("owen t", owen, 7, at(2024, 4, 1, 12)), ("Unknown", None, 9, at(2024, 4, 1, 12)))
    assert {k: row(w, owen)[k] for k in ("emails", "chat_messages", "received")} == {
        "emails": 2, "chat_messages": 7, "received": 0}
    assert row(w, mia) == {**ZERO, "received": 2}  # and being sent something is not coming up


def test_an_email_held_twice_counts_once(w):
    owen = w.person("Owen Tran", OWEN)
    first = w.email(OWEN, [MIA], at(2024, 5, 1, 12), message_id="one@example.test")
    w.email(OWEN, [MIA], at(2024, 5, 1, 12), message_id="one@example.test", area="", blob=first.blob)
    w.email(OWEN, at=at(2024, 5, 1, 12), message_id="one@example.test")  # from another mailbox, other bytes
    bare = w.email(OWEN, at=at(2024, 5, 2, 12), message_id="")
    w.email(OWEN, at=at(2024, 5, 2, 12), message_id="", blob=bare.blob)
    w.email(OWEN, at=at(2024, 5, 2, 12), message_id="")
    assert row(w, owen)["emails"] == 3


def test_an_address_of_two_people_or_guessed_by_ai_is_nobodys(w):
    owen, mia, sam = w.person("Owen Tran"), w.person("Mia Chen"), w.person("Sam Ito")
    w.address(owen, "office@example.test")
    w.address(mia, "office@example.test")
    w.address(sam, "sam@example.test", source="ai", verified=False)
    w.email("office@example.test", at=at(2024, 5, 1, 12))
    w.email("sam@example.test", at=at(2024, 5, 1, 12))
    assert row(w, owen) == row(w, mia) == row(w, sam) == ZERO


def letter(w, status="sent", **extra):
    return CorrespondenceEntry.objects.create(proceeding=w.case, subject="Made up", status=status,
                                              created_by=w.user, **extra)


def test_letters_count_by_their_recorded_sender(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen", MIA)
    other = World("other").person("Not Here")
    pp = ProceedingParty.objects.create(proceeding=w.case, party=owen, role="plaintiff", side="ours")
    as_party = [{"kind": "party", "id": pp.pk, "name": "x"}]
    letter(w, from_entries=as_party, to_entries=[{"kind": "custom", "id": None, "email": "Mia@example.test"}],
           correspondence_date=date(2024, 3, 4))
    letter(w, from_entries=[{"kind": "person", "id": owen.pk}], correspondence_date=date(2024, 3, 1))
    letter(w, from_entries=[{"kind": "person", "id": other.pk}])
    letter(w, "draft", from_entries=as_party, correspondence_date=date(2024, 9, 9))
    mail = w.email("x@example.test", at=at(2024, 1, 1, 12))
    letter(w, from_entries=as_party, source_email=mail.evidence_item, correspondence_date=date(2024, 9, 9))
    assert row(w, owen)["letters"] == 2 and last(w, owen) == ("2024-03-04", "March 4, 2024", "letter")
    assert row(w, mia) == {**ZERO, "received": 1}
    assert other.pk not in summary.for_case(w.case)


# ------------------------------------------------------------------ events and claims


def test_events_are_those_of_the_events_tab(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen")
    w.event(date(2024, 1, 1), roles=[(owen, "actor"), (owen, "witness"), (mia, "mentioned")])
    w.account(w.event(date(2024, 1, 2)), owen)
    w.event(date(2025, 1, 3), roles=[(owen, "actor")], archived_at=NOW)
    c = APIClient()
    c.force_authenticate(w.user)
    for person, count in ((owen, 2), (mia, 1)):
        tab = c.get(f"/api/proceedings/acme/chronology?party={person.pk}")
        assert tab.status_code == 200 and len(tab.json()["events"]) == count == row(w, person)["events"]
    assert last(w, owen)[0] == "2024-01-02"


def test_claims_only_through_a_record_someone_made(w):
    owen, mia, sam = w.person("Owen Tran", OWEN), w.person("Mia Chen"), w.person("Sam Ito")
    a1, a2, a3, a4, a5 = (w.claim(f"A{n}") for n in range(1, 6))
    event = w.event(date(2024, 1, 1), claims=[a1], roles=[(owen, "actor"), (sam, "mentioned")])
    w.account(event, mia)
    transcript = w.transcript(owen)
    excerpt = Excerpt.objects.create(proceeding=w.case, transcript=transcript, from_page=1, from_line=1, to_page=1,
                                     to_line=2, created_by=w.user)
    ExcerptIssue.objects.create(excerpt=excerpt, claim=a2)
    sent = w.email(OWEN, at=at(2024, 1, 1, 12))
    w.use(sent, a3)
    w.use(sent, a1)  # the same claim twice is one claim
    set_link(w.user, w.case, ("person", owen), ("claim", a4), linked=True)
    ProceedingParty.objects.create(proceeding=w.case, party=sam, role="defendant", side="opposing")
    a5.advanced_by = ProceedingParty.objects.get(party=sam)
    a5.save()
    assert [[c["local_id"] for c in row(w, p)["claims"]] for p in (owen, mia, sam)] == [["A1", "A2", "A3", "A4"], ["A1"], []]


# ------------------------------------------------------------------ last mentioned


def test_the_date_is_the_things_own_never_the_upload(w):
    owen = w.person("Owen Tran", OWEN)
    w.name(owen, w.file())  # uploaded today, undated: counts, gives no date
    assert row(w, owen)["files"] == 1 and last(w, owen) is None
    dated = w.file(day=date(2023, 2, 3))
    w.name(owen, dated)
    assert last(w, owen) == ("2023-02-03", "February 3, 2023", "document")
    assert row(w, owen)["last"]["url"] == f"/c/acme/evidence/{dated.evidence_item.label}"
    event = w.event(date(2023, 3, 1), roles=[(owen, "actor")], time="09:30")
    assert last(w, owen) == ("2023-03-01", "March 1, 2023", "event")
    assert row(w, owen)["last"]["url"] == f"/c/acme/chronology?event={event.pk}"
    mail = w.email(OWEN, at=at(2023, 4, 2, 3))  # still April 1 in Vancouver
    assert last(w, owen) == ("2023-04-01", "April 1, 2023", "email")
    assert row(w, owen)["last"]["url"] == f"/c/acme/correspondence/{mail.evidence_item.label}"
    w.chat(("o", owen, 1, at(2023, 5, 1, 20)), zone="Asia/Seoul")  # already May 2 on that phone
    assert last(w, owen) == ("2023-05-02", "May 2, 2023", "chat")
    paper = w.file(day=date(2023, 9, 9))  # the certificate's date is not the day of the testimony
    given = w.transcript(owen, date(2023, 6, 7), paper)
    assert last(w, owen) == ("2023-06-07", "June 7, 2023", "testimony")
    assert row(w, owen)["last"]["url"] == f"/c/acme/transcripts?t={given.pk}"


def test_a_month_stays_a_month(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen")
    w.event(date(2024, 4, 1), precision="month", roles=[(owen, "actor")])
    assert last(w, owen) == ("2024-04", "April 2024", "event")
    w.event(date(2024, 4, 1), roles=[(owen, "actor")])  # an exact day in that month says more
    assert last(w, owen)[0] == "2024-04-01"
    version = w.file(day=date(2024, 1, 1))
    EvidenceDetails.objects.create(evidence_item=version.evidence_item, date_precision="year")
    w.name(mia, version)
    assert last(w, mia) == ("2024", "2024", "document")
    assert row(w, mia)["last"]["precision"] == "year"


def test_dates_after_today_are_ignored_but_still_count(w):
    owen = w.person("Owen Tran", OWEN)
    w.event(date(2024, 1, 1), roles=[(owen, "actor")])
    w.event(date(2027, 2, 1), roles=[(owen, "witness")])
    w.event(date(2027, 1, 1), precision="month", roles=[(owen, "witness")])
    w.name(owen, w.file(day=date(2030, 1, 1)))
    w.email(OWEN, at=at(2031, 1, 1))
    w.transcript(owen, date(2027, 3, 1))
    found = row(w, owen)
    assert (found["events"], found["files"], found["emails"]) == (3, 2, 1)
    assert found["last"]["date"] == "2024-01-01"
    w.event(date(2026, 12, 25), roles=[(owen, "actor")])  # today is not the future
    assert last(w, owen)[0] == "2026-12-25"


def test_a_stretch_of_time_counts_by_its_end_once_it_is_over(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen")
    w.event(date(2024, 1, 1), date_end=date(2024, 3, 1), roles=[(owen, "actor")])
    w.event(date(2024, 2, 1), roles=[(owen, "actor")])
    assert last(w, owen)[0] == "2024-03-01"
    w.event(date(2026, 1, 1), date_end=date(2027, 3, 1), roles=[(mia, "actor")])
    assert last(w, mia)[0] == "2026-01-01"


def test_a_confirmed_name_in_a_chat_dates_them_but_is_not_a_message_they_sent(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen")
    # The phone was a day slow, and this is recorded as its clock correction.
    source = w.chat(("Someone", None, 1, at(2024, 7, 1, 20)), offset=86400)
    block = SourceBlock.objects.create(run=source.current_run, order=1, origin="embedded", text="x", search_text="x",
                                       block_key="m1")
    ChatMessage.objects.create(run=source.current_run, block=block, seq=1, sent_at=at(2024, 7, 1, 20), line_start=1,
                               line_end=1, byte_start=0, byte_end=1, raw_sha256="0")
    for person, status in ((owen, "confirmed"), (mia, "candidate")):
        ChatMention.objects.create(proceeding=w.case, source=source, seq=1, raw_sha256="0", start=0, end=4,
                                   raw_name="made up", term=person.name, party=person, status=status)
    found = row(w, owen)
    assert found["chat_messages"] == 0 and last(w, owen) == ("2024-07-02", "July 2, 2024", "chat")
    assert row(w, mia) == ZERO  # still to be reviewed


def test_a_chat_whose_clock_ran_ahead_uses_its_last_past_message(w):
    owen = w.person("Owen Tran")
    source = w.chat(("o", owen, 2, at(2035, 1, 1, 12)))
    sender = ChatParticipant.objects.get(run=source.current_run)
    for seq, sent in enumerate((at(2024, 7, 1, 12), at(2035, 1, 1, 12)), 1):
        block = SourceBlock.objects.create(run=source.current_run, order=seq, origin="embedded", text="x",
                                           search_text="x", block_key=f"m{seq}")
        ChatMessage.objects.create(run=source.current_run, block=block, seq=seq, sent_at=sent, participant=sender,
                                   line_start=seq, line_end=seq, byte_start=0, byte_end=1, raw_sha256="0")
    assert row(w, owen)["chat_messages"] == 2 and last(w, owen)[0] == "2024-07-01"


# ------------------------------------------------------------------ merged people, other cases, hidden items


def test_a_merged_person_counts_for_the_one_kept(w):
    kept, dup = w.person("Owen Tran", OWEN), w.person("O. Tran", "otran@example.test")
    w.address(dup, OWEN)
    claim = w.claim("A1")
    w.name(dup, w.file(day=date(2024, 8, 1)))  # never edited, so it stays on the old record
    set_link(w.user, w.case, ("person", dup), ("claim", claim), linked=True)
    w.email("otran@example.test", at=at(2024, 5, 1, 12))
    w.email(OWEN, at=at(2024, 5, 2, 12))
    w.event(date(2024, 1, 1), roles=[(kept, "actor"), (dup, "actor")])
    letter(w, from_entries=[{"kind": "person", "id": dup.pk}])
    merge.merge(merged=dup, kept=kept, user=w.user)
    found = summary.for_case(w.case, now=NOW)
    assert dup.pk not in found
    assert found[kept.pk] == {**ZERO, "files": 1, "emails": 2, "letters": 1, "events": 1,
                              "claims": [{"local_id": "A1", "title": "Claim A1"}], "tied": {"took_part": 1, "linked": 1},
                              "last": found[kept.pk]["last"]}
    assert found[kept.pk]["last"]["date"] == "2024-08-01"


def test_another_cases_records_are_never_counted(w):
    owen = w.person("Owen Tran", OWEN)
    there = Proceeding.objects.create(label="Other", code="other")
    w.person("Only There", case=there)
    w.event(date(2024, 1, 1), case=there, roles=[(owen, "actor")])
    w.account(w.event(date(2024, 1, 5)), owen, proceeding=there)  # said there only
    w.name(owen, w.file(case=there))
    assert summary.for_case(w.case, now=NOW) == {owen.pk: ZERO}


@pytest.mark.parametrize("hide", ["seal the item", "seal the copy", "trash", "revoke"])
def test_hidden_items_leave_no_trace(w, hide):
    """The answer with a hidden record is, byte for byte, the answer without it."""
    owen = w.person("Owen Tran", OWEN)
    a1 = w.claim("A1")
    event = w.event(date(2024, 1, 1), roles=[(owen, "actor")])
    w.name(owen, w.file(day=date(2024, 1, 2)))
    w.email(OWEN, at=at(2024, 1, 3, 12))
    before = json.dumps(summary.for_case(w.case, now=NOW))

    named, source = w.file(day=date(2025, 1, 1)), w.file(day=date(2025, 2, 1))
    w.name(owen, named)
    w.account(event, None, source)
    said = w.file()
    w.account(w.event(date(2025, 3, 1), claims=[a1]), owen, said)
    linked = w.file(day=date(2025, 3, 2))
    set_link(w.user, w.case, ("person", owen), ("evidence", linked.evidence_item), linked=True)
    mail = w.email(OWEN, [OWEN], at(2025, 4, 1, 12))
    w.use(mail, a1)
    w.name(owen, mail)
    got = w.email("x@example.test", [OWEN], at(2025, 4, 2, 12))
    chat = w.chat(("o", owen, 5, at(2025, 5, 1, 12)))
    transcript = w.transcript(owen, date(2025, 6, 1))
    excerpt = Excerpt.objects.create(proceeding=w.case, transcript=transcript, from_page=1, from_line=1, to_page=1,
                                     to_line=2, created_by=w.user)
    ExcerptIssue.objects.create(excerpt=excerpt, claim=a1)
    signed = w.file()
    CorrespondenceEntryVersion.objects.create(
        entry=letter(w, from_entries=[{"kind": "person", "id": owen.pk}], sent_on=date(2025, 7, 1)),
        version_number=1, document_version=signed, created_by=w.user)
    shown = row(w, owen)
    assert (shown["files"], shown["emails"], shown["letters"], shown["chat_messages"], shown["received"],
            shown["events"], len(shown["claims"]), len(shown["statements"])) == (6, 2, 1, 5, 1, 2, 1, 2)
    assert shown["last"]["kind"] == "letter"

    for version in (named, source, said, linked, mail, got, chat.version, transcript.version, signed):
        if hide == "seal the item":
            seal(version, w.user)
        elif hide == "seal the copy":
            seal(version, w.user, acquisition=version.acquisition)
        elif hide == "trash":
            trash(version)
        else:
            UseGrant.objects.filter(acquisition=version.acquisition).update(status="revoked")
    assert json.dumps(summary.for_case(w.case, now=NOW)) == before


def test_not_for_court_files_do_count_in_the_users_own_list(w):
    owen = w.person("Owen Tran")
    version = w.file(day=date(2024, 1, 2))
    w.name(owen, version)
    PrivilegeAssessment.objects.create(item=version.evidence_item, state="asserted", reviewer=w.user,
                                       reviewed_at=NOW)
    assert row(w, owen)["files"] == 1 and last(w, owen)[0] == "2024-01-02"


# ------------------------------------------------------------------ the endpoint


def test_endpoint_needs_a_signed_in_user_and_a_case(w):
    owen = w.person("Owen Tran")
    c = APIClient()
    assert c.get("/api/proceedings/acme/people-summary").status_code in (401, 403)
    c.force_authenticate(w.user)
    assert c.get("/api/proceedings/nowhere/people-summary").status_code == 404
    assert c.get("/api/proceedings/acme/people-summary").json() == {"people": {str(owen.pk): ZERO}}


def one_of_each(w, n):
    owner = w.person(f"Person {n}", f"p{n}@example.test")
    claim = w.claim(f"A{n}")
    source = w.file(day=date(2024, 1, 1))
    event = w.event(date(2024, 1, 1), claims=[claim], roles=[(owner, "actor")])
    w.account(event, owner, source)
    w.event(date(2024, 1, 1), roles=[(owner, "actor")], archived_at=NOW)
    w.name(owner, w.file())
    mail = w.email(f"p{n}@example.test", at=at(2024, 1, 1, 12))
    w.use(mail, claim)
    w.name(owner, mail)
    w.chat((f"p{n}", owner, 3, at(2035, 1, 1, 12)))
    w.transcript(owner, date(2024, 1, 1))
    set_link(w.user, w.case, ("person", owner), ("claim", claim), linked=True)
    set_link(w.user, w.case, ("person", owner), ("evidence", source.evidence_item), linked=True)
    letter(w, from_entries=[{"kind": "person", "id": owner.pk}])
    assert uuid_for(owner)


def test_the_number_of_queries_does_not_grow_with_the_people(w):
    c = APIClient()
    c.force_authenticate(w.user)

    def count(people):
        with CaptureQueriesContext(connection) as seen:
            found = c.get("/api/proceedings/acme/people-summary").json()["people"]
        assert len(found) == people and all(r["files"] and r["emails"] and r["claims"] for r in found.values())
        return len(seen)

    summary.for_case(w.case)  # makes the one row of receipt settings
    for n in range(3):
        one_of_each(w, n)
    three = count(3)
    for n in range(3, 30):
        one_of_each(w, n)
    assert EvidenceItem.objects.count() > 100
    assert count(30) == three
    assert three <= 60  # most are the access check, asked again for each kind of record

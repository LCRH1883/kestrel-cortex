"""What one person can speak to, their statements, files and messages, and why they matter (invented data)."""

from datetime import date

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.cases import merge
from caseorg_core.cases.models import PartyMerge, Proceeding, ProceedingParty
from caseorg_core.chats.models import ChatMention
from caseorg_core.chats.services import visible as chats_visible
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_legal.analysis.document_models import DocumentJob
from caseorg_legal.analysis.mention_models import MentionRow
from caseorg_legal.arguments.api_records import set_link
from caseorg_legal.register.correspondence_models import CorrespondenceEntry
from caseorg_legal.testimony.models import Excerpt, ExcerptIssue

from .models import CasePersonNote, CaseRole
from .summary_world import World, at, seal, trash

pytestmark = pytest.mark.django_db
OWEN = "owen@example.test"


@pytest.fixture
def w():
    world = World()
    world.api = APIClient()
    world.api.force_authenticate(world.user)
    return world


def url(person, what="profile", code="acme"):
    return f"/api/proceedings/{code}/people/{person.pk}/{what}"


def profile(w, person):
    found = w.api.get(url(person))
    assert found.status_code == 200, found.content
    return found.json()


def speaks(w, person):
    """{claim: [(title, reasons)]}, with events of no claim under None."""
    found = profile(w, person)
    out = {c["local_id"]: [(r["title"], r["reasons"]) for r in c["records"]] for c in found["claims_records"]}
    if found["no_claim_records"]:
        out[None] = [(r["title"], r["reasons"]) for r in found["no_claim_records"]]
    return out


def excerpt(w, transcript, claim, side="ours"):
    made = Excerpt.objects.create(proceeding=w.case, transcript=transcript, from_page=14, from_line=3, to_page=31,
                                  to_line=18, side=side, created_by=w.user)
    ExcerptIssue.objects.create(excerpt=made, claim=claim)
    return made


# ------------------------------------------------------------------ what they can speak to


def test_each_reason_shows_its_own_record(w):
    owen = w.person("Owen Tran", OWEN)
    a1, a2, a3, a4 = (w.claim(f"A{n}") for n in range(1, 5))
    event = w.event(date(2024, 5, 8), claims=[a1], roles=[(owen, "actor"), (owen, "witness")])
    w.account(event, owen)
    for month, role in ((2, "author"), (3, "recipient")):
        w.event(date(2024, month, 1), roles=[(owen, role)])
    transcript = w.transcript(owen, date(2025, 9, 18))
    excerpt(w, transcript, a2)
    excerpt(w, transcript, a2, "theirs")
    w.use(w.email(OWEN, at=at(2024, 5, 8, 20)), a3)
    set_link(w.user, w.case, ("person", owen), ("claim", a4), linked=True)

    made = "Something made up"
    cite = f"{transcript.label} 14:3–31:18"
    assert speaks(w, owen) == {
        "A1": [(made, ["Took part in this event", "Witness to this event", "Gave an account of this event"])],
        "A2": [(cite, ["Testimony you marked for this claim"]), (cite, ["Testimony the other side marked"])],
        "A3": [("Made up", ["Their own message, used for this claim"])],
        "A4": [("", ["You linked this claim"])],
        None: [(made, ["Wrote, in this event"]), (made, ["Received, in this event"])],
    }
    found = profile(w, owen)
    assert found["claims_records"][0]["records"][0]["url"] == f"/c/acme/chronology?event={event.pk}"
    assert found["claims_records"][0]["records"][0]["date"] == "2024-05-08"
    assert found["tied"] == {"took_part": 1, "wrote": 1, "received": 1, "witness": 1, "account": 1, "testimony": 1,
                             "testimony_theirs": 1, "message": 1, "linked": 1}
    assert [c["local_id"] for c in found["claims"]] == ["A1", "A2", "A3", "A4"]


def test_mentioned_named_or_party_is_not_a_reason(w):
    sam = w.person("Sam Ito")
    a1 = w.claim("A1")
    w.event(date(2024, 1, 1), claims=[a1], roles=[(sam, "mentioned")])
    w.name(sam, w.file())
    a1.advanced_by = ProceedingParty.objects.create(proceeding=w.case, party=sam, role="plaintiff", side="ours")
    a1.save()
    assert speaks(w, sam) == {}
    assert profile(w, sam)["party_claims"] == 1  # said apart


def test_a_month_is_not_given_a_day(w):
    owen = w.person("Owen Tran")
    w.event(date(2024, 4, 1), precision="month", roles=[(owen, "actor")])
    line = profile(w, owen)["no_claim_records"][0]
    assert (line["date"], line["date_label"]) == (None, "April 2024")


# ------------------------------------------------------------------ statements


def test_statements_are_transcripts_and_sourced_accounts(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen")
    event = w.event(date(2024, 1, 1))
    w.account(event, mia)  # no source: what someone thinks they say
    source = w.file()
    account = w.account(event, owen, source, recorded_on=date(2024, 4, 4))
    type(account.anchor).objects.filter(pk=account.anchor_id).update(page_start=1, page_end=1)
    w.account(w.event(date(2024, 1, 2)), owen, source)
    transcript = w.transcript(owen, date(2023, 9, 18))
    assert profile(w, mia)["statements"] == []
    first, *others = profile(w, owen)["statements"]
    assert first == {"kind": "transcript", "label": f"{transcript.label}, p. 1", "date": "2023-09-18",
                     "url": f"/c/acme/transcripts?t={transcript.pk}"}
    label = source.evidence_item.label
    assert others[0] == {"kind": "account", "label": f"{label}, p. 1", "date": "2024-04-04",
                         "url": f"/c/acme/read/{label}?v=1&page=1&anchor={account.anchor_id}"}
    assert [s["label"] for s in others] == [f"{label}, p. 1", label]


# ------------------------------------------------------------------ files, messages, names to review


def test_files_say_why_and_carry_their_court_mark(w):
    owen = w.person("Owen Tran", OWEN)
    old, new = w.file(day=date(2023, 1, 1)), w.file(day=date(2024, 1, 1))
    w.name(owen, old)
    w.name(owen, new)
    w.account(w.event(date(2024, 1, 1), roles=[(owen, "actor")]), None, new)
    PrivilegeAssessment.objects.create(item=old.evidence_item, state="asserted", reviewer=w.user,
                                       reviewed_at=at(2024, 1, 1))
    w.email(OWEN, at=at(2024, 5, 1, 12), message_id="one@example.test")
    w.email(OWEN, at=at(2024, 5, 1, 12), message_id="one@example.test")
    CorrespondenceEntry.objects.create(proceeding=w.case, subject="A letter", status="sent", created_by=w.user,
                                       from_entries=[{"kind": "person", "id": owen.pk}], sent_on=date(2024, 6, 1))
    found = profile(w, owen)
    assert [(f["label"], f["reasons"]) for f in found["files_records"]] == [
        (new.evidence_item.label, ["Names them", "Source of one of their events"]),
        (old.evidence_item.label, ["Names them"])]
    assert [bool(f["flags"]) for f in found["files_records"]] == [False, True]
    assert [(m["kind"], m["title"], m["date"]) for m in found["messages_records"]] == [
        ("letter", "A letter", "2024-06-01"), ("email", "Made up", "2024-05-01")]


def scan(w, version, *people, user=None):
    job = DocumentJob.objects.create(proceeding=w.case, actor=user or w.user, request_id=version.run.version.blob.sha256[:32],
                                     fingerprint="0")
    item = job.items.create(version=version, run=version.run, state="completed", operation="mentions")
    for n, person in enumerate(people):
        block = SourceBlock.objects.create(run=version.run, order=n, origin="embedded", text="x", search_text="x",
                                           block_key=f"k{n}")
        MentionRow.objects.create(item=item, block=block, locator=f"key:k{n}", kind="name", written="x", term="x",
                                  candidates=[person.pk], fingerprint=f"{n:064d}", source_key=f"{n:064d}")
    return job


def test_possible_names_are_said_but_never_counted(w):
    owen, mia = w.person("Owen Tran"), w.person("Mia Chen")
    job = scan(w, w.file(), owen, owen, mia)
    source = w.chat(("Someone", None, 1, at(2024, 7, 1, 20)))
    ChatMention.objects.create(proceeding=w.case, source=source, seq=1, raw_sha256="0", start=0, end=4,
                               raw_name="made up", term="x", party=owen, status="candidate")
    found = profile(w, owen)
    assert found["to_review"] == {"chats": 1, "files": {
        "count": 2, "url": f"/c/acme/analysis/documents?view=names&job={job.pk}&group=p{owen.pk}"}}
    assert found["files"] == 0 and found["last"] is None


def test_names_in_a_scan_that_cannot_be_opened_are_not_hinted_at(w):
    owen = w.person("Owen Tran")
    sealed, other = w.file(), w.file()
    scan(w, sealed, owen)
    seal(sealed, w.user)
    scan(w, other, owen, user=World("elsewhere").user)
    assert profile(w, owen)["to_review"] == {"files": None, "chats": 0}


# ------------------------------------------------------------------ hidden items, other cases, queries


@pytest.mark.parametrize("hide", [lambda w, v: seal(v, w.user), lambda w, v: trash(v)])
def test_hidden_items_leave_no_trace_in_the_profile(w, hide):
    owen = w.person("Owen Tran", OWEN)
    claim = w.claim("A1")
    before = profile(w, owen)
    said, mail, named, chat = w.file(), w.email(OWEN, at=at(2025, 4, 1, 12)), w.file(), w.chat()
    event = w.event(date(2025, 3, 1), claims=[claim])
    w.account(event, owen, said)
    w.use(mail, claim)
    w.name(owen, named)
    transcript = w.transcript(owen, date(2025, 6, 1))
    excerpt(w, transcript, claim)
    ChatMention.objects.create(proceeding=w.case, source=chat, seq=1, raw_sha256="0", start=0, end=4, raw_name="x",
                               term="x", party=owen, status="candidate")
    shown = profile(w, owen)
    assert len(shown["statements"]) == 2 and len(shown["claims_records"][0]["records"]) == 3
    for version in (said, mail, named, transcript.version, chat.version):
        hide(w, version)
    assert profile(w, owen) == before
    assert not list(chats_visible.sources(w.case))


def test_only_people_of_this_case_have_a_profile(w):
    there = Proceeding.objects.create(label="Other", code="other")
    stranger = w.person("Only There", case=there)
    assert w.api.get(url(stranger)).status_code == 404
    assert w.api.put(url(stranger, "why"), {"why": "x", "was": ""}, format="json").status_code == 404
    assert APIClient().get(url(stranger)).status_code in (401, 403)


def test_the_profile_asks_the_same_number_of_queries_whatever_the_length(w):
    owen = w.person("Owen Tran", OWEN)

    def add():
        claim = w.claim(f"A{next(w.n)}")
        source = w.file()
        w.account(w.event(date(2024, 1, 1), claims=[claim], roles=[(owen, "actor")]), owen, source)
        w.name(owen, source)
        w.use(w.email(OWEN, at=at(2024, 1, 1, 12)), claim)
        excerpt(w, w.transcript(owen), claim)

    def count():
        with CaptureQueriesContext(connection) as seen:
            profile(w, owen)
        return len(seen)

    add()
    count()
    few = count()
    for _ in range(8):
        add()
    assert count() == few


# ------------------------------------------------------------------ why they matter


def put(w, person, why, was="", code="acme", **extra):
    return w.api.put(url(person, "why", code), {"why": why, "was": was, **extra}, format="json")


def test_why_is_saved_for_this_case_only(w):
    owen = w.person("Owen Tran")
    there = Proceeding.objects.create(label="Other", code="other")
    CaseRole.objects.create(proceeding=there, party=owen, role="witness")
    assert profile(w, owen)["why"] == {"text": "", "updated_at": None, "from_merged": []}
    saved = put(w, owen, "  Told the crew to stop.\r\nTwice. ")
    assert saved.status_code == 200 and saved.json()["text"] == "Told the crew to stop.\nTwice."
    assert profile(w, owen)["why"]["text"] == "Told the crew to stop.\nTwice."
    assert w.api.get(url(owen, code="other")).json()["why"]["text"] == ""
    assert put(w, owen, "Something else", code="other").status_code == 200
    assert profile(w, owen)["why"]["text"] == "Told the crew to stop.\nTwice."
    assert put(w, owen, "", "Told the crew to stop.\nTwice.").json()["text"] == ""


def test_words_written_meanwhile_are_not_lost(w):
    owen = w.person("Owen Tran")
    assert put(w, owen, "First").status_code == 200
    assert put(w, owen, "From a stale page").status_code == 409
    assert put(w, owen, "Second", "First").status_code == 200
    assert put(w, owen, "Third", "First").status_code == 409
    assert CasePersonNote.objects.get().why == "Second" and CasePersonNote.objects.get().updated_by == w.user


def test_why_must_be_text_of_a_fair_length(w):
    owen = w.person("Owen Tran")
    assert put(w, owen, "x" * 2001).status_code == 400
    assert put(w, owen, None).status_code == 400
    assert put(w, owen, "x", was=None).status_code == 400
    assert put(w, owen, "x" * 2000).status_code == 200


def test_a_merge_keeps_both_texts_until_the_second_is_added(w):
    kept, dup = w.person("Owen Tran"), w.person("O. Tran")
    put(w, kept, "Mine")
    put(w, dup, "Theirs")
    merge.merge(merged=dup, kept=kept, user=w.user)
    why = profile(w, kept)["why"]
    assert why["text"] == "Mine" and [(m["name"], m["text"]) for m in why["from_merged"]] == [("O. Tran", "Theirs")]
    assert profile(w, dup)["why"] == why  # an old link opens the record kept
    note = why["from_merged"][0]["id"]
    assert put(w, kept, "Mine\n\nTheirs", "Stale", added=note).status_code == 409
    assert len(profile(w, kept)["why"]["from_merged"]) == 1
    assert put(w, kept, "Mine\n\nTheirs", "Mine", added=note).json()["from_merged"] == []
    assert CasePersonNote.objects.get(pk=note).why == "Theirs"  # undoing the merge finds it as it was


def test_a_merge_offers_the_only_text_and_undoing_it_puts_it_back(w):
    kept, dup = w.person("Owen Tran"), w.person("O. Tran")
    put(w, dup, "Theirs")
    merge.merge(merged=dup, kept=kept, user=w.user)
    why = profile(w, kept)["why"]
    assert why["text"] == "" and [m["text"] for m in why["from_merged"]] == ["Theirs"]
    assert put(w, kept, "Theirs", "", added=why["from_merged"][0]["id"]).json()["text"] == "Theirs"
    assert profile(w, kept)["why"]["from_merged"] == []
    merge.undo(record=PartyMerge.objects.get(), user=w.user)
    assert profile(w, dup)["why"]["text"] == "Theirs"

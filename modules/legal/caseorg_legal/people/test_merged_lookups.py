"""Asking for a person finds what is recorded for the records merged into theirs, also through two merges, and an old
address opens the person kept. Nothing from another case or out of the reader's sight comes with it. Made-up data only."""

import json
from datetime import UTC, date, datetime
from io import BytesIO
from uuid import uuid4

import docx
import pytest
from rest_framework.test import APIClient

from caseorg_core.cases import merge
from caseorg_core.cases.merge_models import kept_id, with_merged
from caseorg_core.cases.models import ClaimIssue, Party, PartyMerge, Position, Proceeding, ProceedingParty
from caseorg_core.chats.models import ChatMention, ChatMessage, ChatParticipant
from caseorg_core.chats.services import mentions
from caseorg_core.chronology.services import timeline
from caseorg_core.documents.models import UseGrant
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.search import service as search
from caseorg_legal.analysis import api_transactions
from caseorg_legal.analysis.document_models import TransactionDecision
from caseorg_legal.analysis.models import FactualProposition
from caseorg_legal.analysis.services import reports
from caseorg_legal.applications import services as applications
from caseorg_legal.applications.models import Application, ApplicationRequest, RequestResponsePosition
from caseorg_legal.arguments.api_records import set_link
from caseorg_legal.arguments.models import Argument, RecordLink
from caseorg_legal.arguments.records import Catalog
from caseorg_legal.notes.service import links_of
from caseorg_legal.register import correspondence_services as letters
from caseorg_legal.register import services as register
from caseorg_legal.register.correspondence_models import CorrespondenceEntry
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, DocumentType, ParagraphAnchor

from .summary_world import World

pytestmark = pytest.mark.django_db
NAMES = ("Q. Vale", "Quinn Vale", "Quinn Marlow Vale")


@pytest.fixture
def w():
    """Three records of one person, each a defendant in the case and in another one."""
    register.ensure_catalogue()
    w = World()
    w.api = APIClient()
    w.api.force_authenticate(w.user)
    w.other = Proceeding.objects.create(code="other", label="Another case")
    w.people = [Party.objects.create(name=name, kind="person") for name in NAMES]
    w.first, w.middle, w.kept = w.people
    w.roles = [ProceedingParty.objects.create(proceeding=w.case, party=p, role="defendant", side="opposing")
               for p in w.people]
    for p in w.people:
        ProceedingParty.objects.create(proceeding=w.other, party=p, role="defendant", side="opposing")
    return w


def merged(w):
    merge.merge(merged=w.first, kept=w.middle, user=w.user)
    merge.merge(merged=w.middle, kept=w.kept, user=w.user)


def stated(w, case, role, local_id):
    """A claim by this role, with its answer, an argument, a fact and a document."""
    claim = ClaimIssue.objects.create(proceeding=case, local_id=local_id, title=f"Claim {local_id}", advanced_by=role)
    Argument.objects.create(proceeding=case, claim=claim, side="opposing", party=role, title=f"Argument {local_id}",
                            author=w.user)
    FactualProposition.objects.create(proceeding=case, local_id=f"P{local_id[1:]}", text=f"Fact {local_id}",
                                      advanced_by=role, created_by=w.user)
    return claim


def document(w, role, title, version=None, case=None):
    family = DocumentFamily.objects.create(
        proceeding=case or w.case, display_label=title, doc_type=DocumentType.objects.first(), home_class=1,
        created_by=w.user, party=role)
    row = DocumentFamilyVersion.objects.create(family=family, version_number=1, is_current=True, created_by=w.user,
                                               document_version=version)
    return family, row


def links(w, source):
    res = w.api.get(f"/api/proceedings/acme/record-links?source={source}")
    assert res.status_code == 200, res.content
    return res.json()


def test_the_ids_that_stand_for_a_person(w):
    everyone = {p.pk for p in w.people}
    assert with_merged([w.kept.pk]) == {w.kept.pk}
    merged(w)
    assert with_merged([w.kept.pk]) == with_merged([w.first.pk]) == everyone
    assert kept_id(w.first.pk) == w.kept.pk and with_merged([]) == set()
    merge.undo(record=PartyMerge.objects.get(kept=w.kept), user=w.user)
    assert with_merged([w.kept.pk]) == {w.kept.pk} and kept_id(w.first.pk) == w.middle.pk


def test_linked_records_of_the_kept_person_and_of_a_claim(w):
    claim = stated(w, w.case, w.roles[0], "A1")
    answered = ClaimIssue.objects.create(proceeding=w.case, local_id="A2", title="Claim A2")
    Position.objects.create(claim=answered, party=w.roles[1], stance="denies")
    stated(w, w.other, ProceedingParty.objects.get(proceeding=w.other, party=w.first), "A9")
    document(w, w.roles[0], "Response")
    hidden = w.file()
    UseGrant.objects.filter(acquisition=hidden.acquisition).update(status=UseGrant.Status.REVOKED)
    document(w, w.roles[0], "Unseen response", hidden)
    merged(w)
    shown = {row["title"] for row in links(w, f"person:{w.kept.pk}")["links"]}
    assert {"Claim A1", "Claim A2", "Argument A1", "Response"} <= shown
    assert not {"Claim A9", "Argument A9", "Unseen response"} & shown
    people = [row for row in links(w, f"claim:{claim.local_id}")["links"] if row["group"] == "People"]
    assert [(p["key"], p["title"]) for p in people] == [(f"person:{w.kept.pk}", NAMES[2])]
    assert links(w, f"person:{w.first.pk}")["source"]["key"] == f"person:{w.kept.pk}"


def test_a_link_made_by_hand_stays_with_the_person_and_can_be_taken_off(w):
    claim = w.claim("A1")
    set_link(w.user, w.case, ("person", w.first), ("claim", claim), linked=True)
    merged(w)
    assert [r["title"] for r in links(w, f"person:{w.kept.pk}")["links"] if r.get("manual")] == ["Claim A1"]
    assert [r["title"] for r in links(w, "claim:A1")["links"] if r.get("manual")] == [NAMES[2]]
    kept, claim_end = ("person", w.kept), ("claim", claim)
    assert not set_link(w.user, w.case, kept, claim_end, linked=True) and RecordLink.objects.count() == 1
    assert set_link(w.user, w.case, kept, claim_end, linked=False) and not RecordLink.objects.exists()


def test_a_note_linked_to_the_merged_record_shows_the_person(w):
    note = w.api.post("/api/proceedings/acme/notes", {"text": "Made up", "idempotency_key": str(uuid4())}, format="json")
    assert note.status_code == 201, note.content
    set_link(w.user, w.case, ("draft", WorkingDocument.objects.get()), ("person", w.first), linked=True)
    merged(w)
    (found,) = links_of(Catalog(w.case, w.user), WorkingDocument.objects.all()).values()
    assert [d["key"] for d in found] == [f"person:{w.kept.pk}"]


def test_search_by_person(w):
    stated(w, w.case, w.roles[0], "A1")
    stated(w, w.other, ProceedingParty.objects.get(proceeding=w.other, party=w.first), "A9")
    merged(w)
    found = search.search(w.user, w.case, f'person:"{NAMES[2]}"', limit=100)["results"]
    assert {"claim", "argument", "proposition", "person"} <= {r["kind"] for r in found}
    assert [r["title"] for r in found if r["kind"] == "person"] == [NAMES[2]]
    assert "A9" not in json.dumps(found, default=str)


@pytest.mark.parametrize("who", [0, 1, 2])
def test_letters_named_with_either_record(w, who):
    witness = w.person("W. Alder"), w.person("Wren Alder")
    for subject, entry in (("To a party", {"kind": "party", "id": w.roles[0].pk, "name": NAMES[0]}),
                           ("To a witness", {"kind": "person", "id": witness[0].pk, "name": "W. Alder"})):
        for status in ("draft", "sent"):
            CorrespondenceEntry.objects.create(proceeding=w.case, subject=subject, status=status, created_by=w.user,
                                               direction="outgoing", to_entries=[entry])
    merged(w)
    merge.merge(merged=witness[0], kept=witness[1], user=w.user)
    found = letters.list_correspondence_entries(w.case, party_id=w.roles[who].pk)["items"]
    assert [i["subject"] for i in found] == ["To a party"] * 2
    found = letters.list_correspondence_entries(w.case, person_id=witness[1].pk)["items"]
    assert {i["status"]: i["to_entries"][0]["name"] for i in found} == {"draft": "Wren Alder", "sent": "W. Alder"}
    stranger = ProceedingParty.objects.get(proceeding=w.other, party=w.kept)
    assert not letters.list_correspondence_entries(w.case, party_id=stranger.pk)["items"]


@pytest.mark.parametrize("status, name", [("draft", 2), ("sent", 0)])
def test_the_word_file_of_a_letter(w, status, name):
    entry = CorrespondenceEntry.objects.create(
        proceeding=w.case, subject="Made up", status=status, created_by=w.user, direction="outgoing",
        to_entries=[{"kind": "party", "id": w.roles[0].pk, "name": NAMES[0]}])
    merged(w)
    _, raw = letters.download_entry_docx(w.case, entry.pk)
    text = "\n".join(p.text for p in docx.Document(BytesIO(raw)).paragraphs)
    assert NAMES[name] in text and NAMES[2 - name] not in text


def test_the_chronology_filtered_by_an_old_address(w):
    event = w.event(date(2026, 3, 2), roles=[(w.first, "witness")])
    merged(w)
    assert [e["id"] for e in timeline(w.case, party_ids=[w.first.pk])["events"]] == [event.pk]


def test_a_saved_chronology_filter(w):
    event = w.event(date(2026, 3, 2), roles=[(w.first, "witness")])
    merged(w)
    rows = [{"field": "person", "op": "any", "values": [str(w.first.pk)]}]
    assert [e["id"] for e in timeline(w.case, filters=rows)["events"]] == [event.pk]


@pytest.mark.parametrize("path", ["analysis/timeline?lens=party&party={}", "analysis/graph?root=party:{}",
                                  "analysis/storyline?focus=party:{}"])
def test_an_old_address_shows_the_kept_person(w, path):
    w.event(date(2026, 3, 2), roles=[(w.first, "witness")])
    merged(w)
    res = w.api.get(f"/api/proceedings/acme/{path.format(w.first.pk)}")
    assert res.status_code == 200, res.content
    assert NAMES[2] in res.content.decode() and NAMES[0] not in res.content.decode()


def test_an_old_address_in_testimony(w):
    merged(w)
    assert w.api.get(f"/api/proceedings/acme/transcripts/mentions?person={w.first.pk}").status_code == 200
    stranger = Party.objects.create(name="Somebody else", kind="person")
    assert w.api.get(f"/api/proceedings/acme/transcripts/mentions?person={stranger.pk}").status_code == 404


def test_an_old_address_in_people(w):
    merged(w)
    listed = w.api.get("/api/people/across-cases?case=acme").json()
    assert listed.get("merged") == {str(w.first.pk): w.kept.pk, str(w.middle.pk): w.kept.pk}


def test_an_old_address_of_where_a_person_appears(w):
    merged(w)
    chats = w.api.get(f"/api/people/{w.first.pk}/chat-appearances?case=acme").json()
    assert [c["code"] for c in chats["cases"]] == ["acme"]


def test_names_in_chats_listed_for_an_old_address(w):
    source = w.chat(("Quinn", None, 1, None))
    ChatMention.objects.create(proceeding=w.case, source=source, party=w.first, seq=1, start=0, end=5,
                               raw_sha256="0" * 64, raw_name="Quinn", term="quinn", status="confirmed")
    merged(w)
    listed = mentions.listing(w.case, party=w.first.pk)
    assert [(g["party"]["name"], len(g["mentions"])) for g in listed["groups"]] == [(NAMES[2], 1)]


def test_chat_messages_of_an_old_person_filter(w):
    source = w.chat(("Quinn", w.first, 1, datetime(2026, 3, 2, tzinfo=UTC)))
    merged(w)
    label = source.version.evidence_item.label
    sender = ChatParticipant.objects.get()
    block = source.current_run.blocks.create(order=1, text="Made up")
    ChatMessage.objects.create(run=source.current_run, participant=sender, seq=1, sender="Quinn", block=block,
                               body_text="Made up", kind="text", line_start=1, line_end=1,
                               byte_start=0, byte_end=7, raw_sha256="0" * 64)
    res = w.api.get(f"/api/proceedings/acme/chats/{label}/messages?person=p{w.first.pk}")
    assert res.status_code == 200 and res.json()["total"] == 1, res.content


def test_the_people_chosen_for_a_report(w):
    merged(w)
    rows = [{"n": 1, "people": [{"party": w.kept.pk, "name": NAMES[2], "role": "Witness"}]}]
    assert [p["name"] for p in reports._people(rows, {"people": [w.first.pk]})] == [NAMES[2]]


def test_transactions_reviewed_for_the_merged_record(w):
    """A review of a name is never edited, so a merge leaves it on the merged record."""
    decision = w.name(w.first, w.file())
    anchor = decision.anchor
    anchor.__class__.objects.filter(pk=anchor.pk).update(segments=[{"block_id": 1, "start": 0, "end": 5}])
    row = TransactionDecision.objects.create(proceeding=w.case, anchor=anchor, actor=w.user, fingerprint=uuid4().hex,
                                             locator="page:1", accepted=True, date=date(2026, 3, 2), amount=5)
    merged(w)
    decision.refresh_from_db()
    assert decision.party_id == w.first.pk
    for case, expected in ((w.case, [row]), (w.other, [])):
        found = api_transactions._filtered(TransactionDecision.objects.all(), case, {"person": w.kept.pk})
        assert list(found) == expected


@pytest.mark.parametrize("held, sent", [(0, 2), (0, 1), (2, 0)])
def test_an_answer_saved_for_any_of_the_records_changes_the_one_there_is(w, held, sent):
    app = Application.objects.create(proceeding=w.case, title="Motion", created_by=w.user)
    request = ApplicationRequest.objects.create(application=app, summary="Costs")
    row = RequestResponsePosition.objects.create(request=request, respondent=w.roles[held], stance="opposes")
    merged(w)
    saved, created = applications.upsert_position(request, {"respondent_id": w.roles[sent].pk, "stance": "consents"})
    assert (saved.pk, created) == (row.pk, False)
    assert list(RequestResponsePosition.objects.values_list("respondent_id", "stance")) == [
        (w.roles[held].pk, "consents")]


def test_each_record_with_its_own_answer_keeps_it(w):
    app = Application.objects.create(proceeding=w.case, title="Motion", created_by=w.user)
    request = ApplicationRequest.objects.create(application=app, summary="Costs")
    for held in w.roles[:2]:
        RequestResponsePosition.objects.create(request=request, respondent=held, stance="opposes")
    merged(w)
    applications.upsert_position(request, {"respondent_id": w.roles[1].pk, "stance": "consents"})
    assert dict(RequestResponsePosition.objects.values_list("respondent_id", "stance")) == {
        w.roles[0].pk: "opposes", w.roles[1].pk: "consents"}


@pytest.mark.parametrize("chosen", [True, False])
def test_a_claim_made_from_paragraphs_is_the_kept_persons(w, chosen):
    _, version = document(w, w.roles[0], "Response")
    paragraph = ParagraphAnchor.objects.create(family_version=version, label="1", text="Made up", order=1,
                                               created_by=w.user)
    merged(w)
    register.link_paragraphs_to_claim(w.case, w.user, {
        "paragraph_ids": [paragraph.pk], "new_claim_title": "New",
        **({"advanced_by_id": w.roles[0].pk} if chosen else {})})
    assert ClaimIssue.objects.get().advanced_by_id == w.roles[2].pk

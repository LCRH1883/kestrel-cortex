from datetime import date
from io import BytesIO

import pytest

from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.chats.models import ChatMediaLink, ChatMessage
from caseorg_core.chats.tests import media_samples as chat_fixture
from caseorg_core.chats.tests.test_api import chat_base, source_for
from caseorg_core.chronology.models import Event, EventAccount, EventLink, Precision
from caseorg_core.citations.services import Segment, create_text_anchor
from caseorg_core.correspondence.models import ConversationLink, Correspondence, EmailMessage
from caseorg_core.documents import scope
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import FamilyLink, UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.review.models import Restriction

from .models import SourceOriginGroup
from .services import origins, receipt_review, suggestion_accept, suggestion_rules, suggestions
from .services.common import AnalysisError
from .test_reconciliation import payment

ROOT = "/api/proceedings/C1"
ORIGINS = f"{ROOT}/analysis/source-origins"


def passage(user, quote, name, *, text=None):
    version = ingest(user, (quote if text is None else text).encode(), name)
    run = process(version)
    block = run.blocks.exclude(text="").first()
    offset = block.text.index(quote)
    return create_text_anchor(
        version=version, user=user, run=run,
        segments=[Segment(block=block.block_key, start=offset, end=offset + len(quote))],
    )


def revoke(proceeding, version):
    UseGrant.objects.filter(proceeding=proceeding, acquisition__evidence_item=version.evidence_item).update(status="revoked")


def test_same_attributed_invoice_creates_two_scoped_links_and_keeps_other_accounts_separate(user, client):
    proceeding = Proceeding.objects.get(code="C1")
    person = Party.objects.create(name="Synthetic reviewer", kind=Party.Kind.PERSON)
    when = date(2026, 5, 5)
    event = Event.objects.create(precision=Precision.DAY, date_start=when, description="Receipt of invoice", created_by=user)
    EventLink.objects.create(event=event, proceeding=proceeding)

    def account(quote, name, recorded=when, attributed=person, *, text=None):
        anchor = passage(user, quote, name, text=text)
        EventAccount.objects.create(event=event, proceeding=proceeding, anchor=anchor, party=attributed,
                                    recorded_on=recorded, wording=quote, created_by=user, precision=Precision.UNKNOWN)
        return anchor

    first = account("I never received invoice INV-101.", "first.md")
    account("I received invoice INV-102.", "other-invoice.md")
    account("I received invoice INV-101.", "later.md", recorded=date(2026, 5, 6))
    received = "I received invoice INV-101."
    account(received, "reported.md", text=f"The witness said: **{received}**")
    account(received, "quoted.md", text=f"> {received}")
    account(received, "hypothetical.md", text=f"For example:\n{received}")
    account(received, "qualified.md", text=f"{received} That was my assumption, not what happened.")
    assert not list(receipt_review.candidates(proceeding, user))
    second = account(received, "second.md")
    candidate, = list(receipt_review.candidates(proceeding, user))
    assert {row["ref"] for row in candidate["citations"]} == {f"anchor:{first.pk}", f"anchor:{second.pk}"}
    suggestion, created = suggestions.propose(proceeding, user, candidate, origin="rule", rule="invoice_receipt")
    assert created
    kind, task, _, _ = suggestion_accept.accept(suggestion, user)
    assert kind == "task"
    detail = client.get(f"{ROOT}/tasks/{task}")
    assert detail.status_code == 200
    urls = [row["url"] for row in detail.json()["review_sources"]]
    assert urls == [f"/c/C1/read/{a.version.evidence_item.label}?v=1&anchor={a.id}" for a in (first, second)]
    assert "not a finding" in detail.json()["description"]

    supporting = payment(user, client, "supporting.csv", "50")
    EventAccount.objects.create(event=event, proceeding=proceeding, anchor=supporting.anchor, created_by=user,
                                precision=Precision.UNKNOWN)
    links = client.get(f"{ROOT}/intelligence/event-links/{event.pk}")
    assert links.status_code == 200, links.content
    assert links.json()["tasks"] == [{"id": task}]
    assert [p["id"] for p in links.json()["payments"]] == [supporting.pk]
    assert event.accounts.count() == 9
    revoke(proceeding, second.version)
    assert client.get(f"{ROOT}/tasks/{task}").status_code == 404
    assert not client.get(f"{ROOT}/intelligence/event-links/{event.pk}").json()["tasks"]
    hidden = suggestions.detail(proceeding, user, suggestion.local_id)
    assert not hidden["citations"] and not hidden["payload"]


def test_late_visible_attachment_updates_open_reference_without_revealing_hidden_family(user, client):
    anchor = passage(user, 'See attachment "packet.csv".', "letter.md")
    proceeding = Proceeding.objects.get(code="C1")
    url = f"{ROOT}/intelligence/references/{anchor.pk}"
    hidden = ingest(user, b"date,other\n2026-01-01,hidden", "packet.csv", code="C2")
    # Each case numbers its own files: give the hidden one a label the visible letter can't also have.
    hidden.evidence_item.label = "EV-7777"
    hidden.evidence_item.save(update_fields=["label"])
    FamilyLink.objects.create(parent_version=anchor.version, child_item=hidden.evidence_item, child_version=hidden,
                              role=FamilyLink.Role.ATTACHMENT, filename="packet.csv", locator="1.1")
    response = client.get(url)
    assert response.status_code == 200, response.content
    row, = response.json()["references"]
    assert not row["matches"] and not row["task"] and hidden.evidence_item.label not in response.content.decode()
    assert "no-store" in response["Cache-Control"]
    created = client.post(url, {"key": row["key"], "confirmed": True}, format="json")
    assert created.status_code == 201, created.content
    task = created.json()["task"]
    assert client.get(f"{ROOT}/tasks/{task}").json()["review_sources"]
    visible = ingest(user, b"date,other\n2026-02-02,visible", "packet.csv")
    FamilyLink.objects.create(parent_version=anchor.version, child_item=visible.evidence_item, child_version=visible,
                              role=FamilyLink.Role.ATTACHMENT, filename="packet.csv", locator="1.2")
    updated, = client.get(url).json()["references"]
    assert updated["task"] == task
    assert updated["matches"] == [{"label": visible.evidence_item.label, "version": 1, "basis": "Source family"}]
    assert client.post(url, {"key": row["key"], "confirmed": True}, format="json").status_code == 409
    revoke(proceeding, visible)
    assert not client.get(url).json()["references"][0]["matches"]


def test_prior_email_reference_requires_the_scoped_native_version(user, client):
    anchor = passage(user, 'See prior email "Synthetic delivery notice".', "reference.md")
    version = ingest(user, b"Synthetic subject snapshot", "mail-export.md")
    correspondence = Correspondence.objects.create(evidence_item=version.evidence_item, subject="Synthetic delivery notice")
    EmailMessage.objects.create(correspondence=correspondence, native_version=version, parser_version="fixture")
    url = f"{ROOT}/intelligence/references/{anchor.pk}"
    row, = client.get(url).json()["references"]
    assert row["matches"] == [{"label": version.evidence_item.label, "version": 1, "basis": "Matching email header"}]
    revoke(Proceeding.objects.get(code="C1"), version)
    assert not client.get(url).json()["references"][0]["matches"]


def test_reference_rechecks_confirmed_attachment_in_pinned_chat_without_importing_it(user, client):
    label = chat_fixture.import_zip(client, chat_fixture.make_zip())
    source = source_for(label)
    generation = source.current_run.generation
    chat = chat_base(label)
    citation = client.post(f"{chat}/anchor", {"from_seq": 2, "to_seq": 2, "gen": generation}, format="json")
    assert citation.status_code == 201, citation.content
    url = f"{ROOT}/intelligence/references/{citation.json()['id']}"
    [before] = client.get(url).json()["references"]
    assert before["name"] == chat_fixture.PHOTO and not before["matches"]
    action = {"key": before["key"], "confirmed": True}
    created = client.post(url, action, format="json")
    assert created.status_code == 201, created.content

    assert chat_fixture.index(label) == "done"
    link = ChatMediaLink.objects.select_related("media").get(source=source, media__name=chat_fixture.PHOTO)
    assert link.media.added_item_id is None
    [after] = client.get(url).json()["references"]
    assert after["key"] == before["key"] and after["task"] == created.json()["task"]
    assert after["matches"] == [{
        "label": label, "version": source.version.number, "basis": "Confirmed chat attachment",
        "chat": {"generation": generation, "message": 2, "media": link.media_id},
    }]
    assert client.post(url, action, format="json").status_code == 409

    ChatMediaLink.objects.filter(pk=link.pk).update(status=ChatMediaLink.Status.SUGGESTED)
    assert not client.get(url).json()["references"][0]["matches"]
    wrong = ChatMessage.objects.get(run=source.current_run, seq=3)
    ChatMediaLink.objects.filter(pk=link.pk).update(
        status=ChatMediaLink.Status.CONFIRMED, raw_sha256=wrong.raw_sha256, seq=wrong.seq,
    )
    assert not client.get(url).json()["references"][0]["matches"]

    ChatMediaLink.objects.filter(pk=link.pk).update(raw_sha256=link.raw_sha256, seq=link.seq)
    added = client.post(f"{chat}/media/add", {"ids": [link.media_id]}, format="json")
    assert added.status_code == 200, added.content
    link.media.refresh_from_db()
    assert link.media.added_item_id
    assert client.get(url).json()["references"][0]["matches"] == after["matches"]
    Restriction.objects.create(item=link.media.added_item, category=Restriction.Category.SEALED, created_by=user)
    hidden = client.get(url)
    assert hidden.status_code == 200 and not hidden.json()["references"][0]["matches"]
    assert link.media.added_item.label.encode() not in hidden.content


def source_copy(user, proceeding, version, data, request_id):
    return import_file(user=user, stream=BytesIO(data), filename=version.original_name, proceeding=proceeding,
                       request_id=request_id, attach_to=version.evidence_item, synthetic=True)


def test_forward_lead_requires_both_native_versions_and_preserves_separate_accounts(user, client):
    proceeding = Proceeding.objects.get(code="C1")
    original = passage(user, "Delivery was scheduled for Friday.", "original.md")
    forwarded = passage(user, "Forwarded: Delivery was scheduled for Friday.", "forwarded.md")
    event = Event.objects.create(precision=Precision.UNKNOWN, description="Synthetic delivery", created_by=user)
    EventLink.objects.create(event=event, proceeding=proceeding)
    for anchor in (original, forwarded):
        EventAccount.objects.create(event=event, proceeding=proceeding, anchor=anchor, created_by=user,
                                    precision=Precision.UNKNOWN)
    target, source = [
        EmailMessage.objects.create(native_version=anchor.version, parser_version="fixture",
                                    correspondence=Correspondence.objects.create(evidence_item=anchor.version.evidence_item))
        for anchor in (original, forwarded)
    ]
    ConversationLink.objects.create(source=source, target=target, type=ConversationLink.Type.FORWARD,
                                    basis=ConversationLink.Basis.HEADER)
    ids = sorted([original.version.evidence_item_id, forwarded.version.evidence_item_id])
    key = f"quote:{ids[0]}-{ids[1]}"
    links_url = f"{ROOT}/intelligence/event-links/{event.pk}"
    [candidate] = [c for c in client.get(ORIGINS).json()["candidates"] if c["key"] == key]
    assert candidate["reason"] == "quoted_message" and not candidate["counted_once"]
    assert sorted(i["id"] for i in candidate["items"]) == ids
    assert client.get(links_url).json()["origins"] == [{"key": key, "group": None}]
    [proposal] = [c for c in suggestion_rules.origin_candidates(proceeding) if c["idempotency_key"].endswith(key)]
    suggestion, created = suggestions.propose(proceeding, user, proposal, origin="rule", rule="origin_candidates")
    assert created
    group_input = {"label": "Forward and original", "candidate": key, "item_ids": ids}

    for anchor in (original, forwarded):
        version = anchor.version
        alternate = source_copy(user, proceeding, version, f"Separate export {version.pk}, no message metadata.".encode(),
                                f"another-version-{version.pk}").version
        grant = UseGrant.objects.filter(proceeding=proceeding, acquisition__evidence_item=version.evidence_item,
                                        acquisition__blob_id=version.blob_id)
        assert grant.update(status="revoked") == 1
        assert list(scope.visible_versions(proceeding, version.evidence_item)) == [alternate]
        assert all(c["key"] != key for c in client.get(ORIGINS).json()["candidates"])
        assert not client.get(links_url).json()["origins"]
        assert not suggestions.detail(proceeding, user, suggestion.local_id)["payload"]
        assert client.post(ORIGINS, group_input, format="json").status_code == 409
        with pytest.raises(AnalysisError) as error:
            suggestions.review(proceeding, user, suggestion.local_id, {"action": "accept", "revision": suggestion.revision})
        assert error.value.code == "reference_changed"
        grant.update(status="approved")

    accepted = suggestions.review(proceeding, user, suggestion.local_id, {"action": "accept", "revision": suggestion.revision})
    group = SourceOriginGroup.objects.get(pk=accepted.accepted_id)
    assert group.review_status == "proposed"
    assert sorted(group.members.values_list("evidence_item_id", flat=True)) == ids
    assert client.get(links_url).json()["origins"] == [{"key": key, "group": group.local_id}]
    assert sorted(event.accounts.values_list("anchor_id", flat=True)) == sorted([original.pk, forwarded.pk])
    counts = origins.count_sources(Proceeding.objects.get(pk=proceeding.pk), anchors=[original, forwarded])
    assert (counts["items"], counts["occurrences"], counts["origins"], counts["unreviewed_candidates"]) == (2, 2, 2, 1)


def test_attachment_lead_requires_linked_child_version_and_acquisition(user, client):
    proceeding = Proceeding.objects.get(code="C1")
    first = ingest(user, b"Synthetic first parent", "first.md")
    second = ingest(user, b"Synthetic second parent", "second.md")
    data = b"Date,Amount\n2026-05-01,25.00\n"
    child = ingest(user, data, "child.csv")
    original = child.evidence_item.acquisitions.get(blob=child.blob)
    alternative = source_copy(user, proceeding, child, b"Date,Amount\n2026-06-01,33.00\n", "alternate-child").version
    another = source_copy(user, proceeding, child, data, "same-child-bytes").acquisition
    for index, (parent, acquisition) in enumerate([(first, original), (second, another)]):
        FamilyLink.objects.create(parent_version=parent, child_item=child.evidence_item, child_version=child,
                                  child_acquisition=acquisition, role=FamilyLink.Role.ATTACHMENT,
                                  locator=f"1.{index + 1}", filename="child.csv")

    def repeated():
        return [c for c in client.get(ORIGINS).json()["candidates"] if c["key"] == f"family:{child.evidence_item_id}"]

    assert len(repeated()) == 1
    UseGrant.objects.filter(acquisition=another, proceeding=proceeding).update(status="revoked")
    assert scope.visible_versions(proceeding, child.evidence_item).filter(pk=child.pk).exists()
    assert not repeated()
    UseGrant.objects.filter(acquisition=original, proceeding=proceeding).update(status="revoked")
    FamilyLink.objects.filter(child_version=child).update(child_acquisition=None)
    assert list(scope.visible_versions(proceeding, child.evidence_item)) == [alternative]
    assert not repeated()

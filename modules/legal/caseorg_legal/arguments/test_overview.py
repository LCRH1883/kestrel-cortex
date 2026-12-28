"""The evidence inspector only links to records accessible in the current proceeding."""

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.chronology.models import Event, EventAccount, EventLink, EventRelation, RelationSource
from caseorg_core.citations.testing import grant, make_source
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.tests.test_numbers import ingest
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction
from caseorg_legal.analysis.models import FactualProposition
from caseorg_legal.binders.models import Binder, BinderEdition, BinderLeaf, BinderPlacement
from caseorg_legal.register.correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, DocumentType

from .models import Argument, ArgumentEvidence, EvidenceUse
from .tests import PAGE, PASSWORD, anchor, client, link, procs, source  # noqa: F401


@pytest.fixture
def user(db):
    """Use just the case and target IDs needed by the arguments fixtures."""
    case = Proceeding.objects.create(code="C1", label="Test case")
    Proceeding.objects.create(code="C2", label="Second case")
    Proceeding.objects.create(code="C3", label="Unrelated case")
    ClaimIssue.objects.create(proceeding=case, local_id="A2", title="Approval pending")
    return get_user_model().objects.create_user(username="tester", password=PASSWORD)


def overview(client, code="C1", label="EV-8001"):
    return client.get(f"/api/proceedings/{code}/evidence/{label}/overview")


def destinations(response):
    assert response.status_code == 200, response.content
    return {group["heading"]: [row["url"] for row in group["links"]] for group in response.json()}


def test_overview_is_scoped_read_only_and_deduplicates_each_destination(client, user, source, procs):
    assert overview(client, "C3").status_code == 404
    assert overview(client).json() == []
    assert client.post("/api/proceedings/C1/evidence/EV-8001/overview", {}, format="json").status_code == 405
    case = procs["C1"]
    first = anchor(client)
    second = client.post("/api/proceedings/C1/anchors", {
        "label": source[0].label, "version": 1, "page": 1, "start": 0, "end": 10,
    }, format="json").json()["id"]
    prop = FactualProposition.objects.create(proceeding=case, local_id="P88", text="Synthetic detail", created_by=user)
    use = EvidenceUse.objects.get(pk=link(
        client, claim="A2", proposition=prop.local_id, anchor_id=first, direction="supports"
    ).json()["id"])
    assert link(client, claim="A2", anchor_id=second, direction="context").status_code == 201
    arg = Argument.objects.create(proceeding=case, claim=use.claim, side="ours", title="Timeline", author=user)
    ArgumentEvidence.objects.create(argument=arg, evidence_use=use, role="supports")
    event = Event.objects.create(description="Review", precision="unknown", created_by=user)
    EventLink.objects.create(proceeding=case, event=event)
    EventLink.objects.create(proceeding=procs["C2"], event=event)
    EventAccount.objects.create(event=event, proceeding=case, evidence_use=use, precision="unknown", created_by=user)
    EventAccount.objects.create(event=event, proceeding=case, anchor_id=second, precision="unknown", created_by=user)
    assert destinations(overview(client)) == {
        "Allegations": ["/c/C1/claims/A2"],
        "Propositions": ["/c/C1/analysis/matrix?proposition=P88"],
        "Arguments": [f"/c/C1/authorities?tab=arguments&arg={arg.id}"],
        "Events": [f"/c/C1/chronology?event={event.id}"],
    }
    assert overview(client, "C2").json() == []
    # A second acquisition keeps the version visible but cannot stand in for the revoked use.
    grant(user, case, source[0], source[1].blob)
    UseGrant.objects.filter(proceeding=case, acquisition=source[2]).update(status=UseGrant.Status.REVOKED)
    assert destinations(overview(client)) == {"Events": [f"/c/C1/chronology?event={event.id}"]}
    EventLink.objects.filter(event=event, proceeding=case).delete()
    assert overview(client).json() == []
    Restriction.objects.create(item=source[0], category="sealed", created_by=user)
    assert overview(client).status_code == 404


def test_relationship_needs_both_events_and_all_its_sources(client, user, source, procs):
    start, end = [Event.objects.create(description=title, precision="unknown", created_by=user)
                  for title in ("First", "Last")]
    relation = EventRelation.objects.create(from_event=start, to_event=end, kind="precedes", created_by=user)
    RelationSource.objects.create(relation=relation, anchor_id=anchor(client), created_by=user)
    EventLink.objects.create(proceeding=procs["C1"], event=start)
    assert overview(client).json() == []
    EventLink.objects.create(proceeding=procs["C1"], event=end)
    assert destinations(overview(client)) == {"Events": [f"/c/C1/chronology?event={e.id}" for e in (start, end)]}
    other, _, _ = make_source(user, procs["C1"], "EV-8002", [(PAGE, "embedded")])
    also = client.post("/api/proceedings/C1/anchors", {
        "label": other.label, "version": 1, "page": 1, "start": 0, "end": 10,
    }, format="json").json()["id"]
    RelationSource.objects.create(relation=relation, anchor_id=also, created_by=user)
    Restriction.objects.create(item=other, category="sealed", created_by=user)
    assert overview(client).json() == []


def test_message_and_attachment_copies_link_to_the_scoped_parent_email(client, user, procs):
    mail = ingest(user, fixtures.email_a())
    url = f"/api/proceedings/C1/correspondence/{mail.label}"
    result = client.patch(f"{url}/evidence-status", {"in_evidence": True, "include_attachments": True}, format="json")
    assert result.status_code == 200, result.content
    payload = result.json()
    assert payload["attachments"]
    labels = [payload["evidence_label"], *(copy["evidence_label"] for copy in payload["attachments"])]
    for label in labels:
        assert destinations(overview(client, label=label)) == {"Correspondence": [f"/c/C1/correspondence/{mail.label}"]}
    assert client.get(url).status_code == 200
    native = EvidenceItem.objects.get(label=mail.label).acquisitions.get()
    make_source(user, procs["C1"], mail.label, [(PAGE, "embedded")], blob_seed="unrelated version")
    Restriction.objects.create(acquisition=native, category="sealed", created_by=user)
    assert client.get(url).status_code == 404
    for label in labels:
        assert overview(client, label=label).json() == []


def test_only_visible_versions_connect_letters_register_and_binder(client, user, source, procs):
    case = procs["C1"]
    item, version, acquisition, _ = source
    letter = CorrespondenceEntry.objects.create(proceeding=case, subject="Request", created_by=user, promoted_evidence=item)
    CorrespondenceEntryVersion.objects.create(entry=letter, version_number=1, document_version=version, created_by=user)
    CorrespondenceEntryVersion.objects.create(entry=letter, version_number=2, created_by=user)
    kind = DocumentType.objects.create(code="synthetic", name="Example", home_class=3)
    family = DocumentFamily.objects.create(proceeding=case, display_label="Record", home_class=3, doc_type=kind, created_by=user)
    delivery = ingest(user, fixtures.email_a())
    email = EvidenceItem.objects.get(label=delivery.label)
    DocumentFamilyVersion.objects.create(
        family=family, document_version=version, version_number=1, created_by=user,
        source_correspondence=email, acquisition=acquisition,
    )
    binder = Binder.objects.create(proceeding=case, title="Hearing", created_by=user)
    edition = BinderEdition.objects.create(binder=binder, number=1)
    leaf = BinderLeaf.objects.create(edition=edition, volume=1, leaf=1, version=version, source_page=1)
    BinderPlacement.objects.create(edition=edition, leaf=leaf, version=version, page_start=1, page_end=1)
    assert destinations(overview(client)) == {
        "Correspondence": [f"/c/C1/correspondence/{email.label}", f"/c/C1/correspondence/letter-{letter.id}"],
        "Court documents": [f"/c/C1/documents/{family.id}"],
        "Binders": [f"/c/C1/binders?edition={edition.id}"],
    }
    assert overview(client, "C2").json() == []
    make_source(user, case, item.label, [(PAGE, "embedded")], blob_seed="replacement")
    other = grant(user, case, item, version.blob)
    Restriction.objects.create(acquisition=acquisition, category="sealed", created_by=user)
    # The version is still available. The register relies on the specific sealed acquisition.
    assert destinations(overview(client)) == {
        "Correspondence": [f"/c/C1/correspondence/letter-{letter.id}"],
        "Binders": [f"/c/C1/binders?edition={edition.id}"],
    }
    Restriction.objects.create(acquisition=other, category="sealed", created_by=user)
    assert overview(client).json() == []


def test_drafts_that_quote_or_link_to_the_item_are_listed(client, user, source, procs, isolated_vault):
    from django.utils import timezone

    from caseorg_core.citations.models import Anchor
    from caseorg_core.drafts import services as draft_services
    from caseorg_core.drafts.models import DocumentSourceLink, NoteBlockLink, WorkingDocument

    case = procs["C1"]
    passage = Anchor.objects.get(pk=anchor(client))

    def note(title, proceeding=case):
        return draft_services.create_document(proceeding=proceeding, user=user, title=title, content="Synthetic text.",
                                              origin=WorkingDocument.Origin.BLANK)

    quoting = note("Reply to the respondent")
    DocumentSourceLink.objects.create(revision=quoting.head, position=1, anchor=passage, version=passage.version,
                                      original_quote="The approval")
    linking = note("Hearing notes")
    NoteBlockLink.objects.create(document=linking, block_excerpt="See EV-8001", target_kind="evidence",
                                 target_ref="EV-8001", target_label="EV-8001", target_url="/c/C1/evidence/EV-8001",
                                 created_by=user)
    archived = note("Old outline")
    DocumentSourceLink.objects.create(revision=archived.head, position=1, anchor=passage, version=passage.version,
                                      original_quote="The approval")
    archived.archived_at = timezone.now()
    archived.save(update_fields=["archived_at"])
    note("Unrelated note")

    found = destinations(overview(client))
    assert found["Drafts"] == [f"/c/C1/drafts/{linking.id}", f"/c/C1/drafts/{quoting.id}"]
    assert "Drafts" not in destinations(overview(client, "C2")), "a draft in C1 is not listed in C2"

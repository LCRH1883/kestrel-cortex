"""Numbered kinds: evidence EV-, correspondence COR- (and app areas), editable prefixes, old labels, copies."""

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import copies, fixtures, numbering, placement, scope
from caseorg_core.documents.models import CaseEvidence, EvidenceItem, LabelAlias
from caseorg_core.documents.tests import client, run_pending_jobs, upload  # noqa: F401 - fixtures
from caseorg_core.review import policy, services
from caseorg_core.review.restrictions import create_restriction

pytestmark = pytest.mark.django_db(transaction=True)


def _pdf(text="Synthetic letter"):
    return fixtures.text_pdf([[text]])


def test_a_file_saved_into_correspondence_gets_its_own_number(client, isolated_vault):  # noqa: F811
    ev = upload(client, _pdf("one")).json()
    cor = upload(client, _pdf("two"), placed_in="correspondence").json()
    assert ev["label"].startswith("EV-")
    assert cor["label"] == "COR-0001"
    item = EvidenceItem.objects.get(label="COR-0001")
    assert item.area == "correspondence"
    assert CaseEvidence.objects.get(evidence_item=item).placed_in == "correspondence"
    # Not in the evidence list.
    assert "COR-0001" not in [r["label"] for r in client.get("/api/proceedings/C1/evidence").json()
                              if not r["placed_in"]]


def test_placing_an_item_never_renumbers_it(client, isolated_vault):  # noqa: F811
    label = upload(client, _pdf()).json()["label"]
    item = EvidenceItem.objects.get(label=label)
    c1 = Proceeding.objects.get(code="C1")
    with pytest.raises(ValueError, match="stays evidence"):
        placement.place(c1, item, "correspondence")
    item.refresh_from_db()
    assert item.label == label and item.area == ""
    assert not LabelAlias.objects.filter(label=label).exists()


def test_prefixes_can_be_changed_for_new_numbers_only(client, isolated_vault):  # noqa: F811
    upload(client, _pdf("a"), placed_in="correspondence")
    res = client.patch("/api/settings/numbering", {"prefixes": {"correspondence": "let"}}, format="json")
    assert res.status_code == 200, res.content
    kinds = {k["area"]: k for k in res.json()["kinds"]}
    assert kinds["correspondence"]["prefix"] == "LET-"
    assert kinds["correspondence"]["per_case"] is True
    assert kinds["correspondence"]["next_label"] == "LET-0001"
    assert upload(client, _pdf("b"), placed_in="correspondence").json()["label"] == "LET-0002"
    assert EvidenceItem.objects.filter(label="COR-0001").exists()  # the old one keeps its number


def test_two_kinds_cannot_share_a_prefix(client):  # noqa: F811
    res = client.patch("/api/settings/numbering", {"prefixes": {"correspondence": "EV-"}}, format="json")
    assert res.status_code == 400
    assert "can't both use EV-" in res.json()["detail"]
    assert client.patch("/api/settings/numbering", {"prefixes": {"correspondence": "a b"}},
                        format="json").status_code == 400


def test_a_copy_inside_a_case_keeps_the_privilege_tag_and_restrictions(client, isolated_vault):  # noqa: F811
    item = EvidenceItem.objects.get(label=upload(client, _pdf()).json()["label"])
    c1, user = Proceeding.objects.get(code="C1"), item.created_by
    services.record_assessment(item=item, user=user, state="asserted", grounds=["solicitor_client"], proceeding=c1)
    create_restriction(item=item, category="private", audience="shared", basis="Undertaking", user=user)
    copy = copies.copy_item(item, "court_documents", user=user, proceedings=[c1])
    for one in (item, copy):
        assert not policy.decide(user, c1, item=one, destination=policy.HOSTED_AI).allowed
        assert not policy.decide(user, c1, item=one, destination=policy.EXPORT_SHARED).allowed
        assert policy.decide(user, c1, item=one, destination=policy.LOCAL_AI).allowed
    assert copy.privilege_assessments.get().state == "asserted" and copy.restrictions.get().basis == "Undertaking"
    assert item.privilege_assessments.count() == item.restrictions.count() == 1


def test_a_copy_is_a_separate_item_on_the_same_bytes(client, isolated_vault):  # noqa: F811
    label = upload(client, _pdf(), placed_in="correspondence").json()["label"]
    item = EvidenceItem.objects.get(label=label)
    c1 = Proceeding.objects.get(code="C1")
    copy = copies.copy_item(item, "", user=item.created_by, proceedings=[c1])
    assert copy.label.startswith("EV-") and copy.area == "" and copy.copied_from == item
    assert copy.versions.get().blob_id == item.versions.get().blob_id
    assert scope.item_or_404(c1, copy.label) == copy
    assert CaseEvidence.objects.get(evidence_item=copy, proceeding=c1).placed_in == ""
    run_pending_jobs()
    # Trashing the copy leaves the letter alone.
    client.post(f"/api/proceedings/C1/evidence/{copy.label}/trash", {}, format="json")
    item.refresh_from_db()
    assert item.trashed_at is None


def test_next_label_continues_after_existing_labels_of_the_prefix(client):  # noqa: F811
    user = EvidenceItem.objects.first().created_by if EvidenceItem.objects.exists() else None
    if user is None:
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.first()
    EvidenceItem.objects.create(label="COR-0041", title="t", created_by=user, area="correspondence")
    assert numbering.next_label("correspondence") == "COR-0042"


def test_mark_as_evidence_copies_a_letter_and_leaves_it_alone(client, isolated_vault):  # noqa: F811
    label = upload(client, _pdf("a letter"), placed_in="correspondence").json()["label"]
    res = client.post(f"/api/proceedings/C1/evidence/{label}/mark-as-evidence", {}, format="json")
    assert res.status_code == 201, res.content
    body = res.json()
    assert body["label"].startswith("EV-") and body["copied_from"] == label and body["copied_from_version"] == 1
    detail = client.get(f"/api/proceedings/C1/evidence/{body['label']}").json()
    assert detail["copied_from"] == {"label": label, "version": 1} and detail["area"] == ""
    assert client.get(f"/api/proceedings/C1/evidence/{label}").json()["evidence_copies"] == [body["label"]]
    # Evidence can't be marked as evidence again.
    assert client.post(f"/api/proceedings/C1/evidence/{body['label']}/mark-as-evidence", {},
                       format="json").status_code == 400


def test_mark_as_evidence_pins_the_selected_litigation_copy(client, isolated_vault):
    from caseorg_core.audit.models import AuditEvent
    from caseorg_core.citations.testing import grant
    from caseorg_core.documents.models import DocumentVersion, UseGrant
    from caseorg_core.sync.identity import uuid_for

    label = upload(client, _pdf("synthetic copy selection"), placed_in="correspondence").json()["label"]
    item = EvidenceItem.objects.get(label=label)
    c1, c2 = (Proceeding.objects.get(code=code) for code in ("C1", "C2"))
    original = item.acquisitions.get()
    UseGrant.objects.filter(acquisition=original).update(purpose=UseGrant.Purpose.HEARING)
    hearing_name = original.original_filename
    selected = grant(item.created_by, c1, item, original.blob)
    selected.original_filename = "synthetic-selected.pdf"
    selected.received_from = "Synthetic producing party"
    selected.conditions = "Case work only"
    selected.save(update_fields=["original_filename", "received_from", "conditions"])
    other_case = grant(item.created_by, c2, item, original.blob)
    other_label = upload(client, _pdf("different bytes"), placed_in="correspondence").json()["label"]
    foreign_item = EvidenceItem.objects.get(label=other_label)
    unrelated = foreign_item.acquisitions.get()
    later = DocumentVersion.objects.create(
        evidence_item=item, number=2, blob=unrelated.blob, original_name="synthetic-v2.pdf", kind="pdf",
        created_by=item.created_by,
    )
    wrong_version = grant(item.created_by, c1, item, later.blob)
    url = f"/api/proceedings/C1/evidence/{label}/mark-as-evidence"

    for forbidden in (original, other_case, unrelated, wrong_version):
        refused = client.post(url, {"version": 1, "acquisition_id": forbidden.pk}, format="json")
        assert refused.status_code == 404, refused.content
    assert not item.evidence_copies.exists()

    legacy = client.post(url, {"version": 1}, format="json")
    assert legacy.status_code == 201, legacy.content
    legacy_copy = EvidenceItem.objects.get(label=legacy.json()["label"])
    assert legacy_copy.acquisitions.get().original_filename == hearing_name

    body = {"version": 1, "acquisition_id": selected.pk}
    response = client.post(url, body, format="json")
    assert response.status_code == 201, response.content
    pinned = EvidenceItem.objects.get(label=response.json()["label"])
    assert pinned.pk != legacy_copy.pk and pinned.copied_from == item
    new_copy = pinned.acquisitions.get()
    assert (new_copy.original_filename, new_copy.received_from, new_copy.conditions) == (
        selected.original_filename, selected.received_from, selected.conditions,
    )
    assert pinned.versions.get().blob_id == selected.blob_id
    event = AuditEvent.objects.get(
        proceeding=c1, detail__source_acquisition_uuid=str(uuid_for(selected)),
    )
    assert event.detail["copy_acquisition_uuid"] == str(uuid_for(new_copy))
    assert client.post(url, body, format="json").json() == response.json()
    assert legacy_copy.acquisitions.get().original_filename == hearing_name

    UseGrant.objects.filter(acquisition=selected).update(status=UseGrant.Status.REVOKED)
    refused = client.post(url, body, format="json")
    assert refused.status_code == 404, refused.content
    assert item.evidence_copies.count() == 2


def test_explicit_evidence_copy_rolls_back_if_provenance_cannot_be_recorded(client, isolated_vault, monkeypatch):
    label = upload(client, _pdf("synthetic audit rollback"), placed_in="correspondence").json()["label"]
    item = EvidenceItem.objects.get(label=label)
    monkeypatch.setattr(copies.audit, "record", lambda *args, **kwargs: None)
    response = client.post(f"/api/proceedings/C1/evidence/{label}/mark-as-evidence", {
        "version": 1, "acquisition_id": item.acquisitions.get().pk,
    }, format="json")
    assert response.status_code == 503, response.content
    assert not item.evidence_copies.exists()

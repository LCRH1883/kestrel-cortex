"""Undoing "File in a case": the right number comes back from filing, and undoing it releases the message, so filing
it next in another case gives one item with its attachments. Anything a case still needs is never released.
Synthetic data only."""

import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures as mail
from caseorg_core.correspondence.services import sorting
from caseorg_core.documents import kept_uses, scope, vault
from caseorg_core.documents.models import (
    Acquisition, Blob, CaseEvidence, DocumentVersion, EvidenceFlag, EvidenceItem, UseGrant,
)
from caseorg_core.review.models import ItemTag, PrivilegeAssessment, Tag

pytestmark = pytest.mark.django_db


def case(code):
    return Proceeding.objects.get(code=code)


def add_mail(client, data=None, name="invoices.eml"):
    r = client.post("/api/imports/mail-files", {
        "files": [SimpleUploadedFile(name, data or mail.email_d())], "request_ids": [uuid.uuid4().hex],
    }, format="multipart")
    assert r.status_code == 200, r.content
    return Acquisition.objects.get(evidence_item__label=r.json()["results"][0]["label"],
                                   evidence_item__proceeding__isnull=True)


def file_in(client, acq, *codes, **query):
    url = "/api/inbox/bulk" + ("?dry_run=1" if query.get("dry_run") else "")
    r = client.post(url, {"ids": [acq.pk], "action": "assign", "proceedings": list(codes)}, format="json")
    assert r.status_code == 200, r.content
    return [c["items"][0] for c in r.json()["cases"]]


def undo(client, code, label, status=200):
    r = client.post(f"/api/proceedings/{code}/evidence/{label}/move",
                    {"to": "inbox", "reason": "Removed from this case"}, format="json")
    assert r.status_code == status, r.content
    return r.json()


def to_file(client):
    rows = client.get("/api/inbox", {"correspondence": "1", "no_case": "1"}).json()["results"]
    return {row["id"] for row in rows}


def family(acq):
    return [a.evidence_item for a in sorting.with_parts([Acquisition.objects.get(pk=acq.pk)])]


def seen_in(code, items):
    return set(scope.visible_items(case(code)).filter(pk__in=[i.pk for i in items]).values_list("pk", flat=True))


def test_filing_returns_the_number_the_message_has_in_the_case(client):
    first = add_mail(client)
    file_in(client, first, "C1")
    second = add_mail(client, mail.email_b())
    taken = EvidenceItem.objects.get(acquisitions=first).label
    EvidenceItem.objects.filter(acquisitions=second).update(label=taken)  # the Inbox numbers on its own

    row = file_in(client, second, "C1")[0]

    item = EvidenceItem.objects.get(acquisitions=second)
    assert item.label != taken
    assert row["label"] == item.label, "Undo is asked for by this number"
    undo(client, "C1", row["label"])
    assert not seen_in("C1", [item])


def test_file_undo_file_elsewhere_gives_one_item_with_its_attachments(client):
    acq = add_mail(client)
    items = family(acq)
    assert len(items) >= 4
    before = EvidenceItem.objects.count()
    label = file_in(client, acq, "C1")[0]["label"]
    old = {b.pk: b.path for b in Blob.objects.filter(proceeding=case("C1"), versions__evidence_item__in=items)}

    undo(client, "C1", label)
    assert acq.pk in to_file(client)

    row = file_in(client, acq, "C3")[0]

    assert EvidenceItem.objects.count() == before, "no copy is made"
    assert row["copied"] is False
    assert acq.pk not in to_file(client), "it is off To file"
    c3 = case("C3")
    for item in items:
        item.refresh_from_db()
        assert item.proceeding_id == c3.pk
        version, receipt = item.versions.get(), item.acquisitions.get()
        assert version.blob.proceeding_id == c3.pk and receipt.blob_id == version.blob_id
        assert vault.verify(version.blob)
    assert seen_in("C3", items) == {i.pk for i in items}
    assert seen_in("C1", items) == set()
    assert not CaseEvidence.objects.filter(proceeding=case("C1"), evidence_item__in=items).exists()
    assert row["label"] == EvidenceItem.objects.get(acquisitions=acq).label
    # The files C1 held are still there, unchanged.
    for pk, path in old.items():
        assert path.exists() and vault.verify(Blob.objects.get(pk=pk))
    # Both steps stay on record.
    actions = list(AuditEvent.objects.filter(proceeding=c3).values_list("action", flat=True)) + list(
        AuditEvent.objects.filter(proceeding=case("C1")).values_list("action", flat=True))
    assert "evidence.moved" in actions
    root = UseGrant.objects.filter(acquisition=acq)
    assert {(g.proceeding.code, g.status) for g in root} == {("C1", "revoked"), ("C3", "approved")}
    # And it can be undone and filed back.
    undo(client, "C3", row["label"])
    file_in(client, acq, "C1")
    assert EvidenceItem.objects.count() == before
    assert seen_in("C1", items) == {i.pk for i in items} and not seen_in("C3", items)


def filed_and_undone(client):
    acq = add_mail(client)
    label = file_in(client, acq, "C1")[0]["label"]
    return acq, family(acq), label


def refused(client, acq, code="C3"):
    """Filing it elsewhere is refused in plain words, in the preview too, and changes nothing."""
    before = (EvidenceItem.objects.count(), Blob.objects.count(), UseGrant.objects.count())
    warning = file_in(client, acq, code, dry_run=True)[0]["warnings"][0]
    r = client.post("/api/inbox/bulk", {"ids": [acq.pk], "action": "assign", "proceedings": [code]}, format="json")
    assert r.status_code == 400, r.content
    assert r.json()["detail"] == warning
    assert (EvidenceItem.objects.count(), Blob.objects.count(), UseGrant.objects.count()) == before
    assert all(i.proceeding_id == case("C1").pk for i in family(acq))
    assert acq.pk in to_file(client)
    return warning


def test_undo_says_it_is_released(client):
    _acq, _items, label = filed_and_undone(client)
    answer = undo(client, "C1", label)
    assert answer["released"] is True and answer["not_released"] == []


@pytest.mark.parametrize("which", ["message", "attachment"])
def test_a_record_in_the_case_keeps_the_message_and_its_attachments(client, user, which):
    acq, items, label = filed_and_undone(client)
    used = items[0] if which == "message" else items[1]
    EvidenceFlag.objects.create(proceeding=case("C1"), evidence_item=used, importance="critical")

    answer = undo(client, "C1", label)

    assert answer["released"] is False
    assert "C1 has records of it" in answer["not_released"][0]
    assert "File it in C1 again first" in refused(client, acq)
    # The way out works: back in C1, then a full copy for C3.
    file_in(client, acq, "C1")
    row = file_in(client, acq, "C3")[0]
    assert row["copied"] is True
    copy = EvidenceItem.objects.get(proceeding=case("C3"), label=row["label"])
    assert copy.versions.count() == 1 and seen_in("C3", [copy])
    assert seen_in("C1", items) == {i.pk for i in items}


def test_a_court_record_keeps_it_and_is_named(client, monkeypatch):
    acq, items, label = filed_and_undone(client)
    pk = items[0].pk
    monkeypatch.setitem(kept_uses._REGISTRY, "test_frozen", lambda p, i: [
        {"kind": "frozen_binder_edition", "label": "Trial book", "blocks_delete": True,
         "detail": "Frozen binder edition 1 of Trial book already contains it."}] if i.pk == pk else [])
    answer = undo(client, "C1", label)
    assert answer["not_released"] == ["Frozen binder edition 1 of Trial book already contains it."]
    assert "Trial book" in refused(client, acq)


def test_not_knowing_counts_as_in_use(client, monkeypatch):
    acq, _items, label = filed_and_undone(client)
    monkeypatch.setitem(kept_uses._REGISTRY, "test_broken", lambda p, i: 1 / 0)
    assert undo(client, "C1", label)["released"] is False
    assert "could not be checked" in refused(client, acq)


def test_a_not_for_court_tag_made_for_the_case_keeps_it(client, user):
    from caseorg_core.review.services import record_assessment

    acq, items, label = filed_and_undone(client)
    record_assessment(item=items[0], user=user, state=PrivilegeAssessment.State.ASSERTED, proceeding=case("C1"))
    assert undo(client, "C1", label)["released"] is False
    refused(client, acq)


def test_a_tag_that_applies_everywhere_goes_with_it(client, user):
    acq, items, label = filed_and_undone(client)
    ItemTag.objects.create(item=items[0], tag=Tag.objects.create(name="Roof"), added_by=user)
    assert undo(client, "C1", label)["released"] is True
    file_in(client, acq, "C3")
    assert ItemTag.objects.filter(item=items[0]).exists()


def test_a_half_finished_undo_leaves_everything_where_it_was(client):
    """Only the message was withdrawn (Revoke use): its attachments are still used, so nothing is split up."""
    acq, items, _label = filed_and_undone(client)
    grant = UseGrant.objects.get(acquisition=acq)
    r = client.post(f"/api/proceedings/C1/grants/{grant.pk}/revoke", {"reason": "Wrong case"}, format="json")
    assert r.status_code == 200, r.content
    assert "C1 still uses it or one of its attachments" in refused(client, acq)
    assert seen_in("C1", items) == {i.pk for i in items[1:]}


def test_a_repeated_or_late_undo_changes_nothing(client):
    acq, items, label = filed_and_undone(client)
    undo(client, "C1", label)
    undo(client, "C1", label, status=404)
    file_in(client, acq, "C3")
    undo(client, "C1", label, status=404)
    assert seen_in("C3", items) == {i.pk for i in items}
    # Nor can the old case take it back by approving its old permission again.
    old = UseGrant.objects.get(acquisition=acq, proceeding=case("C1"))
    r = client.post(f"/api/proceedings/C1/grants/{old.pk}/approve", {"reason": "Again"}, format="json")
    assert r.status_code == 400 and "another case" in r.json()["detail"]
    assert not seen_in("C1", items)


def test_a_missing_file_stops_the_filing_and_nothing_changes(client):
    acq, items, label = filed_and_undone(client)
    undo(client, "C1", label)
    path = DocumentVersion.objects.get(evidence_item=items[-1]).blob.path
    kept = path.with_suffix(".away")
    path.rename(kept)
    try:
        r = client.post("/api/inbox/bulk", {"ids": [acq.pk], "action": "assign", "proceeding": "C3"}, format="json")
        assert r.status_code == 400 and "nothing was filed" in r.json()["detail"]
    finally:
        kept.rename(path)
    assert {i.proceeding_id for i in family(acq)} == {case("C1").pk}
    assert not UseGrant.objects.filter(acquisition=acq, proceeding=case("C3")).exists()
    file_in(client, acq, "C3")
    assert seen_in("C3", items) == {i.pk for i in items}


def test_in_two_cases_the_other_one_loses_nothing(client):
    acq = add_mail(client)
    one, two = file_in(client, acq, "C1", "C2")
    assert one["copied"] is False and two["copied"] is True
    copy = EvidenceItem.objects.get(proceeding=case("C2"), label=two["label"])
    undo(client, "C1", one["label"])
    file_in(client, acq, "C3")
    assert seen_in("C2", [copy]) and seen_in("C3", family(acq))


def test_the_reasons_told_in_a_case_do_not_name_another(client):
    from caseorg_core.documents import release

    found = [release.Hold(case("C2").pk, "C2 has records of it: tasks."), release.Hold(case("C1").pk, "C1 has it.")]
    assert release.told_in(case("C1"), found) == ["It is still used outside this case.", "C1 has it."]


def test_the_old_case_can_be_erased_without_touching_the_message(client, user):
    from caseorg_core.cases import trash

    acq, items, label = filed_and_undone(client)
    undo(client, "C1", label)
    file_in(client, acq, "C3")
    c1 = trash.trash(case("C1"), user=user)
    trash.erase(c1, confirm="C1", user=user)
    assert not Proceeding.all_objects.filter(code="C1").exists()
    assert seen_in("C3", items) == {i.pk for i in items}
    assert all(vault.verify(i.versions.get().blob) for i in items)


@pytest.mark.parametrize("way_out", ["elsewhere", "back", "deleted"])
def test_a_case_is_not_erased_while_a_message_taken_out_of_it_waits(client, user, way_out):
    from caseorg_core.cases import trash
    from caseorg_core.documents import trash as item_trash

    acq, items, label = filed_and_undone(client)
    undo(client, "C1", label)
    c1 = trash.trash(case("C1"), user=user)
    assert trash.preview(c1)["waiting_in_inbox"] == 1, "the message, not each attachment"
    made = []
    with pytest.raises(trash.CaseTrashError, match="1 item taken out of this case is waiting in the Inbox"):
        trash.erase(c1, confirm="C1", user=user, backup=lambda: made.append(1))
    assert not made, "refused before the backup is made"
    assert Proceeding.all_objects.filter(code="C1").exists()
    assert all(vault.verify(i.versions.get().blob) for i in items) and acq.pk in to_file(client)

    if way_out == "elsewhere":
        file_in(client, acq, "C3")
    else:
        trash.restore(c1, user=user)
        if way_out == "back":
            file_in(client, acq, "C1")
        else:
            item_trash.trash(case("C1"), items[0], reason="", user=user)
        c1 = trash.trash(case("C1"), user=user)
    assert trash.preview(c1)["waiting_in_inbox"] == 0
    trash.erase(c1, confirm="C1", user=user)
    assert EvidenceItem.objects.filter(pk=items[0].pk).exists() is (way_out == "elsewhere")

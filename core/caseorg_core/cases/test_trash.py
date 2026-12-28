"""Deleting a case: to the Trash and back, then erased for good."""

from types import SimpleNamespace

import pytest
from django.db.models import DO_NOTHING

from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases import trash
from caseorg_core.cases.models import Proceeding, ProceedingLink
from caseorg_core.documents import fixtures, purge, vault
from caseorg_core.documents.models import CaseEvidence, EvidenceItem, EvidenceLink, UseGrant
from caseorg_core.documents.tests import client, run_pending_jobs, upload  # noqa: F401 - fixtures
from caseorg_core.review.models import Restriction

pytestmark = pytest.mark.django_db(transaction=True)


def _item(client, proceeding="C1", text="Synthetic letter about the balcony"):  # noqa: F811
    res = upload(client, fixtures.text_pdf([[text]]), proceeding=proceeding, name="letter.pdf")
    assert res.status_code == 201, res.content
    return EvidenceItem.objects.get(label=res.json()["label"])


def _no_backup(*_a, **_k):
    return SimpleNamespace(status="ok", stamp="test")


def test_trash_hides_the_case_everywhere_and_restore_brings_it_back(client):  # noqa: F811
    c1, c2 = Proceeding.objects.get(code="C1"), Proceeding.objects.get(code="C2")
    ProceedingLink.objects.create(first=min(c1, c2, key=lambda p: p.id), second=max(c1, c2, key=lambda p: p.id))

    res = client.post("/api/proceedings/C1/move-to-trash", {"reason": "Test case"}, format="json")
    assert res.status_code == 200, res.content

    assert "C1" not in [r["code"] for r in client.get("/api/proceedings").json()]
    assert client.get("/api/proceedings/C1").status_code == 404
    assert client.get("/api/proceedings/C1/evidence").status_code == 404
    assert client.get("/api/proceedings/C2/linked-cases").json() == []
    assert [(r["code"], r["reason"]) for r in client.get("/api/case-trash").json()] == [("C1", "Test case")]
    # Its code stays taken: a new case can't take it while it is in the Trash.
    res = client.post("/api/proceedings", {"label": "New", "code": "C1"}, format="json")
    assert res.status_code == 400, res.content

    assert client.post("/api/case-trash/C1/restore").status_code == 200
    assert client.get("/api/proceedings/C1").status_code == 200
    assert len(client.get("/api/proceedings/C2/linked-cases").json()) == 1
    assert client.get("/api/case-trash").json() == []
    assert list(AuditEvent.objects.filter(action__startswith="case.").order_by("id").values_list("action", flat=True)) == [
        "case.trashed", "case.restored"]


def test_only_a_trashed_case_can_be_erased_and_the_name_must_be_typed(client):  # noqa: F811
    assert client.get("/api/case-trash/C1/erase").status_code == 404
    client.post("/api/proceedings/C1/move-to-trash", {}, format="json")
    res = client.post("/api/case-trash/C1/erase", {"confirm": "wrong"}, format="json")
    assert res.status_code == 400
    assert Proceeding.all_objects.filter(code="C1").exists()


def test_erase_removes_everything_in_the_case_and_keeps_shared_evidence(client, monkeypatch, isolated_vault):  # noqa: F811
    only_here = _item(client, text="Synthetic note only in C1")
    shared = _item(client, text="Synthetic note also used in C2")
    run_pending_jobs()
    c1, c2 = Proceeding.objects.get(code="C1"), Proceeding.objects.get(code="C2")
    UseGrant.objects.create(acquisition=shared.acquisitions.get(), proceeding=c2, status=UseGrant.Status.APPROVED)
    EvidenceLink.objects.create(proceeding=c1, first=only_here, second=shared)
    only_path = only_here.versions.get().blob.path
    c1_pk = c1.pk

    client.post("/api/proceedings/C1/move-to-trash", {}, format="json")
    preview = client.get("/api/case-trash/C1/erase").json()
    assert preview["counts"]["evidence items"] == 1
    assert preview["counts"]["evidence links"] == 1
    assert preview["shared_items"] == 1 and preview["files"] >= 1

    monkeypatch.setattr("caseorg_core.platform.backups.create_backup", _no_backup)
    res = client.post("/api/case-trash/C1/erase", {"confirm": c1.display_label}, format="json")
    assert res.status_code == 200, res.content
    assert res.json()["backup"] == "test"

    assert not Proceeding.all_objects.filter(pk=c1_pk).exists()
    for related, fk in purge._relations(Proceeding):
        if fk.remote_field.on_delete is DO_NOTHING:
            continue  # the activity log keeps its record of the case
        assert not related._base_manager.filter(**{fk.name: c1_pk}).exists(), f"{related._meta.label}.{fk.name}"
    assert not EvidenceItem.objects.filter(pk=only_here.pk).exists()
    assert not EvidenceLink.objects.exists()
    assert not only_path.exists()
    # Shared evidence stays, in the other case, with its file.
    assert EvidenceItem.objects.filter(pk=shared.pk).exists()
    assert UseGrant.objects.filter(acquisition__evidence_item=shared, proceeding=c2).exists()
    kept = shared.versions.get().blob
    assert kept.proceeding_id == c2.pk and vault.verify(kept)
    # The activity log keeps a record of the case.
    erased = AuditEvent.objects.get(action="case.erased")
    assert erased.target_label == "C1"
    assert client.get("/api/proceedings/C2").status_code == 200


def test_nothing_is_erased_when_the_backup_fails(client, monkeypatch):  # noqa: F811
    def broken(*_a, **_k):
        raise OSError("backup folder not available")

    monkeypatch.setattr("caseorg_core.platform.backups.create_backup", broken)
    client.post("/api/proceedings/C1/move-to-trash", {}, format="json")
    c1 = Proceeding.all_objects.get(code="C1")
    res = client.post("/api/case-trash/C1/erase", {"confirm": c1.display_label}, format="json")
    assert res.status_code == 400
    assert "nothing was erased" in res.json()["detail"]
    assert Proceeding.all_objects.filter(code="C1").exists()


def test_service_refuses_to_erase_a_case_not_in_the_trash(client):  # noqa: F811
    c1 = Proceeding.objects.get(code="C1")
    with pytest.raises(trash.CaseTrashError):
        trash.erase(c1, confirm=c1.display_label, user=None)


@pytest.mark.parametrize("hide", [None, "sealed", "withdrawn"])
def test_a_refused_erase_names_the_other_case_only_if_it_may_see_the_item(client, monkeypatch, hide):  # noqa: F811
    item = _item(client)
    c1, c2 = Proceeding.objects.get(code="C1"), Proceeding.objects.get(code="C2")
    grant = UseGrant.objects.create(
        acquisition=item.acquisitions.get(), proceeding=c2, status=UseGrant.Status.APPROVED)
    CaseEvidence.objects.create(proceeding=c2, evidence_item=item)
    if hide == "sealed":
        Restriction.objects.create(item=item, category=Restriction.Category.SEALED, basis="Order",
                                   created_by=item.created_by).proceedings.add(c2)
    elif hide == "withdrawn":
        UseGrant.objects.filter(pk=grant.pk).update(status=UseGrant.Status.REVOKED)

    def drive_off(*_a, **_k):
        raise OSError("drive not connected")

    monkeypatch.setattr("caseorg_core.platform.backups.create_backup", _no_backup)
    monkeypatch.setattr("caseorg_core.documents.ownership.take_over", drive_off)
    client.post("/api/proceedings/C1/move-to-trash", {}, format="json")
    res = client.post("/api/case-trash/C1/erase", {"confirm": c1.display_label}, format="json")
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert item.label in detail and "Nothing was erased." in detail
    assert Proceeding.all_objects.filter(code="C1").exists()
    if hide is None:
        assert c2.display_label in detail
    else:
        assert c2.display_label not in detail and "another case" not in detail and "also used" not in detail

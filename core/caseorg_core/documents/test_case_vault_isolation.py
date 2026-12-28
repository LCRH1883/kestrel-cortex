"""Per-case evidence storage isolation, per-case numbering, send-to-case copying, and vault migration."""

import io
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.core.management import call_command
from django.utils import timezone

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases import trash as case_trash
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures, scope, transfer, trash, vault
from caseorg_core.documents.models import Acquisition, Blob, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.documents.tests import client, run_pending_jobs, upload  # noqa: F401 - fixtures
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.platform import backups, restore
from caseorg_core.review.models import PrivilegeAssessment, Restriction

pytestmark = pytest.mark.django_db(transaction=True)


def _ok_backup(*_a, **_k):
    return SimpleNamespace(status="ok", stamp="test")


def test_identical_uploads_into_two_cases_use_separate_vault_dirs_and_per_case_numbers(
    client, isolated_vault  # noqa: F811
):
    pdf = fixtures.text_pdf([["Shared fact sheet"]])
    c1_res = upload(client, pdf, proceeding="C1", name="sheet.pdf")
    c2_res = upload(client, pdf, proceeding="C2", name="sheet.pdf")
    assert c1_res.status_code == 201 and c2_res.status_code == 201

    c1 = Proceeding.objects.get(code="C1")
    c2 = Proceeding.objects.get(code="C2")
    assert c1_res.json()["label"] == "EV-0001"
    assert c2_res.json()["label"] == "EV-0001"

    item1 = EvidenceItem.objects.get(proceeding=c1, label="EV-0001")
    item2 = EvidenceItem.objects.get(proceeding=c2, label="EV-0001")
    assert item1.pk != item2.pk

    b1 = item1.versions.get().blob
    b2 = item2.versions.get().blob
    assert b1.pk != b2.pk
    assert b1.sha256 == b2.sha256
    assert b1.relative_path.startswith(f"cases/{c1.storage_key}/blobs/")
    assert b2.relative_path.startswith(f"cases/{c2.storage_key}/blobs/")
    assert b1.path.exists() and b2.path.exists()
    assert b1.path != b2.path


def test_inbox_upload_stages_in_inbox_vault_and_adopts_into_case_vault_on_assign(
    client, isolated_vault  # noqa: F811
):
    pdf = fixtures.text_pdf([["Unassigned inbox note"]])
    res = upload(client, pdf, proceeding="inbox", name="inbox.pdf")
    assert res.status_code == 201, res.content
    item = EvidenceItem.objects.get(proceeding__isnull=True, label=res.json()["label"])
    inbox_blob = item.versions.get().blob
    assert inbox_blob.proceeding_id is None
    assert inbox_blob.relative_path.startswith("inbox/blobs/")
    assert inbox_blob.path.exists()

    c1 = Proceeding.objects.get(code="C1")
    acq = item.acquisitions.get()
    assign = client.post(
        f"/api/inbox/{acq.id}/assign",
        {"proceeding": "C1"},
        format="json",
    )
    assert assign.status_code == 200, assign.content
    item.refresh_from_db()
    assert item.proceeding_id == c1.pk
    adopted_blob = item.versions.get().blob
    assert adopted_blob.proceeding_id == c1.pk
    assert adopted_blob.relative_path.startswith(f"cases/{c1.storage_key}/blobs/")
    assert adopted_blob.path.exists()


def test_send_to_case_creates_independent_copy_carries_safeguards_and_survives_source_erase(
    client, monkeypatch, isolated_vault  # noqa: F811
):
    pdf = fixtures.text_pdf([["Confidential renovation report on page one."]])
    up = upload(client, pdf, proceeding="C1", name="report.pdf", received_from="Client records")
    assert up.status_code == 201, up.content
    run_pending_jobs()

    c1 = Proceeding.objects.get(code="C1")
    c2 = Proceeding.objects.get(code="C2")
    src = EvidenceItem.objects.get(proceeding=c1, label=up.json()["label"])

    PrivilegeAssessment.objects.create(
        item=src,
        proceeding=c1,
        state=PrivilegeAssessment.State.POTENTIAL,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT],
        private_rationale="Review before disclosure",
        reviewer=src.created_by,
        reviewed_at=timezone.now(),
    )
    Restriction.objects.create(
        item=src,
        category=Restriction.Category.DISCOVERY_USE,
        basis="Protective order",
        created_by=src.created_by,
    )

    # Note: C1 and C2 are NOT linked cases — sending a copy works to any active case.
    res = client.post(
        "/api/proceedings/C1/send-evidence",
        {"case": "C2", "labels": [src.label], "reason": "Relevant to related claim"},
        format="json",
    )
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["target_case"] == "C2"
    assert len(body["sent"]) == 1 and body["sent"][0]["from_label"] == src.label
    dst_label = body["sent"][0]["to_label"]

    dst = EvidenceItem.objects.get(proceeding=c2, label=dst_label)
    assert dst.pk != src.pk
    assert dst.origin_proceeding_id == c1.pk
    assert dst.origin_case_code == "C1"
    assert dst.origin_item_label == src.label

    # Independent on-disk bytes in C2's case vault.
    src_blob = src.versions.get().blob
    dst_blob = dst.versions.get().blob
    assert dst_blob.pk != src_blob.pk
    assert dst_blob.sha256 == src_blob.sha256
    assert dst_blob.relative_path.startswith(f"cases/{c2.storage_key}/blobs/")
    assert dst_blob.path.exists()

    # Safeguards (privilege & restriction) and ready text carried over.
    assert PrivilegeAssessment.objects.filter(
        item=dst, proceeding=c2, state=PrivilegeAssessment.State.POTENTIAL
    ).exists()
    assert Restriction.objects.filter(
        item=dst, category=Restriction.Category.DISCOVERY_USE, active=True
    ).exists()
    assert ExtractionRun.objects.filter(
        version__evidence_item=dst, status=ExtractionRun.Status.READY
    ).exists()

    # Dual audit events (sent in C1, received in C2).
    assert AuditEvent.objects.filter(action=actions.EVIDENCE_SENT_TO_CASE, proceeding=c1).exists()
    assert AuditEvent.objects.filter(action=actions.EVIDENCE_RECEIVED_FROM_CASE, proceeding=c2).exists()

    # Copies & provenance endpoint exposes destination from source and origin from destination.
    src_copies = client.get(f"/api/proceedings/C1/evidence/{src.label}/copies").json()
    assert src_copies["origin"] is None
    assert any(c["case_code"] == "C2" and c["label"] == dst_label for c in src_copies["sent_copies"])
    dst_copies = client.get(f"/api/proceedings/C2/evidence/{dst_label}/copies").json()
    assert dst_copies["origin"]["case_code"] == "C1"
    assert dst_copies["origin"]["item_label"] == src.label

    # Duplicate guard reports the existing copy in `already` unless allow_duplicate=True.
    dup = client.post(
        "/api/proceedings/C1/send-evidence",
        {"case": "C2", "labels": [src.label], "reason": "Accidental second send"},
        format="json",
    )
    assert dup.status_code == 200
    assert dup.json()["already"] == [src.label]
    assert dup.json()["already_map"][src.label] == dst_label
    assert dup.json()["sent"] == []

    # Erasing C1 removes C1's vault directory, while C2's independent copy & provenance text survive intact.
    c1_dir = vault.case_dir(c1)
    assert c1_dir.exists()
    client.post("/api/proceedings/C1/move-to-trash", {}, format="json")
    monkeypatch.setattr("caseorg_core.platform.backups.create_backup", _ok_backup)
    erased = client.post("/api/case-trash/C1/erase", {"confirm": c1.display_label}, format="json")
    assert erased.status_code == 200, erased.content
    assert not c1_dir.exists()

    dst.refresh_from_db()
    assert dst.origin_proceeding_id is None
    assert dst.origin_case_code == "C1"
    assert dst.origin_item_label == src.label
    assert dst_blob.path.exists()
    assert vault.sha256_of(dst_blob.path) == dst_blob.sha256
    assert client.get(f"/api/proceedings/C2/evidence/{dst_label}/versions/1/file").status_code == 200


def _seal(copy, case):
    Restriction.objects.create(
        item=copy, category=Restriction.Category.SEALED, basis="Sealing order", created_by=copy.created_by)


def _withdraw(copy, case):
    UseGrant.objects.filter(acquisition__evidence_item=copy, proceeding=case).update(status=UseGrant.Status.REVOKED)


def _trash(copy, case):
    trash.trash(case, copy, reason="Not needed", user=copy.created_by)


@pytest.mark.parametrize("hide", [_seal, _withdraw, _trash], ids=["sealed", "withdrawn", "trashed"])
def test_a_copy_the_other_case_may_not_see_is_not_listed_with_the_original(client, isolated_vault, hide):  # noqa: F811
    up = upload(client, fixtures.text_pdf([["Balcony report"]]), proceeding="C1", name="balcony.pdf")
    src = EvidenceItem.objects.get(proceeding__code="C1", label=up.json()["label"])
    copies = {}
    for code in ("C2", "C3"):
        copies[code] = transfer.copy_item_to_case(
            source_proceeding=src.proceeding, target_proceeding=Proceeding.objects.get(code=code), item=src,
            user=src.created_by).target
    url = f"/api/proceedings/C1/evidence/{src.label}/copies"
    assert [c["case_code"] for c in client.get(url).json()["sent_copies"]] == ["C2", "C3"]

    hide(copies["C2"], copies["C2"].proceeding)
    assert not scope.visible_items(copies["C2"].proceeding).filter(pk=copies["C2"].pk).exists()
    body = client.get(url).json()
    assert [c["case_code"] for c in body["sent_copies"]] == ["C3"], "no row, label or title for the hidden copy"
    assert set(body) == {"origin", "sent_copies"}, "and no count that would hint at it"


def test_migrate_case_vaults_splits_legacy_shared_item_and_is_idempotent(
    client, isolated_vault  # noqa: F811
):
    c1 = Proceeding.objects.get(code="C1")
    c2 = Proceeding.objects.get(code="C2")
    raw = fixtures.text_pdf([["Legacy shared document"]])

    # Simulate a pre-migration legacy blob under VAULT_DIR/blobs/ shared by one item across C1 & C2.
    temp = vault.receive(io.BytesIO(raw))
    legacy_rel = f"blobs/{temp.sha256[:2]}/{temp.sha256[2:4]}/{temp.sha256}"
    legacy_path = Path(settings.VAULT_DIR) / legacy_rel
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_path.write_bytes(raw)
    temp.discard()

    legacy_blob = Blob.objects.create(
        proceeding=None,
        sha256=temp.sha256,
        size=len(raw),
        media_type="application/pdf",
        relative_path=legacy_rel,
    )
    user = client.handler._force_user or c1.parties.first()
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.get(username="tester")
    shared_item = EvidenceItem.objects.create(
        proceeding=c1, label="EV-7777", title="Legacy shared", created_by=user
    )
    DocumentVersion.objects.create(
        evidence_item=shared_item, number=1, blob=legacy_blob, original_name="legacy.pdf",
        kind=DocumentVersion.Kind.PDF, created_by=user,
    )
    acq1 = Acquisition.objects.create(
        evidence_item=shared_item, blob=legacy_blob, original_filename="legacy.pdf",
        request_id="leg-1", created_by=user,
    )
    acq2 = Acquisition.objects.create(
        evidence_item=shared_item, blob=legacy_blob, original_filename="legacy-c2.pdf",
        request_id="leg-2", created_by=user,
    )
    UseGrant.objects.create(acquisition=acq1, proceeding=c1, status=UseGrant.Status.APPROVED)
    UseGrant.objects.create(acquisition=acq2, proceeding=c2, status=UseGrant.Status.APPROVED)
    CaseEvidence.objects.create(proceeding=c1, evidence_item=shared_item)
    CaseEvidence.objects.create(proceeding=c2, evidence_item=shared_item)

    # Dry-run leaves DB and disk untouched.
    dry_out = io.StringIO()
    call_command("migrate_case_vaults", "--dry-run", "--json", stdout=dry_out)
    dry = json.loads(dry_out.getvalue())
    assert dry["shared_items_split"] == 1
    assert EvidenceItem.objects.count() == 1

    # Real run splits C2 into its own item + moves C1's blob into cases/<c1.storage_key>/blobs/...
    run_out = io.StringIO()
    call_command("migrate_case_vaults", "--remove-legacy", "--json", stdout=run_out)
    summary = json.loads(run_out.getvalue())
    assert summary["shared_items_split"] == 1
    assert summary["legacy_files_removed"] >= 1
    assert not legacy_path.exists()

    assert scope.visible_items(c1).count() == 1
    assert scope.visible_items(c2).count() == 1
    c1_item = scope.visible_items(c1).get()
    c2_item = scope.visible_items(c2).get()
    assert c1_item.pk != c2_item.pk
    assert c1_item.versions.get().blob.relative_path.startswith(f"cases/{c1.storage_key}/blobs/")
    assert c2_item.versions.get().blob.relative_path.startswith(f"cases/{c2.storage_key}/blobs/")
    assert c1_item.versions.get().blob.path.exists()
    assert c2_item.versions.get().blob.path.exists()

    # Second run is a complete no-op.
    second_out = io.StringIO()
    call_command("migrate_case_vaults", "--json", stdout=second_out)
    second = json.loads(second_out.getvalue())
    assert second["shared_items_split"] == 0
    assert second["blobs_migrated"] == 0


def test_backup_and_restore_roundtrip_preserves_case_and_inbox_vault_trees(
    client, isolated_vault, tmp_path  # noqa: F811
):
    c1_pdf = fixtures.text_pdf([["Case vault file"]])
    in_pdf = fixtures.text_pdf([["Inbox vault file"]])
    r1 = upload(client, c1_pdf, proceeding="C1", name="c1.pdf")
    r2 = upload(client, in_pdf, proceeding="inbox", name="in.pdf")
    assert r1.status_code == 201 and r2.status_code == 201

    c1 = Proceeding.objects.get(code="C1")
    b1 = EvidenceItem.objects.get(proceeding=c1, label=r1.json()["label"]).versions.get().blob
    b2 = EvidenceItem.objects.get(proceeding__isnull=True, label=r2.json()["label"]).versions.get().blob

    tar_path = tmp_path / "vault.tar"
    with tarfile.open(tar_path, "w") as tf:
        backups._archive_vault_root(tf, Path(settings.VAULT_DIR), set())

    # Wipe the vault contents and restore from vault.tar.
    restore._clear_vault_blobs(Path(settings.VAULT_DIR))
    assert not b1.path.exists() and not b2.path.exists()

    restore._extract_tar_safely(tar_path, Path(settings.VAULT_DIR))

    assert b1.path.exists() and vault.sha256_of(b1.path) == b1.sha256
    assert b2.path.exists() and vault.sha256_of(b2.path) == b2.sha256

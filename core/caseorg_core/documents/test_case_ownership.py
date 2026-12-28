"""Labels and files repeat between cases: nothing recorded, split, moved or erased may land on the wrong one."""

import io
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures, numbering, scope, transfer, vault
from caseorg_core.documents.models import (
    Acquisition,
    Blob,
    CaseEvidence,
    DocumentVersion,
    EvidenceItem,
    FamilyLink,
    UseGrant,
    UseGrantChange,
)
from caseorg_core.documents.tests import client, upload  # noqa: F401 - fixtures
from caseorg_core.review.models import ItemTag, PrivilegeAssessment, Restriction, Tag

pytestmark = pytest.mark.django_db(transaction=True)

CLAIM = {"state": "asserted", "grounds": ["solicitor_client"]}


def case(code):
    return Proceeding.objects.get(code=code)


def add(client, code, text, **kw):  # noqa: F811
    res = upload(client, fixtures.text_pdf([[text]]), proceeding=code, name="file.pdf", **kw)
    assert res.status_code == 201, res.content
    owner = None if code == "inbox" else case(code)
    return EvidenceItem.objects.get(proceeding=owner, label=res.json()["label"])


def share(item, code):
    """Share an item with another case the way it was done before evidence was per case."""
    grant = UseGrant.objects.create(
        acquisition=item.acquisitions.get(), proceeding=case(code), status=UseGrant.Status.APPROVED)
    CaseEvidence.objects.create(proceeding=case(code), evidence_item=item)
    return grant


def migrate(*args):
    out = io.StringIO()
    call_command("migrate_case_vaults", "--json", *args, stdout=out)
    return json.loads(out.getvalue())


def erase(client, monkeypatch, code):  # noqa: F811
    monkeypatch.setattr("caseorg_core.platform.backups.create_backup",
                        lambda *_a, **_k: SimpleNamespace(status="ok", stamp="test"))
    label = case(code).display_label
    client.post(f"/api/proceedings/{code}/move-to-trash", {}, format="json")
    return client.post(f"/api/case-trash/{code}/erase", {"confirm": label}, format="json")


# ---------------------------------------------------------------- which item a label means


def test_marks_made_in_a_case_land_on_that_cases_item(client):  # noqa: F811
    first, second = add(client, "C1", "First case letter"), add(client, "C2", "Second case letter")
    assert first.label == second.label

    # As the review panel sends it: from inside C2, applying everywhere the item is used.
    body = {"label": second.label, "proceeding": None, "case": "C2", **CLAIM}
    assert client.post("/api/privilege-assessments", body, format="json").status_code == 201
    sealed = {"label": second.label, "proceedings": [], "case": "C2", "category": "sealed"}
    assert client.post("/api/restrictions", sealed, format="json").status_code == 201
    tag = client.post(f"/api/items/{second.label}/tags", {"name": "Key", "case": "C2"}, format="json")
    assert tag.status_code == 201

    assert [a.item_id for a in PrivilegeAssessment.objects.all()] == [second.pk]
    assert [r.item_id for r in Restriction.objects.all()] == [second.pk]
    assert [t.item_id for t in ItemTag.objects.all()] == [second.pk]


def test_a_label_two_cases_have_is_refused_without_its_case(client):  # noqa: F811
    first, second = add(client, "C1", "First case letter"), add(client, "C2", "Second case letter")
    label = first.label
    assert client.post("/api/privilege-assessments", {"label": label, **CLAIM}, format="json").status_code == 409
    assert client.post("/api/restrictions", {"label": label, "category": "sealed"}, format="json").status_code == 409
    assert client.get(f"/api/items/{label}/review").status_code == 409
    assert not PrivilegeAssessment.objects.exists() and not Restriction.objects.exists()

    # The Inbox names the received copy instead.
    copy = second.acquisitions.get().pk
    seen = client.get(f"/api/items/{label}/review?via_acquisition={copy}").json()
    assert [a["id"] for a in seen["acquisitions"]] == [copy]
    body = {"label": label, "via_acquisition": copy, **CLAIM}
    assert client.post("/api/privilege-assessments", body, format="json").status_code == 201
    assert PrivilegeAssessment.objects.get().item_id == second.pk


def test_find_item_never_reaches_another_case(client):  # noqa: F811
    item = add(client, "C1", "Only in the first case")
    assert scope.find_item(case("C1"), item.label) == item
    assert scope.find_item(case("C2"), item.label) is None
    share(item, "C2")
    assert scope.find_item(case("C2"), item.label) == item


def test_new_numbers_skip_items_shared_from_another_case(client):  # noqa: F811
    item = add(client, "C1", "Shared before evidence was per case")
    share(item, "C2")
    assert numbering.next_label(proceeding=case("C2")) != item.label


# ---------------------------------------------------------------- sending


def test_a_restriction_that_starts_later_goes_with_the_copy(client):  # noqa: F811
    item = add(client, "C1", "Embargoed report")
    later = timezone.localdate() + timedelta(days=30)
    Restriction.objects.create(item=item, category="sealed", effective_from=later, created_by=item.created_by)
    out = transfer.send_to_case(case("C1"), case("C2"), [item.label], user=item.created_by)
    copy = EvidenceItem.objects.get(proceeding=case("C2"), label=out["sent"][0]["to_label"])
    assert copy.restrictions.get().effective_from == later


def test_moving_trashes_attachments_unless_another_item_has_them(client):  # noqa: F811
    parent, other = add(client, "C1", "Covering letter"), add(client, "C1", "Another letter")
    alone, both = add(client, "C1", "Schedule A"), add(client, "C1", "Schedule B")
    for p, c in ((parent, alone), (parent, both), (other, both)):
        FamilyLink.objects.create(
            parent_version=p.versions.get(), child_item=c, role="attachment", locator=c.label)
    transfer.send_to_case(
        case("C1"), case("C2"), [parent.label], user=parent.created_by, include_family=True, move=True)
    trashed = set(EvidenceItem.objects.filter(trashed_at__isnull=False).values_list("pk", flat=True))
    assert trashed == {parent.pk, alone.pk}
    assert scope.visible_items(case("C2")).count() == 3


# ---------------------------------------------------------------- erasing a case


def test_erasing_the_owner_keeps_a_shared_item_even_when_the_inbox_has_its_number_and_bytes(
    client, monkeypatch, isolated_vault  # noqa: F811
):
    item = add(client, "C1", "Shared agreement")
    share(item, "C2")
    twin = add(client, "inbox", "Shared agreement")
    EvidenceItem.objects.filter(pk=twin.pk).update(label=item.label)
    twin.refresh_from_db()
    assert twin.versions.get().blob.sha256 == item.versions.get().blob.sha256
    folder = vault.case_dir(case("C1"))

    res = erase(client, monkeypatch, "C1")
    assert res.status_code == 200, res.content

    item.refresh_from_db()
    assert (item.proceeding.code, item.label) == ("C2", twin.label)
    blob = item.versions.get().blob
    assert blob.proceeding_id == case("C2").pk and vault.verify(blob)
    assert scope.visible_items(case("C2")).get() == item
    assert vault.verify(EvidenceItem.objects.get(pk=twin.pk).versions.get().blob)
    assert not folder.exists()


def test_nothing_is_erased_when_a_shared_file_cannot_be_copied(client, monkeypatch, isolated_vault):  # noqa: F811
    item = add(client, "C1", "Shared agreement")
    share(item, "C2")
    path = item.versions.get().blob.path
    path.rename(path.with_suffix(".away"))
    res = erase(client, monkeypatch, "C1")
    assert res.status_code == 400 and "Nothing was erased" in res.json()["detail"]
    item.refresh_from_db()
    assert item.proceeding_id == Proceeding.all_objects.get(code="C1").pk


# ---------------------------------------------------------------- splitting items cases still share


def test_split_copies_only_what_the_other_case_could_see_and_keeps_its_holds(client):  # noqa: F811
    item = add(client, "C1", "Version both cases have")
    user = item.created_by
    share(item, "C2")
    # C1 later received another version under conditions that C2 has no permission for.
    private = upload(client, fixtures.text_pdf([["C1 only version"]]), proceeding="C1", name="v2.pdf").json()["label"]
    donor = EvidenceItem.objects.get(proceeding=case("C1"), label=private)
    DocumentVersion.objects.create(
        evidence_item=item, number=2, blob=donor.versions.get().blob, original_name="v2.pdf", kind="pdf", created_by=user)
    secret = Acquisition.objects.create(
        evidence_item=item, blob=donor.versions.get().blob, original_filename="v2.pdf", request_id="secret-1",
        conditions="Undertaking: this action only", created_by=user)
    UseGrant.objects.create(acquisition=secret, proceeding=case("C1"), status=UseGrant.Status.APPROVED)
    PrivilegeAssessment.objects.create(
        item=item, proceeding=case("C2"), state="asserted", grounds=["litigation"], reviewer=user,
        reviewed_at=timezone.now())

    report = migrate()
    assert (report["shared_items_split"], report["kept_shared"], report["errors"]) == (1, [], [])

    copy = scope.visible_items(case("C2")).get()
    assert copy.pk != item.pk and copy.label == item.label
    assert copy.versions.count() == 1
    assert not copy.acquisitions.exclude(conditions="").exists()
    assert copy.privilege_assessments.get().state == "asserted"
    assert UseGrantChange.objects.filter(
        grant__acquisition__evidence_item=item, grant__proceeding=case("C2"), to_status="revoked").exists()
    assert migrate()["shared_items_split"] == 0


def test_an_item_the_other_case_has_used_stays_shared_and_is_reported(client):  # noqa: F811
    parent, child = add(client, "C1", "Covering letter"), add(client, "C1", "Its schedule")
    FamilyLink.objects.create(parent_version=parent.versions.get(), child_item=child, role="attachment")
    share(parent, "C2")
    share(child, "C2")
    ItemTag.objects.create(
        item=child, tag=Tag.objects.create(name="Key"), proceeding=case("C2"), added_by=child.created_by)

    dry, real = migrate("--dry-run"), migrate()
    assert dry["shared_items_split"] == real["shared_items_split"] == 0
    assert {(k["label"], k["case"]) for k in real["kept_shared"]} == {(parent.label, "C2"), (child.label, "C2")}
    assert dry["kept_shared"] == real["kept_shared"]
    assert set(scope.visible_items(case("C2"))) == {parent, child}


def test_after_a_split_erasing_the_first_case_erases_its_original(client, monkeypatch):  # noqa: F811
    item = add(client, "C1", "Shared agreement")
    share(item, "C2")
    migrate()
    copy = scope.visible_items(case("C2")).get()
    assert erase(client, monkeypatch, "C1").status_code == 200
    assert list(EvidenceItem.objects.all()) == [copy]
    assert vault.verify(copy.versions.get().blob)


def _old_layout(item, isolated_vault):
    """Put an item's file where the shared vault used to keep it, owned by no case."""
    blob = item.versions.get().blob
    old = isolated_vault / vault.legacy_blob_relative_path(blob.sha256)
    old.parent.mkdir(parents=True, exist_ok=True)
    blob.path.rename(old)
    Blob.objects.filter(pk=blob.pk).update(proceeding=None, relative_path=str(old.relative_to(isolated_vault)))
    return Path(old)


def test_an_inbox_item_sharing_a_cases_file_gets_its_own(client, isolated_vault):  # noqa: F811
    item = add(client, "C1", "Same bytes in both")
    twin = add(client, "inbox", "A different file for now")
    old_twin = twin.versions.get().blob
    _old_layout(item, isolated_vault)
    shared = item.versions.get().blob
    DocumentVersion.objects.filter(evidence_item=twin).update(blob=shared)
    Acquisition.objects.filter(evidence_item=twin).update(blob=shared)

    assert migrate()["errors"] == []
    mine, theirs = item.versions.get().blob, twin.versions.get().blob
    assert mine.proceeding_id == case("C1").pk and theirs.proceeding_id is None
    assert theirs.relative_path.startswith("inbox/") and vault.verify(mine) and vault.verify(theirs)
    assert theirs.pk != old_twin.pk


def test_removing_old_files_keeps_any_not_proven_elsewhere(client, isolated_vault):  # noqa: F811
    old = _old_layout(add(client, "C1", "Known file"), isolated_vault)
    stray = isolated_vault / vault.legacy_blob_relative_path("ab" * 32)
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"No record knows this file")
    report = migrate("--remove-legacy")
    assert (report["legacy_files_removed"], report["legacy_files_kept"]) == (1, 1)
    assert not old.exists() and stray.read_bytes() == b"No record knows this file"


def test_a_check_on_a_document_never_passes_on_another_one_with_the_same_number(client):  # noqa: F811
    """C1 and C2 each have an EV-7001. Holding one is not access to the other, even when a label would match."""
    from django.contrib.auth import get_user_model
    from django.http import Http404

    from caseorg_core.cases.models import Proceeding
    from caseorg_core.citations.testing import grant, make_source
    from caseorg_core.documents import scope

    user = get_user_model().objects.first()
    c1, c2 = (Proceeding.objects.create(code=f"SAME{n}", title=f"Synthetic {n}") for n in (1, 2))
    item1, v1, _ = make_source(user, c1, "EV-7001", [("one", "embedded")], blob_seed="one")
    item2, v2, _ = make_source(user, c2, "EV-7001", [("two", "embedded")], blob_seed="two")
    assert scope.require_version(c2, v2) == v2 and scope.require_item(c2, item2) == item2
    for check, thing in ((scope.require_version, v1), (scope.require_item, item1)):
        with pytest.raises(Http404):
            check(c2, thing)

    # Shared with C2 as well, as before evidence was per case: C2's number still means C2's own, in any row order.
    grant(user, c2, item1, v1.blob)
    assert scope.require_version(c2, v1) == v1
    assert scope.item_or_404(c2, "EV-7001") == item2
    assert scope.versions_or_404(c2, [("EV-7001", 1)]) == [v2]

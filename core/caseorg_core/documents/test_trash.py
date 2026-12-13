"""Trash, restore, erase for good, and replacing an item's file."""

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import fixtures, scope
from caseorg_core.documents.models import Blob, DocumentVersion, EvidenceItem, UseGrant, UseGrantChange
from caseorg_core.documents.tests import client, run_pending_jobs, upload  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db(transaction=True)


def _item(client, text="Synthetic letter about the balcony", name="letter.pdf"):  # noqa: F811
    res = upload(client, fixtures.text_pdf([[text]]), name=name)
    assert res.status_code == 201, res.content
    return EvidenceItem.objects.get(label=res.json()["label"])


def test_trash_hides_everywhere_and_restore_brings_it_back(client, isolated_vault):  # noqa: F811
    item = _item(client)
    c1 = Proceeding.objects.get(code="C1")
    url = f"/api/proceedings/C1/evidence/{item.label}/trash"
    assert client.post(url, {"reason": "Imported by mistake"}, format="json").status_code == 200

    assert not scope.visible_items(c1).filter(pk=item.pk).exists()
    assert client.get(f"/api/proceedings/C1/evidence/{item.label}").status_code == 404
    assert item.label not in [r["label"] for r in client.get("/api/proceedings/C1/evidence").json()]
    trash = client.get("/api/proceedings/C1/trash").json()
    assert [(r["label"], r["reason"]) for r in trash] == [(item.label, "Imported by mistake")]
    # Another case's Trash does not list it.
    assert client.get("/api/proceedings/C2/trash").json() == []

    assert client.post(f"/api/proceedings/C1/trash/{item.label}/restore").status_code == 200
    assert scope.visible_items(c1).filter(pk=item.pk).exists()


def test_erase_removes_the_item_its_records_and_its_unshared_file(client, isolated_vault):  # noqa: F811
    item = _item(client)
    run_pending_jobs()
    version = item.versions.get()
    path = version.blob.path
    assert path.exists()
    # A passage cited from it goes with it.
    anchor = Anchor.objects.create(
        version=version, run=version.extraction_runs.first(), kind=Anchor.Kind.PAGES, page_start=1, page_end=1,
        quote="Synthetic", created_by=item.created_by,
    )
    client.post(f"/api/proceedings/C1/evidence/{item.label}/trash", {"reason": "Wrong file"}, format="json")

    url = f"/api/proceedings/C1/trash/{item.label}/erase"
    preview = client.get(url).json()
    assert preview["files"] == 1 and preview["counts"]["evidence items"] == 1
    assert client.post(url, {"confirm": "wrong"}, format="json").status_code == 400
    res = client.post(url, {"confirm": item.label}, format="json")
    assert res.status_code == 200, res.content

    assert not EvidenceItem.objects.filter(pk=item.pk).exists()
    assert not DocumentVersion.objects.filter(pk=version.pk).exists()
    assert not UseGrant.objects.filter(acquisition__evidence_item_id=item.pk).exists()
    assert not UseGrantChange.objects.filter(grant__acquisition__evidence_item_id=item.pk).exists()
    assert not Anchor.objects.filter(pk=anchor.pk).exists()
    assert not Blob.objects.filter(pk=version.blob_id).exists()
    assert not path.exists()


def test_erase_keeps_bytes_another_item_shares(client, isolated_vault):  # noqa: F811
    first = _item(client, "Shared synthetic bytes")
    second = _item(client, "Shared synthetic bytes", name="copy.pdf")
    # Same bytes uploaded again become the same item; make a separate item share the blob.
    if second.pk == first.pk:
        blob = first.versions.get().blob
        second = EvidenceItem.objects.create(label="EV-SHARE-2", title="copy", created_by=first.created_by)
        DocumentVersion.objects.create(evidence_item=second, number=1, blob=blob, original_name="copy.pdf",
                                       kind=DocumentVersion.Kind.PDF, created_by=first.created_by)
    blob = first.versions.get().blob
    client.post(f"/api/proceedings/C1/evidence/{first.label}/trash", {"reason": "Duplicate"}, format="json")
    res = client.post(f"/api/proceedings/C1/trash/{first.label}/erase", {"confirm": first.label}, format="json")
    assert res.status_code == 200, res.content
    assert res.json()["files"] == 0
    assert Blob.objects.filter(pk=blob.pk).exists() and blob.path.exists()


def test_only_trashed_items_can_be_erased(client, isolated_vault):  # noqa: F811
    item = _item(client)
    res = client.post(f"/api/proceedings/C1/trash/{item.label}/erase", {"confirm": item.label}, format="json")
    assert res.status_code == 404


def test_replace_file_adds_a_new_version_of_the_same_item(client, isolated_vault):  # noqa: F811
    item = _item(client)
    res = upload(client, fixtures.text_pdf([["A better scan of the same letter"]]), name="better.pdf",
                 attach_to=item.label)
    assert res.status_code == 201, res.content
    assert res.json()["label"] == item.label
    assert res.json()["version"]["number"] == 2
    assert item.versions.count() == 2

    # Nothing can be added to an item in the Trash.
    client.post(f"/api/proceedings/C1/evidence/{item.label}/trash", {"reason": "x"}, format="json")
    late = upload(client, fixtures.text_pdf([["x"]]), name="x.pdf", attach_to=item.label)
    assert late.status_code == 404


def test_replace_file_carries_passages_onto_the_new_version(client, isolated_vault):  # noqa: F811
    from caseorg_core.citations.models import SourceComment

    item = _item(client, text="The balcony railing was loose")
    run_pending_jobs()
    res = client.post("/api/proceedings/C1/anchors",
                      {"label": item.label, "version": 1, "page": 1, "start": 4, "end": 18}, format="json")
    assert res.status_code == 201, res.content
    old = Anchor.objects.get(id=res.json()["id"])
    SourceComment.objects.create(proceeding=Proceeding.objects.get(code="C1"), anchor=old, body="Photo?",
                                 created_by=item.created_by)

    upload(client, fixtures.text_pdf([["Scanned again"], ["The balcony railing was loose"]]), name="rescan.pdf",
           attach_to=item.label)
    run_pending_jobs()
    v2 = item.versions.get(number=2)
    comment = SourceComment.objects.get()
    assert (comment.anchor.version_id, comment.anchor.page_start, comment.anchor.quote) == (v2.id, 2, old.quote)

    versions = client.get(f"/api/proceedings/C1/evidence/{item.label}").json()["versions"]
    assert versions[1]["passages"] == {"moved": 1, "left": []}
    assert versions[0]["passages"] is None

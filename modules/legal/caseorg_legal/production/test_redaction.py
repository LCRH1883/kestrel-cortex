"""PDF redaction changes rendered pixels and keeps source and confirmation separate."""

import hashlib
import io
from contextlib import closing

import pikepdf
import pypdfium2 as pdfium
from PIL import Image

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.review import policy
from caseorg_core.sync import blobs, hooks
from caseorg_core.sync.identity import uuids_for
from caseorg_core.sync.models import SyncCasePolicy

from .models import RedactionConfirmation


def _url(case, item):
    return f"/api/proceedings/{case.code}/evidence/{item.label}"


def test_redacted_pdf_is_fresh_and_private(world, client):
    item, source = world.item()
    base = _url(world.case, item)
    preview = client.get(f"{base}/redaction-preview/1/1")
    assert preview.status_code == 200
    assert preview["X-Page-Count"] == "1"
    assert "no-store" in preview["Cache-Control"]
    assert Image.open(io.BytesIO(preview.content)).format == "PNG"
    body = {"version": 1, "rectangles": [{"page": 1, "x": 0, "y": 0, "width": 0.5, "height": 0.5}]}
    res = client.post(f"{base}/redacted-copies", body, format="json")
    assert res.status_code == 201, res.json()
    assert res.json() == {"version": 2, "source_version": 1}
    copy = item.versions.get(number=2)
    assert copy.parent_id == source.pk
    assert copy.blob_id != source.blob_id
    blob_change = {"model": "documents.Blob", "fields": {"sha256": copy.blob.sha256}}
    assert not hooks.supports_batch([blob_change], set())
    assert hashlib.sha256(source.blob.path.read_bytes()).hexdigest() == source.blob.sha256
    with pdfium.PdfDocument(copy.blob.path) as document:
        assert len(document) == 1
        with closing(document[0]) as page, closing(page.get_textpage()) as text:
            assert text.count_chars() == 0
            with closing(page.render()) as bitmap:
                image = bitmap.to_pil().convert("RGB")
                assert image.getpixel((image.width // 4, image.height // 4)) == (0, 0, 0)
                assert image.getpixel((3 * image.width // 4, 3 * image.height // 4)) == (255, 255, 255)
    with pikepdf.open(copy.blob.path) as pdf:
        assert not pdf.attachments
        assert "/Annots" not in pdf.pages[0].obj
    assert not RedactionConfirmation.objects.filter(version=copy).exists()
    assert UseGrant.objects.get(acquisition__blob=copy.blob, proceeding=world.case).audience == UseGrant.Audience.PRIVATE
    assert not policy.decide(world.user, world.case, version=copy, destination=policy.EXPORT_SHARED).allowed
    assert client.post(f"{base}/redacted-copies", body, format="json").json() == res.json()
    assert item.versions.count() == 2


def test_redaction_scope_and_invalid_rectangles(world, client):
    item, source = world.item()
    private = _url(world.other, item)
    public = _url(world.case, item)
    rectangle = {"page": 1, "x": 0, "y": 0, "width": 0.5, "height": 0.5}
    assert client.get(f"{private}/redaction-preview/1/1").status_code == 404
    assert client.post(f"{private}/redacted-copies", {"version": 1, "rectangles": [rectangle]},
                       format="json").status_code == 404
    for override in ({"page": 2}, {"x": 0.75}, {"width": 0}, {"y": "NaN"}):
        res = client.post(f"{public}/redacted-copies",
                          {"version": 1, "rectangles": [{**rectangle, **override}]}, format="json")
        assert res.status_code == 400
    assert list(item.versions.values_list("pk", flat=True)) == [source.pk]


def test_sharing_authorization_requires_live_source_permission(world, client):
    item, source = world.item(audience=UseGrant.Audience.PRIVATE)
    base = _url(world.case, item)
    body = {"version": 1, "rectangles": [{"page": 1, "x": 0, "y": 0, "width": 0.5, "height": 0.5}]}
    assert client.post(f"{base}/redacted-copies", body, format="json").status_code == 201
    copy = item.versions.get(number=2)
    confirm = {"version": 2, "confirmed": True, "authorize_sharing": True}
    assert client.post(f"{base}/redaction-confirmations", confirm, format="json").status_code == 400
    assert not RedactionConfirmation.objects.filter(version=copy).exists()

    source_grant = UseGrant.objects.get(acquisition__blob=source.blob, proceeding=world.case)
    source_grant.audience = UseGrant.Audience.SHAREABLE
    source_grant.save(update_fields=["audience"])
    assert client.post(f"{base}/redaction-confirmations", confirm, format="json").status_code == 201
    assert RedactionConfirmation.objects.filter(version=copy).exists()
    decision = policy.decide(world.user, world.case, version=copy, destination=policy.EXPORT_SHARED)
    assert decision.allowed
    assert client.get(f"{base}/production-status").json()["versions"][1]["redaction_shareable"]

    case_api = f"/api/proceedings/{world.case.code}"
    production = client.post(f"{case_api}/productions", {"title": "Synthetic production"}, format="json").json()
    edition = f'{case_api}/production-editions/{production["editions"][0]["id"]}'
    assert client.post(f"{edition}/entries", {"label": item.label, "version": copy.number},
                       format="json").status_code == 201
    frozen = client.post(f"{edition}/freeze")
    assert frozen.status_code == 200, frozen.json()
    assert client.post(f"{edition}/export/folder").status_code == 200
    assert client.get(f"{base}/versions/2/file").status_code == 200
    assert blobs.is_blob_sync_allowed(copy.blob, world.user)
    derivative = DocumentVersion.objects.filter(pk=copy.pk)
    for destination in (policy.UI, policy.LOCAL_AI, policy.HOSTED_AI):
        assert policy.readable_versions(world.user, world.case, derivative, destination).exists()

    source_grant.status = UseGrant.Status.REVOKED
    source_grant.save(update_fields=["status"])
    assert not policy.decide(world.user, world.case, version=copy, destination=policy.EXPORT_SHARED).allowed
    assert client.get(f"{base}/versions/2/file").status_code == 404
    assert not blobs.is_blob_sync_allowed(copy.blob, world.user)
    for destination in (policy.UI, policy.LOCAL_AI, policy.HOSTED_AI):
        assert not policy.readable_versions(world.user, world.case, derivative, destination).exists()
    assert client.get(f"{base}/production-status").status_code == 404
    assert client.post(f"{edition}/export/folder").status_code == 403


def test_retry_keeps_withdrawn_copy_withdrawn(world, client):
    item, source = world.item()
    url = f"{_url(world.case, item)}/redacted-copies"
    body = {"version": source.number, "rectangles": [{"page": 1, "x": 0, "y": 0, "width": 0.5, "height": 0.5}]}
    assert client.post(url, body, format="json").status_code == 201
    copy = item.versions.get(number=2)
    UseGrant.objects.filter(acquisition__blob=copy.blob).update(status=UseGrant.Status.REVOKED)
    assert client.post(url, body, format="json").status_code == 400
    assert not UseGrant.objects.filter(acquisition__blob=copy.blob, status=UseGrant.Status.APPROVED).exists()


def test_older_sync_peer_cannot_advance_past_derived_version():
    changes = [{"model": "documents.DocumentVersion", "fields": {"requires_parent_access": True}}]
    assert not hooks.supports_batch(changes, set())
    assert hooks.supports_batch(changes, {"evidence-derived-access-v1"})



def test_derived_blob_requires_a_syncable_case_that_can_read_it(world, client):
    item, source = world.item()
    url = f"{_url(world.case, item)}/redacted-copies"
    body = {"version": source.number, "rectangles": [{"page": 1, "x": 0, "y": 0, "width": 0.5, "height": 0.5}]}
    assert client.post(url, body, format="json").status_code == 201
    copy = item.versions.get(number=2)
    world.version(item, "Independent version in the other proceeding", case=world.other)
    case_uuid = uuids_for(Proceeding.objects.filter(pk=world.case.pk))[world.case.pk]
    SyncCasePolicy.objects.create(proceeding_uuid=case_uuid, keep_local_only=True)
    assert not blobs.is_blob_sync_allowed(copy.blob, world.user)

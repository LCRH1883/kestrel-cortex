import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceFlag, EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction
from caseorg_core.sync import applier, hooks, push, rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncDevice
from caseorg_legal.analysis.models import FactualProposition

from .models import EvidenceUse

pytestmark = pytest.mark.django_db
URL = "/api/proceedings/FLAG-1/evidence-flags"
OTHER_URL = "/api/proceedings/FLAG-2/evidence-flags"
EMPTY = {"results": [], "count": 0}


@pytest.fixture
def api():
    client = APIClient()
    client.user = get_user_model().objects.create_user("flag-tester")
    client.force_authenticate(client.user)
    return client


@pytest.fixture
def cases():
    return tuple(Proceeding.objects.create(code=f"FLAG-{n}", is_synthetic=True) for n in (1, 2))


def _version(item, number, proceeding):
    key = uuid.uuid4().hex
    blob = Blob.objects.create(sha256=key * 2, size=100, media_type="application/pdf", relative_path=key)
    version = DocumentVersion.objects.create(
        evidence_item=item, blob=blob, number=number, kind=DocumentVersion.Kind.PDF,
        original_name="invoice.pdf", created_by=item.created_by,
    )
    acquisition = Acquisition.objects.create(evidence_item=item, blob=blob, created_by=item.created_by, request_id=key)
    grant = UseGrant.objects.create(acquisition=acquisition, proceeding=proceeding, status=UseGrant.Status.APPROVED)
    return version, grant


@pytest.fixture
def source(api, cases):
    item = EvidenceItem.objects.create(
        label="EV-0001", title="Repair invoice", is_synthetic=True, created_by=api.user,
    )
    return _version(item, 1, cases[0])


def _passage(version, quote="Fictional valve inspection"):
    return Anchor.objects.create(
        version=version, kind=Anchor.Kind.TEXT, created_by=version.evidence_item.created_by,
        quote=quote, page_start=3, page_end=3,
    )


def _flag(api, item, importance, anchor=None, url=URL, **extra):
    return api.post(url, {"label": item.label, "anchor_id": anchor.pk if anchor else None,
                          "importance": importance, **extra}, format="json")


def _flags(api, url=URL, **filters):
    response = api.get(url, filters)
    assert response.status_code == 200, response.content
    return response.json()


def test_upsert_remove_and_search_flags(api, source):
    version, _ = source
    item = version.evidence_item
    anchor = _passage(version)
    assert _flag(api, item, "critical", note="Verify receipt").status_code == 204
    assert _flag(api, item, "important", anchor).status_code == 204
    assert _flag(api, item, "background").status_code == 204
    assert _flags(api, q="receipt") == {"results": [{
        "label": item.label, "title": item.title, "anchor_id": None, "version": None,
        "page_start": None, "quote": "", "importance": "background", "note": "Verify receipt",
    }], "count": 1}
    assert _flags(api, q="VALVE", kind="passage", importance="important", label=item.label) == {"results": [{
        "label": item.label, "title": item.title, "anchor_id": anchor.pk, "version": 1,
        "page_start": 3, "quote": anchor.quote, "importance": "important", "note": "",
    }], "count": 1}
    assert _flags(api, q=item.label.lower())["count"] == 2
    assert _flags(api, q="INVOICE")["count"] == 2
    assert _flags(api, page=2, page_size=1)["count"] == 2
    assert _flags(api, page=3, page_size=1) == {"results": [], "count": 2}
    assert _flag(api, item, "critical", note="").status_code == 204
    assert _flags(api, q="receipt") == EMPTY
    assert _flag(api, item, None).status_code == 204
    assert _flag(api, item, None).status_code == 204
    assert _flags(api, kind="file") == EMPTY
    assert EvidenceFlag.objects.get(importance__isnull=False).anchor == anchor


def test_flags_stay_in_their_case_and_require_the_exact_visible_version(api, cases, source):
    first, grant = source
    item = first.evidence_item
    later, _ = _version(item, 2, cases[1])
    old_anchor = _passage(first)
    new_anchor = _passage(later, "Fictional calibration")
    assert _flag(api, item, "critical", old_anchor, note="private note").status_code == 204
    assert _flag(api, item, "important", url=OTHER_URL).status_code == 204
    assert _flags(api, OTHER_URL, q="private note") == EMPTY
    assert _flag(api, item, "critical", new_anchor).status_code == 404
    assert _flag(api, item, None, old_anchor, url=OTHER_URL).status_code == 404
    mislabelled = EvidenceItem.objects.create(label="EV-0002", created_by=api.user, is_synthetic=True)
    _version(mislabelled, 1, cases[0])
    assert _flag(api, mislabelled, "important", old_anchor).status_code == 404

    other_copy = UseGrant.objects.create(
        acquisition=later.blob.acquisitions.get(), proceeding=cases[0], status=UseGrant.Status.APPROVED,
    )
    assert _flag(api, item, "background").status_code == 204
    grant.status = UseGrant.Status.REVOKED
    grant.save(update_fields=["status"])
    assert _flags(api, q="private note") == _flags(api, q="valve") == EMPTY
    assert _flags(api, label=item.label)["results"][0]["importance"] == "background"
    assert _flag(api, item, None, old_anchor).status_code == 404
    assert _flags(api, OTHER_URL)["results"][0]["importance"] == "important"

    Restriction.objects.create(acquisition=other_copy.acquisition, category=Restriction.Category.SEALED,
                               basis="Synthetic restriction", created_by=api.user)
    assert _flags(api, label=item.label) == EMPTY
    assert _flag(api, item, "potential").status_code == 404


def test_legal_filters_match_only_live_links_in_this_proceeding(api, cases, source):
    version, grant = source
    case, other_case = cases
    item = version.evidence_item
    anchor, other_anchor = _passage(version), _passage(version)
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Synthetic claim")
    proposition = FactualProposition.objects.create(
        proceeding=case, local_id="P1", text="Synthetic proposition", created_by=api.user,
    )
    wrong_claim = ClaimIssue.objects.create(proceeding=other_case, local_id="A2", title="Other case")
    for target in [{"claim": claim, "direction": "supports"}, {"proposition": proposition, "direction": "context"},
                   {"claim": wrong_claim, "direction": "contradicts"}]:
        EvidenceUse.objects.create(
            proceeding=case, evidence_item=item, acquisition=grant.acquisition, anchor=anchor, author=api.user, **target,
        )
    for flagged_anchor in (None, anchor, other_anchor):
        assert _flag(api, item, "potential", flagged_anchor).status_code == 204
    assert {row["anchor_id"] for row in _flags(api, linked="yes")["results"]} == {None, anchor.pk}
    assert {row["anchor_id"] for row in _flags(api, linked="no")["results"]} == {other_anchor.pk}
    assert _flags(api, linked="yes", target="A1", direction="supports")["count"] == 2
    assert _flags(api, target="P1", direction="context")["count"] == 2
    assert _flags(api, target="A1", direction="context") == EMPTY
    assert _flags(api, target="A2") == EMPTY
    assert _flags(api, direction="contradicts") == EMPTY

    # A second approved copy keeps the version visible but does not authorize links relying on a revoked copy.
    new_copy = Acquisition.objects.create(
        evidence_item=item, blob=version.blob, created_by=api.user, request_id="independent-copy",
    )
    UseGrant.objects.create(acquisition=new_copy, proceeding=case, status=UseGrant.Status.APPROVED)
    grant.status = UseGrant.Status.REVOKED
    grant.save(update_fields=["status"])
    assert _flags(api, linked="no")["count"] == 3
    assert _flags(api, target="A1") == _flags(api, linked="yes") == EMPTY


def test_sync_excludes_revoked_passages_and_rejects_missing_anchor(api, cases, source):
    version, grant = source
    item = version.evidence_item
    anchor = _passage(version)
    assert _flag(api, item, "potential", anchor, note="Synthetic sync note").status_code == 204
    device = SyncDevice.objects.create(
        user=api.user, name="Test desktop", replica_uuid=uuid.uuid4(), token_prefix="test", token_hash="hash",
    )
    batch = serializer.export_changes(device, since=0, limit=500)
    flag_changes = [change for change in batch["changes"] if change["model"] == "documents.EvidenceFlag"]
    assert len(flag_changes) == 1 and flag_changes[0]["fields"]["anchor"] == str(uuid_for(anchor))
    assert not hooks.supports_batch(flag_changes, set())
    assert hooks.supports_batch(flag_changes, {"evidence-flags-v1"})
    missing_anchor = {**flag_changes[0], "uuid": str(uuid.uuid4()),
                      "fields": {**flag_changes[0]["fields"], "anchor": str(uuid.uuid4())}}
    missing_anchor.pop("natural_key")
    applied = applier.apply_batch([missing_anchor], default_user=api.user)
    assert applied["applied"] == 0
    assert EvidenceFlag.objects.get().anchor == anchor

    # Revoking the version grant with another case still allowed must not export the flag's note.
    UseGrant.objects.create(acquisition=grant.acquisition, proceeding=cases[1], status=UseGrant.Status.APPROVED)
    grant.status = UseGrant.Status.REVOKED
    grant.save(update_fields=["status"])
    revoked = serializer.export_changes(device, since=0, limit=500)
    assert all(change["model"] != "documents.EvidenceFlag" for change in revoked["changes"])
    incoming = {**flag_changes[0], "fields": {**flag_changes[0]["fields"], "note": "Edited while revoked"}}
    received = push.receive(device, [incoming], serializer.latest_cursor())
    assert received["applied"] == 0 and received["errors"]
    assert EvidenceFlag.objects.get().note == "Synthetic sync note"


def test_file_flag_syncs_clear_and_reflag_as_edits_of_one_row(api, source):
    version, _ = source
    assert _flag(api, version.evidence_item, "important", note="Old note").status_code == 204
    flag = EvidenceFlag.objects.get()
    assert rows.natural_key(flag, rows.UuidCache())["anchor_uuid"] is None
    cursor = serializer.latest_cursor()
    assert _flag(api, version.evidence_item, None).status_code == 204
    changes = serializer.export_local_changes(api.user, since=cursor, limit=500)["changes"]
    [cleared] = changes
    assert cleared["uuid"] == str(uuid_for(flag)) and cleared["op"] == "U"
    assert cleared["fields"]["importance"] is None and cleared["fields"]["note"] == ""
    assert _flag(api, version.evidence_item, "potential").status_code == 204
    assert EvidenceFlag.objects.get().pk == flag.pk
    assert _flags(api)["results"][0]["note"] == ""

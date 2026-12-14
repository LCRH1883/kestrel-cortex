"""Court document names, drafts beside versions, version files, deleting and moving versions."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.cases.models import PleadingParagraph, PleadingVersion
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.search import service as search_service

from .models import DeletedPleading, DocumentDraft, DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, VersionFile
from .services import sync_existing_pleadings
from .tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db


def _court_file(user, proceeding, label, title):
    return _make_evidence(user, proceeding, label, title, area="court_documents")


def _doc(api_client, p1, pp_a, label, title="Notice of Civil Claim"):  # noqa: F811
    res = api_client.post(f"/api/proceedings/{p1.code}/documents", {
        "doc_type_code": "response_civil_claim", "display_label": title, "party_id": pp_a.id, "evidence_label": label,
    }, format="json")
    assert res.status_code == 201, res.content
    return res.json()


def _url(p1, fam, rest=""):
    return f"/api/proceedings/{p1.code}/documents/{fam['id']}{rest}"


def test_amending_renames_and_keeps_the_old_title_as_another_name(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    v1, _ = _court_file(api_user, p1, "EV-N1", "nocc")
    v2, _ = _court_file(api_user, p1, "EV-N2", "amended nocc")
    fam = _doc(api_client, p1, pp_a, v1.label)
    res = api_client.post(_url(p1, fam, "/versions"), {
        "role": "amended", "evidence_label": v2.label, "display_label": "Amended Notice of Civil Claim",
    }, format="json")
    assert res.status_code in (200, 201), res.content
    detail = api_client.get(_url(p1, fam)).json()
    assert detail["display_label"] == "Amended Notice of Civil Claim"
    assert detail["other_names"] == ["Notice of Civil Claim"]
    assert [(v["version_number"], v["title"]) for v in detail["versions"]] == [
        (2, "Amended Notice of Civil Claim"), (1, "Notice of Civil Claim")]

    res = api_client.patch(_url(p1, fam, "/names"), {"short_name": "NOCC", "other_names": ["Claim", "claim", " "]},
                           format="json")
    assert res.json()["short_name"] == "NOCC" and res.json()["other_names"] == ["Claim"]
    # Search finds it by another name.
    rows = api_client.get(f"/api/proceedings/{p1.code}/documents", {"q": "nocc"}).json()
    rows = rows["items"]
    assert fam["id"] in [r["id"] for r in rows]


def test_drafts_beside_versions_and_making_one_a_version(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    v1, _ = _court_file(api_user, p1, "EV-D1", "nocc")
    draft_item, _ = _court_file(api_user, p1, "EV-D2", "draft")
    fam = _doc(api_client, p1, pp_a, v1.label)
    first = fam["versions"][0]["id"] if fam.get("versions") else DocumentFamilyVersion.objects.get(family_id=fam["id"]).id
    res = api_client.post(_url(p1, fam, "/drafts"), {
        "evidence_label": draft_item.label, "title": "Amended Notice of Civil Claim", "beside_version_id": first,
    }, format="json")
    assert res.status_code == 201, res.content
    (d,) = res.json()["drafts"]
    assert (d["title"], d["beside_version_number"], d["file"]["label"]) == ("Amended Notice of Civil Claim", 1,
                                                                         EvidenceItem.objects.get(pk=draft_item.pk).label)

    res = api_client.post(_url(p1, fam, f"/drafts/{d['id']}/make-version"), {"role": "amended"}, format="json")
    assert res.status_code == 201, res.content
    body = res.json()
    assert body["display_label"] == "Amended Notice of Civil Claim"
    assert body["versions"][0]["evidence"]["label"] == EvidenceItem.objects.get(pk=draft_item.pk).label
    assert body["drafts"][0]["beside_version_number"] == 2  # kept beside the new version

    # Deleting the draft only unlinks it: version 2 still uses the file.
    res = api_client.delete(_url(p1, fam, f"/drafts/{d['id']}"), {"reason": "done"}, format="json")
    assert res.status_code == 200 and res.json()["drafts"] == []
    assert EvidenceItem.objects.get(pk=draft_item.pk).trashed_at is None


def test_deleting_a_draft_trashes_its_own_file(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    v1, _ = _court_file(api_user, p1, "EV-T1", "nocc")
    item, _ = _court_file(api_user, p1, "EV-T2", "draft")
    fam = _doc(api_client, p1, pp_a, v1.label)
    d = api_client.post(_url(p1, fam, "/drafts"), {"evidence_label": item.label}, format="json").json()["drafts"][0]
    res = api_client.delete(_url(p1, fam, f"/drafts/{d['id']}"), {}, format="json")  # no reason needed
    assert res.status_code == 200 and res.json()["drafts"] == []
    assert EvidenceItem.objects.get(pk=item.pk).trashed_at is not None
    assert not DocumentDraft.objects.filter(id=d["id"]).exists()


def test_files_of_a_filed_version_can_be_deleted(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    v1, _ = _court_file(api_user, p1, "EV-F1", "nocc")
    stamped, _ = _court_file(api_user, p1, "EV-F2", "stamped")
    fam = _doc(api_client, p1, pp_a, v1.label)
    vid = DocumentFamilyVersion.objects.get(family_id=fam["id"]).id
    res = api_client.post(_url(p1, fam, f"/versions/{vid}/files"), {"evidence_label": stamped.label,
                                                                    "kind": "stamped_copy"}, format="json")
    assert res.status_code == 201, res.content
    api_client.post(_url(p1, fam, "/events"), {"event_kind": "filed", "event_date": "2026-03-03",
                                               "family_version_id": vid}, format="json")
    (f,) = api_client.get(_url(p1, fam)).json()["version_files"]
    res = api_client.delete(_url(p1, fam, f"/versions/{vid}/files/{f['id']}"), {}, format="json")
    assert res.status_code == 200 and res.json()["version_files"] == []
    assert EvidenceItem.objects.get(pk=stamped.pk).trashed_at is not None
    assert not VersionFile.objects.filter(id=f["id"]).exists()


def test_delete_and_move_versions(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    a1, _ = _court_file(api_user, p1, "EV-M1", "nocc")
    a2, _ = _court_file(api_user, p1, "EV-M2", "amended")
    b1, _ = _court_file(api_user, p1, "EV-M3", "reply")
    fam = _doc(api_client, p1, pp_a, a1.label)
    other = _doc(api_client, p1, pp_a, b1.label, title="Reply")
    api_client.post(_url(p1, fam, "/versions"), {"role": "amended", "evidence_label": a2.label,
                                                 "display_label": "Amended Notice of Civil Claim"}, format="json")
    v1, v2 = DocumentFamilyVersion.objects.filter(family_id=fam["id"]).order_by("version_number")

    api_client.post(_url(p1, fam, "/events"), {"event_kind": "filed", "event_date": "2026-03-03",
                                               "family_version_id": v1.id}, format="json")
    check = api_client.get(_url(p1, fam, f"/versions/{v1.id}/remove")).json()
    assert check["blocked"] is None and check["on_record"]

    # The unfiled amendment was put under the wrong document: move it to Reply.
    res = api_client.post(_url(p1, fam, f"/versions/{v2.id}/move"), {"family_id": other["id"]}, format="json")
    assert res.status_code == 200, res.content
    assert res.json()["id"] == other["id"] and len(res.json()["versions"]) == 2
    back = api_client.get(_url(p1, fam)).json()
    assert back["display_label"] == "Notice of Civil Claim"  # version 1 is current again, with its title

    res = api_client.post(f"/api/proceedings/{p1.code}/documents/{other['id']}/versions/{v2.id}/remove",
                          {"reason": "Not ours"}, format="json")
    assert res.status_code == 200, res.content
    assert not DocumentFamilyVersion.objects.filter(id=v2.id).exists()
    assert EvidenceItem.objects.get(pk=a2.pk).trashed_at is not None


def test_deleting_a_document_removes_it_and_trashes_its_files(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    item, _ = _court_file(api_user, p1, "EV-X1", "nocc")
    fam = _doc(api_client, p1, pp_a, item.label)
    api_client.post(_url(p1, fam, "/events"), {"event_kind": "filed", "event_date": "2026-03-03"}, format="json")
    res = api_client.post(_url(p1, fam, "/remove"), {}, format="json")
    assert res.status_code == 200, res.content
    assert api_client.get(_url(p1, fam)).status_code == 404
    assert EvidenceItem.objects.get(pk=item.pk).trashed_at is not None
    rows = api_client.get(f"/api/proceedings/{p1.code}/documents").json()["items"]
    assert fam["id"] not in [r["id"] for r in rows]


def test_sync_mirrors_new_amendments_and_keeps_deleted_pleadings_out(api_client, api_user, two_proceedings):  # noqa: F811
    p, _p2, author, _b, _c = two_proceedings
    base = f"/api/proceedings/{p.code}"
    fields = {"proceeding": p, "author": author, "doc_type": PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM}
    original = PleadingVersion.objects.create(title="Original", **fields)
    para = PleadingParagraph.objects.create(version=original, order=1, label="1", text="Original text")
    (family,) = api_client.get(f"{base}/documents").json()["items"]
    first = DocumentFamilyVersion.objects.get(pleading_version=original)
    assert first.paragraphs.get().pleading_paragraph == para

    with CaptureQueriesContext(connection) as queries:
        assert sync_existing_pleadings(p, api_user) == 0
    assert not any(PleadingParagraph._meta.db_table in q["sql"] for q in queries)

    amendment = PleadingVersion.objects.create(title="Amended", supersedes=original, **fields)
    assert api_client.get(f"{base}/court-timeline").status_code == 200
    second = DocumentFamilyVersion.objects.get(pleading_version=amendment)
    assert (second.family_id, second.predecessor_id, second.is_current) == (family["id"], first.id, True)
    first.refresh_from_db()
    assert not first.is_current

    assert api_client.post(_url(p, family, "/remove"), {}, format="json").status_code == 200
    for _ in range(2):
        assert api_client.get(f"{base}/documents").json()["items"] == []
        assert api_client.get(f"{base}/court-timeline").json()["items"] == []
    assert api_client.post(f"{base}/documents/sync-pleadings").json() == {"synced": 0}
    ids = {original.id, amendment.id}
    assert set(DeletedPleading.objects.values_list("pleading_version_id", flat=True)) == ids
    assert set(PleadingVersion.objects.filter(proceeding=p).values_list("id", flat=True)) == ids
    assert PleadingParagraph.objects.get(pk=para.pk).text == "Original text"
    assert not DocumentFamily.objects.filter(proceeding=p).exists()
    assert not DocumentFamilyVersion.objects.filter(pleading_version_id__in=ids).exists()


def test_reused_bytes_do_not_authorize_a_revoked_version(api_client, api_user, two_proceedings):  # noqa: F811
    p, _p2, author, _b, _c = two_proceedings
    base = f"/api/proceedings/{p.code}"
    item, first = _court_file(api_user, p, "CD-R1", "First file")
    other, shared = _court_file(api_user, p, "CD-R2", "Other file")
    second = DocumentVersion.objects.create(
        evidence_item=item, number=2, blob=shared.blob, original_name="restricted.pdf", kind="pdf", created_by=api_user,
    )
    copy = Acquisition.objects.create(
        evidence_item=item, blob=shared.blob, method=Acquisition.Method.FILED, original_filename=second.original_name,
        request_id="second-copy", created_by=api_user,
    )
    grant = UseGrant.objects.create(
        acquisition=copy, proceeding=p, status=UseGrant.Status.APPROVED, reviewed_by=api_user,
    )
    restricted = _doc(api_client, p, author, item.label, title="Confidential filing")
    assert restricted["versions"][0]["evidence"]["version"] == 2
    restricted_id = restricted["versions"][0]["id"]
    paragraphs_url = _url(p, restricted, f"/versions/{restricted_id}/paragraphs")
    para = ParagraphAnchor.objects.create(
        family_version_id=restricted_id, label="1", order=1, text="Withdrawn transcript", created_by=api_user,
    )

    def search(query):
        return search_service.search(api_user, p, query, kinds=["case_document"])["results"]

    assert any(hit.get("paragraph_id") == para.pk for hit in search("Withdrawn transcript"))
    assert api_client.get(paragraphs_url).status_code == 200
    visible = _doc(api_client, p, author, other.label)
    vid = visible["versions"][0]["id"]
    for suffix in ("/drafts", f"/versions/{vid}/files"):
        res = api_client.post(_url(p, visible, suffix), {"evidence_label": item.label}, format="json")
        assert res.status_code == 201, res.content
    letter = api_client.post(f"{base}/case-correspondence", {
        "subject": "Shared file", "evidence_label": item.label, "evidence_version": 2,
    }, format="json").json()
    grant.status = UseGrant.Status.REVOKED
    grant.save(update_fields=["status"])

    assert set(scope.all_visible_versions(p)) == {first, shared}
    assert api_client.get(_url(p, restricted)).status_code == 404
    assert api_client.get(paragraphs_url).status_code == 404
    assert api_client.post(paragraphs_url, {"text": "Another paragraph"}, format="json").status_code == 404
    assert not search("Confidential filing")
    assert not search("Withdrawn transcript")
    (row,) = api_client.get(f"{base}/documents").json()["items"]
    assert row["id"] == visible["id"]
    for data in (row, api_client.get(_url(p, visible)).json()):
        for key in ("drafts", "version_files"):
            saved = data[key][0]["file"]
            assert (saved["version"], saved["saves"], saved["original_name"]) == (1, 1, first.original_name)
    detail = api_client.get(f"{base}/case-correspondence/{letter['id']}").json()
    assert detail["versions"][0]["evidence"] == {"restricted": True}
    storage = api_client.get("/api/settings/storage/evidence", {"proceeding": p.code}).json()
    assert {r["label"]: r["files"] for r in storage["items"]} == {item.label: 1, other.label: 1}

    # A paper version makes the family visible again, but never the revoked file's text or version tag.
    paper = DocumentFamilyVersion.objects.create(
        family_id=restricted["id"], version_number=2, is_current=False, created_by=api_user,
    )
    ParagraphAnchor.objects.create(
        family_version=paper, label="1", order=1, text="Printed transcript", created_by=api_user,
    )
    family_hit = next(hit for hit in search("Confidential filing") if hit["id"] == f"family-{restricted['id']}")
    assert family_hit["label"].endswith("v2")
    assert not search("Withdrawn transcript")
    assert any(hit.get("version_id") == paper.id for hit in search("Printed transcript"))


def test_an_amendment_is_titled_amended_and_names_the_document(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    v1, _ = _court_file(api_user, p1, "EV-T1", "nocc")
    v2, _ = _court_file(api_user, p1, "EV-T2", "amended")
    fam = _doc(api_client, p1, pp_a, v1.label, title="Notice of Civil Claim")
    res = api_client.post(_url(p1, fam, "/versions"), {"role": "amended", "evidence_label": v2.label}, format="json")
    assert res.status_code in (200, 201), res.content
    detail = api_client.get(_url(p1, fam)).json()
    assert detail["display_label"] == "Amended Notice of Civil Claim"
    assert detail["other_names"] == ["Notice of Civil Claim"]
    row = next(r for r in api_client.get(f"/api/proceedings/{p1.code}/documents?auto_sync=0").json()["items"]
               if r["id"] == fam["id"])
    assert row["display_label"] == "Amended Notice of Civil Claim"
    assert sorted(h["version_number"] for h in row["history"]) == [1, 2]


def test_a_one_version_document_can_be_merged_into_another(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    a, _ = _court_file(api_user, p1, "EV-M1", "nocc")
    b, _ = _court_file(api_user, p1, "EV-M2", "amended nocc filed separately")
    main = _doc(api_client, p1, pp_a, a.label, title="Notice of Civil Claim")
    stray = _doc(api_client, p1, pp_a, b.label, title="Amended Notice of Civil Claim")
    stray_v = DocumentFamilyVersion.objects.get(family_id=stray["id"])
    res = api_client.post(_url(p1, stray, f"/versions/{stray_v.id}/move"), {"family_id": main["id"]}, format="json")
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["display_label"] == "Amended Notice of Civil Claim"
    assert [(v["version_number"], v["role"], v["is_current"]) for v in body["versions"]] == [
        (2, "amended", True), (1, "primary_text", False)]
    assert api_client.get(_url(p1, stray)).status_code == 404

"""Delete means delete, even a filed court document; erasing one leaves the register entry without its file."""

import pytest

from caseorg_core.documents.models import EvidenceItem

from .models import DocumentFamilyVersion
from .tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401 - fixtures


def _register(api_client, p1, pp_a, label):  # noqa: F811
    res = api_client.post(f"/api/proceedings/{p1.code}/documents", {
        "doc_type_code": "response_civil_claim", "display_label": "Response", "party_id": pp_a.id,
        "evidence_label": label,
    }, format="json")
    assert res.status_code == 201, res.content
    return res.json()


@pytest.mark.django_db
def test_a_filed_court_document_can_be_deleted(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _b, _c = two_proceedings
    item, _v = _make_evidence(api_user, p1, "CD-FILED-1", "Filed response", area="court_documents")
    fam = _register(api_client, p1, pp_a, item.label)
    api_client.post(f"/api/proceedings/{p1.code}/documents/{fam['id']}/events",
                    {"event_kind": "filed", "event_date": "2026-03-02"}, format="json")
    res = api_client.post(f"/api/proceedings/{p1.code}/evidence/{item.label}/trash", {"reason": "x"}, format="json")
    assert res.status_code == 200, res.content
    assert EvidenceItem.objects.get(pk=item.pk).trashed_at is not None


@pytest.mark.django_db
def test_erasing_an_unfiled_court_document_keeps_the_register_entry_paper_only(
    api_client, api_user, two_proceedings  # noqa: F811
):
    p1, _p2, pp_a, _b, _c = two_proceedings
    item, _v = _make_evidence(api_user, p1, "CD-DRAFT-1", "Draft response", area="court_documents")
    fam = _register(api_client, p1, pp_a, item.label)
    assert api_client.post(f"/api/proceedings/{p1.code}/evidence/{item.label}/trash", {"reason": "Wrong file"},
                           format="json").status_code == 200
    res = api_client.post(f"/api/proceedings/{p1.code}/trash/{item.label}/erase", {"confirm": item.label},
                          format="json")
    assert res.status_code == 200, res.content
    assert not EvidenceItem.objects.filter(pk=item.pk).exists()
    dfv = DocumentFamilyVersion.objects.get(family_id=fam["id"])
    assert dfv.document_version_id is None

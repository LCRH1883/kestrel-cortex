"""Revoking use of an item reports the court register entries of that case that keep it as their file."""

import pytest

from caseorg_core.documents.models import UseGrant
from caseorg_core.review import grants

from .models import DocumentFamilyVersion
from .tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401


@pytest.mark.django_db
def test_a_filed_register_entry_is_listed_and_kept(api_client, api_user, two_proceedings):  # noqa: F811
    p1, p2, pp_a, _pp_b, _pp_c = two_proceedings
    item, _ver = _make_evidence(api_user, p1, "CD-9101", "Filed NOCC (synthetic)", area="court_documents")
    created = api_client.post(f"/api/proceedings/{p1.code}/documents", {
        "doc_type_code": "nocc", "display_label": "Notice of Civil Claim", "party_id": pp_a.id,
        "evidence_label": item.label, "meaningful_date": "2025-04-12", "date_kind": "filed", "status": "active",
    }, format="json")
    assert created.status_code == 201, created.content
    entry = DocumentFamilyVersion.objects.get(document_version__evidence_item=item)

    result = grants.revoke(UseGrant.objects.get(acquisition__evidence_item=item, proceeding=p1), reason="Wrong file",
                           user=api_user)
    kept = [k for k in result["kept"] if k["kind"] == "register_entry"]
    assert [k["label"] for k in kept] == ["Notice of Civil Claim v1"]
    assert "filed 2025-04-12" in kept[0]["detail"] and item.label in kept[0]["detail"]
    entry.refresh_from_db()
    assert entry.document_version.evidence_item_id == item.id
    # Another case learns nothing about this case's register.
    from caseorg_core.documents import kept_uses

    assert [k for k in kept_uses.found(p2, item) if k["kind"] == "register_entry"] == []

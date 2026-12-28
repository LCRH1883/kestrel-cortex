"""A file that is a filed court document of a case is not handed to another case after it was taken out."""

import pytest
from rest_framework.exceptions import ValidationError

from caseorg_core.documents import release
from caseorg_core.review import move, services

from .tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401


@pytest.mark.django_db
@pytest.mark.parametrize("date_kind", ["filed", "received"])
def test_a_register_entry_keeps_its_file_in_the_case(api_client, api_user, two_proceedings, date_kind):  # noqa: F811
    p1, p2, party, *_ = two_proceedings
    item, version = _make_evidence(api_user, p1, "CD-9102", "Filed NOCC (synthetic)", area="court_documents")
    item.proceeding = p1
    item.save(update_fields=["proceeding"])
    assert release.holds([item])[0].text == f"{p1.code} still uses it or one of its attachments."
    created = api_client.post(f"/api/proceedings/{p1.code}/documents", {
        "doc_type_code": "nocc", "display_label": "Notice of Civil Claim", "party_id": party.id,
        "evidence_label": item.label, "meaningful_date": "2025-04-12", "date_kind": date_kind, "status": "active",
    }, format="json")
    assert created.status_code == 201, created.content

    out = move.move_item(p1, item, to="inbox", reason="Wrong case", user=api_user)

    assert out["released"] is False
    assert any("Notice of Civil Claim v1" in why for why in out["not_released"])
    with pytest.raises(ValidationError, match="Notice of Civil Claim v1"):
        services.assign([item.acquisitions.get()], p2, purpose="litigation", audience="private", user=api_user)
    item.refresh_from_db()
    assert item.proceeding_id == p1.pk and version.evidence_item_id == item.pk


@pytest.mark.django_db
def test_a_link_made_by_hand_keeps_it(api_user, two_proceedings):  # noqa: F811
    from caseorg_core.sync.identity import uuid_for
    from caseorg_legal.arguments.models import RecordLink

    p1, _p2, party, *_ = two_proceedings
    item, _version = _make_evidence(api_user, p1, "EV-9103", "Linked note (synthetic)")
    item.proceeding = p1
    item.save(update_fields=["proceeding"])
    RecordLink.objects.create(proceeding=p1, first_kind="evidence", first_uuid=uuid_for(item),
                              second_kind="party", second_uuid=uuid_for(party), created_by=api_user)
    out = move.move_item(p1, item, to="inbox", reason="Wrong case", user=api_user)
    assert out["not_released"] == [f"{p1.code} has records of it: links between records."]

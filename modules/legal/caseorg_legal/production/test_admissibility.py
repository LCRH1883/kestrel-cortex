import pytest
from django.db import IntegrityError, transaction

from caseorg_core.documents.models import UseGrant
from .admissibility import sync_visible
from .models import AdmissibilityRecord


def test_sourced_review_is_private_case_scoped_and_keeps_history(world, client):
    item, _ = world.item()
    source, version = world.item()
    url = f"/api/proceedings/{world.case.code}/evidence/{item.label}/admissibility"
    assert client.get(url).json() == []
    payload = {"status": "disputed", "source_label": source.label, "source_version": version.number,
               "previous": None, "pinpoint": "Ruling, paragraph 2"}
    def post(**overrides):
        return client.post(url, {**payload, **overrides}, format="json")

    assert post(source_version=2).status_code == 404
    foreign, _ = world.item(case=world.other)
    assert post(source_label=foreign.label).status_code == 404
    first = post()
    assert first.status_code == 201
    row = first.json()[0]
    assert row["source_label"] == source.label and row["recorded_by"] == world.user.username
    assert post().status_code == 200
    assert post(status="admitted").status_code == 409
    assert post(previous=row["id"], status="admitted").status_code == 201
    assert [r["status"] for r in client.get(url).json()] == ["admitted", "disputed"]
    with pytest.raises(IntegrityError), transaction.atomic():
        AdmissibilityRecord.objects.filter(pk=row["id"]).update(status="excluded")
    assert sync_visible({row["id"]}) == {row["id"]}
    UseGrant.objects.filter(acquisition__evidence_item=source).update(status=UseGrant.Status.REVOKED)
    assert client.get(url).json()[1] == {"id": row["id"], "available": False}
    assert sync_visible({row["id"]}) == set()
    assert client.get(url.replace(world.case.code, world.other.code)).status_code == 404


def test_demo_reset_removes_only_decisions_in_synthetic_cases(world):
    from .seed import remove_synthetic

    item, source = world.item()
    world.other.is_synthetic = False
    world.other.save(update_fields=["is_synthetic"])
    # An item shared by a demo and a real case must retain the real case's review.
    for case in (world.case, world.other):
        AdmissibilityRecord.objects.create(proceeding=case, item=item, source=source,
                                          recorded_by=world.user, status="disputed")
    assert remove_synthetic() == 1
    assert list(AdmissibilityRecord.objects.values_list("proceeding_id", flat=True)) == [world.other.pk]

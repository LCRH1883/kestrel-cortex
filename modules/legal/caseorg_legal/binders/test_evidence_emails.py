import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.tests.conftest import client, user  # noqa: F401
from caseorg_core.correspondence.tests.test_numbers import ingest
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.extraction.jobs import queue_extraction, run_extraction

from .models import Audience, Binder, BinderEdition


@pytest.mark.django_db
def test_email_placement_is_scoped_and_atomic(user, client):  # noqa: F811
    case = Proceeding.objects.get(code="C1")
    binder = Binder.objects.create(proceeding=case, title="Working", audience=Audience.PRIVATE, created_by=user)
    edition = BinderEdition.objects.create(binder=binder, number=1)
    url = f"/api/proceedings/C1/binder-editions/{edition.id}/place-emails"
    copies = []
    for raw in (fixtures.email_a(), fixtures.email_b()):
        source = ingest(user, raw, in_evidence=True)
        copies.append(EvidenceItem.objects.get(copied_from__label=source.label))
        run_extraction(queue_extraction(copies[-1].versions.get()).id)
    emails = [{"label": item.label, "version": 1} for item in copies]
    data = {"emails": emails, "volume": 1, "tab": "A", "leaf_start": 5}
    result = client.post(url, data, format="json")
    assert result.status_code == 201, result.content
    count = edition.leaves.count()
    assert count >= 2 and result.json()["next_leaf"] == 5 + count
    data["leaf_start"] = 5 + count
    UseGrant.objects.filter(proceeding=case, acquisition__evidence_item=copies[1]).update(status=UseGrant.Status.REVOKED)
    assert client.post(url, data, format="json").status_code == 404
    assert edition.leaves.count() == count

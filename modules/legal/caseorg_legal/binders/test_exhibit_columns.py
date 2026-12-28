"""The Exhibit column of the Files list comes from this case's court exhibits, registered from the binders app."""

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.documents.tests import client, upload  # noqa: F401 - fixtures
from caseorg_legal.binders.models import CourtExhibit

pytestmark = pytest.mark.django_db(transaction=True)


def test_exhibit_number_shows_for_this_case_only(client, isolated_vault):  # noqa: F811
    label = upload(client, fixtures.text_pdf([["Synthetic exhibit"]])).json()["label"]
    item = EvidenceItem.objects.get(label=label)
    c1, c2 = Proceeding.objects.get(code="C1"), Proceeding.objects.get(code="C2")
    CourtExhibit.objects.create(proceeding=c1, hearing="Trial", designation="Ex. 2", evidence_item=item,
                                status=CourtExhibit.Status.PROPOSED)
    CourtExhibit.objects.create(proceeding=c1, hearing="Motion", designation="Ex. 4", evidence_item=item,
                                status=CourtExhibit.Status.MARKED)
    CourtExhibit.objects.create(proceeding=c2, hearing="Trial", designation="Ex. 99", evidence_item=item)
    row = next(r for r in client.get("/api/proceedings/C1/evidence").json() if r["label"] == label)
    assert row["exhibit"] == "Ex. 4"  # marked wins over proposed
    assert {e["designation"] for e in row["exhibits"]} == {"Ex. 2", "Ex. 4"}
    assert client.get(f"/api/proceedings/C1/evidence/{label}/details").json()["exhibit"] == "Ex. 4"

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .models import FamilyLink, UseGrant


def test_attachment_origin_requires_both_exact_receipts(client, user):
    case = Proceeding.objects.get(code="C1")
    parent, version, grant_source = make_source(user, case, "EV-9110", [("Parent", "embedded")])
    child, leaf, copy = make_source(user, case, "EV-9111", [("Child", "embedded")])
    FamilyLink.objects.create(parent_version=version, child_version=leaf, child_item=child,
                              child_acquisition=copy, locator="1.2", role=FamilyLink.Role.ATTACHMENT)
    url = f"/api/proceedings/C1/evidence/{child.label}"
    assert client.get(url).json()["attachment_origins"] == [
        {"parent": parent.label, "version": version.number, "child_version": leaf.number, "occurrence": 1}
    ]
    UseGrant.objects.filter(acquisition=grant_source).delete()
    assert client.get(url).json()["attachment_origins"] == []

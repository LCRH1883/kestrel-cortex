"""A copy keeps up with the privilege tag and restrictions its original gets later. Synthetic data only."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.copies import copy_item, evidence_copy
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review import policy
from caseorg_core.review.models import PrivilegeAssessment, Restriction

pytestmark = pytest.mark.django_db
S = PrivilegeAssessment.State


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("copier", password="a-long-test-password")


@pytest.fixture
def case():
    return Proceeding.objects.create(code="CPA", title="Copies", is_synthetic=True)


@pytest.fixture
def pair(user, case, client):
    client.force_login(user)
    item, version, _ = make_source(user, case, "EV-CP-1", [("Synthetic letter.", "text")])
    EvidenceItem.objects.filter(pk=item.pk).update(area="correspondence")
    item.refresh_from_db()
    return item, evidence_copy(item, user=user, proceeding=case)


def post(client, path, body):
    response = client.post(f"/api/{path}", body, content_type="application/json")
    assert response.status_code in (200, 201), response.content
    return response.json()


def privilege(client, item, state="asserted", **more):
    return post(client, "privilege-assessments", {
        "label": item.label, "case": "CPA", "state": state, "grounds": ["solicitor_client"] if state == "asserted" else [], **more})


def restrict(client, item, **more):
    return post(client, "restrictions", {"label": item.label, "case": "CPA", "category": "private", "proceedings": ["CPA"], **more})


def allowed(user, case, item, destination):
    return policy.decide(user, case, item=item, destination=destination).allowed


def test_a_tag_or_restriction_added_later_reaches_the_copy_and_a_copy_of_it(client, user, case, pair):
    item, copy = pair
    second = copy_item(copy, "correspondence", user=user, proceedings=[case])
    assert allowed(user, case, copy, policy.HOSTED_AI)
    assert privilege(client, item)["copies"] == [copy.label, second.label]
    for file in (item, copy, second):
        assert not allowed(user, case, file, policy.HOSTED_AI), file.label
        assert not allowed(user, case, file, policy.EXPORT_SHARED), file.label
    assert restrict(client, item, category="sealed")["copies"] == [copy.label, second.label]
    assert not allowed(user, case, copy, policy.UI)


def test_a_copy_already_protected_is_not_tagged_twice(client, pair):
    item, copy = pair
    privilege(client, copy)
    restrict(client, copy)
    assert privilege(client, item)["copies"] == [] and restrict(client, item)["copies"] == []
    assert Restriction.objects.filter(item=copy).count() == 1
    # A wider one is a new restriction for the copy as well.
    Restriction.objects.filter(item=copy).update(audience="shared")
    assert restrict(client, item)["copies"] == [copy.label]


def test_lifting_never_travels_and_says_which_copies_still_have_it(client, user, case, pair):
    item, copy = pair
    privilege(client, item)
    assert privilege(client, item, "reviewed_no_privilege")["copies_still"] == [copy.label]
    assert not allowed(user, case, copy, policy.HOSTED_AI)
    made = restrict(client, item)
    assert post(client, f"restrictions/{made['id']}/lift", {"reason": "Over"})["copies_still"] == [copy.label]
    assert Restriction.objects.get(item=copy).active


def test_rewording_the_tag_does_not_undo_a_decision_on_the_copy(client, pair):
    item, copy = pair
    privilege(client, item)
    privilege(client, copy, "reviewed_no_privilege")
    assert privilege(client, item, private_rationale="Reworded")["copies"] == []
    # Tagged anew after being released, it is a new decision.
    privilege(client, item, "reviewed_no_privilege")
    assert privilege(client, item)["copies"] == [copy.label]


def test_a_restriction_of_another_case_only_does_not_reach_the_copy(client, pair):
    item, copy = pair
    Proceeding.objects.create(code="CPB", title="Other", is_synthetic=True)
    assert restrict(client, item, proceedings=["CPB"])["copies"] == []
    assert not Restriction.objects.filter(item=copy).exists()


@pytest.fixture
def behind(user, case, pair):
    """A copy made before protection travelled: the original has it, the copy does not."""
    item, copy = pair
    PrivilegeAssessment.objects.create(item=item, state=S.ASSERTED, grounds=["solicitor_client"], reviewer=user,
                                       reviewed_at=timezone.now())
    limit = Restriction.objects.create(item=item, category="private", created_by=user)
    Restriction.objects.create(item=item, category="sealed", created_by=user, effective_to=timezone.localdate() - timedelta(days=1))
    return item, copy, limit


def test_copies_left_behind_are_listed_and_protected_in_one_step(client, user, case, behind):
    item, copy, _ = behind
    url = "proceedings/CPA/copy-protection"
    [row] = client.get("/api/" + url).json()["copies"]
    assert (row["label"], row["original"]) == (copy.label, item.label)
    assert row["missing"] == ["Privilege claimed", "Private"], "the sealing has ended"
    assert post(client, url, {"labels": [copy.label], "action": "protect"}) == {"copies": [], "done": [copy.label]}
    assert not allowed(user, case, copy, policy.HOSTED_AI) and not allowed(user, case, copy, policy.EXPORT_SHARED)


def test_leaving_a_copy_as_it_is_is_remembered_and_changes_nothing(client, user, case, behind):
    item, copy, limit = behind
    url = "proceedings/CPA/copy-protection"
    assert post(client, url, {"labels": [copy.label], "action": "leave"}) == {"copies": [], "done": [copy.label]}
    assert allowed(user, case, copy, policy.HOSTED_AI) and allowed(user, case, copy, policy.EXPORT_PRIVATE)
    # A later restriction of the original is a new question, and is passed on.
    assert restrict(client, item)["copies"] == [copy.label]


def test_the_check_takes_the_same_few_queries_for_many_copies(client, user, case, behind, monkeypatch):
    def queries():
        with CaptureQueriesContext(connection) as seen:
            assert client.get("/api/proceedings/CPA/copy-protection").json()["copies"]
        return len(seen)

    before = queries()
    monkeypatch.setattr("caseorg_core.documents.copies.carry_safeguards", lambda *a, **k: None)  # as it was before
    for _ in range(6):
        copy_item(behind[0], "", user=user, proceedings=[case])
    assert len(client.get("/api/proceedings/CPA/copy-protection").json()["copies"]) == 7
    assert queries() == before


def test_copies_of_another_case_cannot_be_changed(client, user, behind):
    _, copy, _ = behind
    Proceeding.objects.create(code="CPB", title="Other", is_synthetic=True)
    assert post(client, "proceedings/CPB/copy-protection", {"labels": [copy.label], "action": "protect"})["done"] == []
    assert not Restriction.objects.filter(item=copy).exists()

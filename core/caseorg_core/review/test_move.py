"""Moving an item to another case or the Inbox, and placing it in an area of its case."""

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents import scope
from caseorg_core.documents.models import CaseEvidence, UseGrant
from caseorg_core.review.models import InboxEntry


@pytest.fixture
def setup(db, client):
    user = get_user_model().objects.create_user("mover", password="pw")
    client.force_login(user)
    a = Proceeding.objects.create(code="MVA", title="A", is_synthetic=True)
    b = Proceeding.objects.create(code="MVB", title="B", is_synthetic=True)
    item, _v, _acq = make_source(user, a, "EV-MV-1", [("Synthetic letter text.", "text")])
    return client, a, b, item


def test_move_to_another_case_revokes_here_and_approves_there(setup):
    client, a, b, item = setup
    res = client.post(f"/api/proceedings/{a.code}/evidence/{item.label}/move",
                      {"to": b.code, "reason": "Filed in the wrong case"}, content_type="application/json")
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["to"] == "MVB"
    assert body["new_label"]
    assert not scope.visible_items(a).filter(pk=item.pk).exists()
    copied = scope.visible_items(b).get(label=body["new_label"])
    assert copied.pk != item.pk
    assert copied.origin_proceeding_id == a.pk
    assert copied.origin_item_label == item.label
    assert copied.versions.get().blob.proceeding_id == b.pk


def test_move_needs_a_reason_and_a_real_case(setup):
    client, a, _b, item = setup
    url = f"/api/proceedings/{a.code}/evidence/{item.label}/move"
    assert client.post(url, {"to": "inbox", "reason": " "}, content_type="application/json").status_code == 400
    assert client.post(url, {"to": "NOPE", "reason": "x"}, content_type="application/json").status_code == 400
    assert client.post(url, {"to": a.code, "reason": "x"}, content_type="application/json").status_code == 400


def test_move_to_inbox_leaves_every_case_and_is_to_sort_again(setup):
    client, a, _b, item = setup
    res = client.post(f"/api/proceedings/{a.code}/evidence/{item.label}/move",
                      {"to": "inbox", "reason": "Decide later"}, content_type="application/json")
    assert res.status_code == 200, res.content
    assert not scope.visible_items(a).filter(pk=item.pk).exists()
    assert not UseGrant.objects.filter(acquisition__evidence_item=item, status=UseGrant.Status.APPROVED).exists()
    entry = InboxEntry.objects.get(acquisition__evidence_item=item)
    assert entry.intake_status == InboxEntry.Status.UNREVIEWED


def test_placement_never_turns_evidence_into_another_kind(setup):
    client, a, _b, item = setup
    url = f"/api/proceedings/{a.code}/evidence/{item.label}/placement"
    label = item.label
    for kind in ("court_documents", "correspondence"):
        res = client.patch(url, {"placed_in": kind}, content_type="application/json")
        assert res.status_code == 400 and "copy" in res.json()["detail"]
    item.refresh_from_db()
    assert item.label == label and item.area == ""  # nothing renumbered, nothing moved
    assert label in [r["label"] for r in client.get(f"/api/proceedings/{a.code}/evidence").json()]
    assert client.patch(url, {"placed_in": "Bad Area!"}, content_type="application/json").status_code == 400
    assert client.patch(url, {"placed_in": ""}, content_type="application/json").status_code == 200
    assert CaseEvidence.objects.get(proceeding=a, evidence_item=item).placed_in == ""


def test_preview_changes_no_grant_and_confirmation_is_bound_to_case_and_receipts(setup):
    client, a, b, item = setup
    url = f"/api/proceedings/{a.code}/evidence/{item.label}/move"
    before = list(UseGrant.objects.values())
    plan = client.get(url, {"to": b.code}).json()
    assert plan["source"] == a.code and plan["destination"] == b.code
    assert plan["receipts"] == 1 and plan["parts"] == 0
    assert before == list(UseGrant.objects.values())
    body = {"to": b.code, "reason": "Reviewed", "preview": plan["preview"]}
    assert client.post(url, {**body, "to": "inbox"}, content_type="application/json").status_code == 400
    assert client.post(url, {**body, "preview": "bad"}, content_type="application/json").status_code == 400
    UseGrant.objects.filter(proceeding=a).update(audience=UseGrant.Audience.SHAREABLE)
    assert client.post(url, body, content_type="application/json").status_code == 400
    assert not UseGrant.objects.filter(proceeding=b).exists()
    body["preview"] = client.get(url, {"to": b.code}).json()["preview"]
    assert client.post(url, body, content_type="application/json").status_code == 200
    assert client.post(url, body, content_type="application/json").status_code == 404
    assert UseGrant.objects.filter(proceeding=b).count() == 1

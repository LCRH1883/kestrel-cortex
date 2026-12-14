"""Revoking use of an item in a case, and approving it again: the service, the API, and what stops showing.

Synthetic data only."""

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from rest_framework.test import APIClient

from caseorg_core.documents import kept_uses, scope
from caseorg_core.documents.models import UseGrant, UseGrantChange
from caseorg_core.review import grants, policy, services
from caseorg_core.review.tests import assert_invisible, assert_visible, cases, client, imp, pdf, run_pending, user  # noqa: F401,E501

pytestmark = pytest.mark.django_db
WORD = "quokkaledger"


@pytest.fixture
def item(user, cases):  # noqa: F811
    res = imp(user, pdf(f"Synthetic letter about the {WORD} invoice"), cases["C1"], "letter.pdf")
    run_pending()
    grant = UseGrant.objects.get(acquisition=res.acquisition, proceeding=cases["C1"])
    assert grant.status == UseGrant.Status.APPROVED
    return {"label": res.acquisition.evidence_item.label, "grant": grant, "acq": res.acquisition}


def url(code, grant, action):
    return f"/api/proceedings/{code}/grants/{grant.id}/{action}"


def search_labels(client, code):  # noqa: F811
    body = client.get(f"/api/proceedings/{code}/search?q={WORD}").json()
    return {h.get("label") for h in body["results"]}


# ---------------------------------------------------------------- service


def test_revoke_needs_a_reason_and_logs_the_change(user, item):  # noqa: F811
    grant = item["grant"]
    # Initial import recorded the creation change.
    initial = UseGrantChange.objects.get()
    assert (initial.from_status, initial.to_status, initial.reason) == ("", "approved", "Imported for this proceeding")
    assert initial.changed_by == user and initial.changed_at == grant.reviewed_at

    for reason in (None, "", "   ", 3):
        with pytest.raises(grants.GrantChangeError, match="Say why"):
            grants.revoke(grant, reason=reason, user=user)
    assert UseGrantChange.objects.count() == 1

    result = grants.revoke(grant, reason="  Produced by mistake  ", user=user)
    grant.refresh_from_db()
    assert grant.status == UseGrant.Status.REVOKED and grant.reviewed_by == user and grant.reviewed_at
    change = grants.latest_change(grant)
    assert grant.changes.count() == 2
    assert (change.from_status, change.to_status, change.reason) == ("approved", "revoked", "Produced by mistake")
    assert change.changed_at == grant.reviewed_at and change.changed_by == user
    assert result["label"] == item["label"] and result["still_in_case"] is False and result["kept"] == []
    assert result["grant"]["latest_change"]["reason"] == "Produced by mistake"
    # Nothing is deleted: the copy, its bytes and the grant row all stay.
    assert UseGrant.objects.filter(pk=grant.pk).exists() and item["acq"].blob.versions.exists()

    with pytest.raises(grants.GrantChangeError, match="only an approved one"):
        grants.revoke(grant, reason="again", user=user)
    # The log is append-only at both the ORM and PostgreSQL trigger levels.
    with pytest.raises(ValueError):
        change.save()
    with pytest.raises(ValueError):
        change.delete()
    for sql in (
        "UPDATE documents_usegrantchange SET reason = 'edited' WHERE id = %s",
        "DELETE FROM documents_usegrantchange WHERE id = %s",
    ):
        with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(sql, [change.pk])
    assert UseGrantChange.objects.filter(pk=change.pk, reason="Produced by mistake").exists()


def test_approve_again_is_a_new_row_and_refused_when_approved(user, cases, item):  # noqa: F811
    grant = item["grant"]
    with pytest.raises(grants.GrantChangeError, match="already approved"):
        grants.approve(grant, reason="why not", user=user)
    grants.revoke(grant, reason="Wrong case", user=user)
    with pytest.raises(grants.GrantChangeError, match="Say why"):
        grants.approve(grant, reason="", user=user)
    result = grants.approve(grant, reason="Right case after all", user=user)
    assert result["grant"]["status"] == "approved" and isinstance(result["warnings"], list)
    assert [(c.from_status, c.to_status) for c in grant.changes.order_by("id")] == [
        ("", "approved"), ("approved", "revoked"), ("revoked", "approved")]
    assert scope.visible_items(cases["C1"]).filter(label=item["label"]).exists()


def test_assigning_from_inbox_records_initial_grant_change(user, cases):  # noqa: F811
    res = imp(user, pdf("Inbox item awaiting assignment"), None, "inbox.pdf")
    services.assign(
        [res.acquisition], cases["C1"], purpose=UseGrant.Purpose.LITIGATION, audience=UseGrant.Audience.PRIVATE,
        user=user, basis="Assigned for C1 review",
    )
    grant = UseGrant.objects.get(acquisition=res.acquisition, proceeding=cases["C1"])
    change = grant.changes.get()
    assert (change.from_status, change.to_status, change.reason) == ("", "approved", "Assigned for C1 review")
    assert change.changed_by == user and change.changed_at == grant.reviewed_at


def test_assigning_a_revoked_copy_again_is_logged(user, cases, item):  # noqa: F811
    grants.revoke(item["grant"], reason="Out", user=user)
    services.assign([item["acq"]], cases["C1"], purpose=item["grant"].purpose, audience=item["grant"].audience,
                    user=user, basis="Back in from the inbox")
    item["grant"].refresh_from_db()
    assert item["grant"].status == UseGrant.Status.APPROVED
    last = grants.latest_change(item["grant"])
    assert (last.from_status, last.to_status, last.reason) == ("revoked", "approved", "Back in from the inbox")


def test_another_approved_grant_keeps_the_item_and_kept_uses_are_reported(user, cases, item):  # noqa: F811
    UseGrant.objects.create(acquisition=item["acq"], proceeding=cases["C1"], purpose=UseGrant.Purpose.HEARING,
                            status=UseGrant.Status.APPROVED)
    kept_uses.register("test_kept", lambda p, i: [{"kind": "x", "label": i.label, "detail": p.code}])
    kept_uses.register("test_broken", lambda p, i: 1 / 0)
    try:
        result = grants.revoke(item["grant"], reason="Only the hearing use stays", user=user)
    finally:
        kept_uses.unregister("test_kept")
        kept_uses.unregister("test_broken")
    assert result["still_in_case"] is True
    assert {"kind": "x", "label": item["label"], "detail": "C1"} in result["kept"]


# ---------------------------------------------------------------- scope effects


def test_revoked_item_leaves_lists_search_and_ai_of_that_case_only(client, user, cases, item):  # noqa: F811
    label = item["label"]
    grant_c2 = UseGrant.objects.create(acquisition=item["acq"], proceeding=cases["C2"],
                                       status=UseGrant.Status.APPROVED)
    assert_visible(client, "C1", label)
    assert label in search_labels(client, "C1")
    item_obj = item["acq"].evidence_item
    assert policy.decide(user, cases["C1"], item=item_obj, destination=policy.LOCAL_AI).allowed

    assert client.post(url("C1", item["grant"], "revoke"), {"reason": "Not ours"}, format="json").status_code == 200
    assert_invisible(client, "C1", label)
    assert label not in search_labels(client, "C1")
    for dest in (policy.LOCAL_AI, policy.HOSTED_AI, policy.EXPORT_PRIVATE):
        assert policy.decide(user, cases["C1"], item=item_obj, destination=dest).reason_code == policy.NO_GRANT
    # The other case's own grant is untouched.
    assert_visible(client, "C2", label)
    assert label in search_labels(client, "C2")
    assert UseGrant.objects.get(pk=grant_c2.pk).status == UseGrant.Status.APPROVED

    assert client.post(url("C1", item["grant"], "approve"), {"reason": "Back"}, format="json").status_code == 200
    assert_visible(client, "C1", label)


# ---------------------------------------------------------------- API


def test_api_lists_revokes_and_checks_the_case(client, cases, item):  # noqa: F811
    grant = item["grant"]
    listed = client.get(f"/api/proceedings/C1/grants?item={item['label']}").json()
    assert [(g["id"], g["status"]) for g in listed] == [(grant.id, "approved")]
    assert listed[0]["latest_change"]["from_status"] == ""
    assert listed[0]["latest_change"]["to_status"] == "approved"
    detail = client.get(f"/api/proceedings/C1/evidence/{item['label']}").json()
    assert detail["acquisitions"][0]["grants"][0]["id"] == grant.id

    # A grant of another case is not found from here; a reason is required.
    assert client.post(url("C2", grant, "revoke"), {"reason": "x"}, format="json").status_code == 404
    assert client.post(url("C3", grant, "approve"), {"reason": "x"}, format="json").status_code == 404
    bad = client.post(url("C1", grant, "revoke"), {}, format="json")
    assert bad.status_code == 400 and "Say why" in bad.json()["detail"]

    done = client.post(url("C1", grant, "revoke"), {"reason": "Privileged copy"}, format="json")
    assert done.status_code == 200, done.content
    assert done.json()["grant"]["status"] == "revoked" and done.json()["still_in_case"] is False
    again = client.post(url("C1", grant, "revoke"), {"reason": "x"}, format="json")
    assert again.status_code == 400 and "revoked" in again.json()["detail"]
    listed = client.get(f"/api/proceedings/C1/grants?item={item['label']}").json()
    assert listed[0]["latest_change"]["reason"] == "Privileged copy"
    assert listed[0]["latest_change"]["changed_by"] == "tester"
    review = client.get(f"/api/items/{item['label']}/review").json()
    g = review["acquisitions"][0]["grants"][0]
    assert g["id"] == grant.id and g["latest_change"]["to_status"] == "revoked"
    assert client.get("/api/proceedings/C2/grants").json() == []


def test_api_refuses_signed_out_users(item):
    anon = APIClient()
    for action in ("revoke", "approve"):
        assert anon.post(url("C1", item["grant"], action), {"reason": "x"}, format="json").status_code in (401, 403)
    assert anon.get("/api/proceedings/C1/grants").status_code in (401, 403)
    assert UseGrant.objects.get(pk=item["grant"].pk).status == UseGrant.Status.APPROVED
    assert get_user_model().objects.exists()

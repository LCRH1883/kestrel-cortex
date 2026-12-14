"""The activity log itself: append-only at every level, ``record`` never raises, sign-in events, and the list API.

Synthetic data only."""

import datetime as dt
import secrets
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding

pytestmark = pytest.mark.django_db
PASSWORD = secrets.token_urlsafe()


@pytest.fixture
def staff(db):
    return get_user_model().objects.create_user("auditor", password=PASSWORD, is_staff=True)


@pytest.fixture
def staff_client(staff):
    c = APIClient()
    assert c.login(username="auditor", password=PASSWORD)
    return c


@pytest.fixture
def case(db):
    return Proceeding.objects.create(code="AUD1", title="Synthetic v. Example", is_synthetic=True)


# ---------------------------------------------------------------- append-only


def test_rows_cannot_be_edited_or_deleted_through_the_orm(staff):
    event = audit.record(staff, actions.SETTINGS_AI, target=("setting", "x", "X"))
    assert event is not None and event.actor_label == "auditor"
    event.action = "something.else"
    with pytest.raises(ValueError, match="append-only"):
        event.save()
    with pytest.raises(ValueError, match="append-only"):
        event.delete()
    with pytest.raises(ValueError, match="append-only"):
        AuditEvent.objects.filter(pk=event.pk).update(action="x.y")
    with pytest.raises(ValueError, match="append-only"):
        AuditEvent.objects.filter(pk=event.pk).delete()
    assert AuditEvent.objects.get(pk=event.pk).action == actions.SETTINGS_AI


def test_the_database_refuses_update_and_delete(staff):
    event = audit.record(staff, actions.SETTINGS_AI)
    for statement in ("UPDATE audit_auditevent SET action = 'x.y' WHERE id = %s",
                      "DELETE FROM audit_auditevent WHERE id = %s"):
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(statement, [event.pk])
    assert AuditEvent.objects.filter(pk=event.pk, action=actions.SETTINGS_AI).exists()


def test_removing_a_user_or_a_case_keeps_its_history(staff, case):
    event = audit.record(staff, actions.SETTINGS_AI, proceeding=case)
    assert event.proceeding_code == "AUD1"
    case.delete()
    staff.delete()
    event = AuditEvent.objects.get(pk=event.pk)
    assert (event.actor_label, event.proceeding_code) == ("auditor", "AUD1")


# ---------------------------------------------------------------- record never raises


def test_record_swallows_a_database_error_and_leaves_the_callers_transaction_usable(staff, case):
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("ALTER TABLE audit_auditevent RENAME TO audit_auditevent_gone")
        assert audit.record(staff, actions.SETTINGS_AI) is None
        # The caller's own work in the same transaction still runs.
        assert Proceeding.objects.filter(pk=case.pk).exists()
        with connection.cursor() as cur:
            cur.execute("ALTER TABLE audit_auditevent_gone RENAME TO audit_auditevent")
    assert audit.record(staff, actions.SETTINGS_AI) is not None


def test_record_swallows_any_error(staff):
    with mock.patch.object(AuditEvent.objects, "create", side_effect=RuntimeError("boom")):
        assert audit.record(staff, actions.SETTINGS_AI) is None


def test_detail_is_kept_small_and_bad_ips_are_dropped(staff):
    request = mock.Mock(META={"REMOTE_ADDR": "not-an-ip", "HTTP_USER_AGENT": "UA" * 300})
    event = audit.record(staff, actions.SETTINGS_AI, request=request,
                         detail={"long": "x" * 5000, "nested": {"a": [1, 2, {"b": object()}]}})
    assert event.ip is None and len(event.user_agent) == 255
    assert len(event.detail["long"]) == 300 and isinstance(event.detail["nested"]["a"][2], str)


# ---------------------------------------------------------------- sign-in


def test_sign_in_sign_out_and_failed_sign_in_are_recorded_with_ip_and_browser(staff):
    c = APIClient(REMOTE_ADDR="127.0.0.9", HTTP_USER_AGENT="SyntheticBrowser/1.0")
    assert c.post("/api/auth/login", {"username": "auditor", "password": "wrong-one"}, format="json").status_code == 400
    assert c.post("/api/auth/login", {"username": "auditor", "password": PASSWORD}, format="json").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    rows = list(AuditEvent.objects.order_by("id"))
    assert [r.action for r in rows] == [actions.SIGN_IN_FAILED, actions.SIGN_IN, actions.SIGN_OUT]
    failed, signed_in, _ = rows
    assert failed.actor_id is None and failed.actor_label == "auditor" and "wrong-one" not in str(failed.detail)
    assert signed_in.actor_id == staff.id and signed_in.ip == "127.0.0.9"
    assert signed_in.user_agent == "SyntheticBrowser/1.0"


# ---------------------------------------------------------------- list API


def _at(event, when):
    with connection.cursor() as cur:  # tests only: move a row in time beneath the guard
        cur.execute("ALTER TABLE audit_auditevent DISABLE TRIGGER audit_auditevent_append_only")
        cur.execute("UPDATE audit_auditevent SET at = %s WHERE id = %s", [when, event.pk])
        cur.execute("ALTER TABLE audit_auditevent ENABLE TRIGGER audit_auditevent_append_only")


def test_list_filters_and_pages(staff_client, staff, case):
    other = get_user_model().objects.create_user("someone", password=PASSWORD)
    for _ in range(3):
        audit.record(staff, actions.GRANT_REVOKED, proceeding=case, target=("item", 1, "EV-1"))
    audit.record(other, actions.SETTINGS_AI)
    old = audit.record(other, actions.BACKUP_MADE)
    _at(old, timezone.now() - dt.timedelta(days=10))

    body = staff_client.get("/api/settings/activity?page_size=2").json()  # with the fixture's own sign-in
    assert (body["count"], body["pages"], len(body["results"])) == (6, 3, 2)
    assert body["results"][0]["action"] == actions.SETTINGS_AI and body["results"][0]["person"] == "someone"
    assert staff_client.get("/api/settings/activity?page_size=2&page=3").json()["results"][-1]["id"] == old.id

    by_case = staff_client.get("/api/settings/activity?case=AUD1").json()
    assert by_case["count"] == 3 and by_case["results"][0]["case"] == "AUD1"
    assert by_case["results"][0]["action_label"] == "Withdrew permission to use an item in a case"
    assert staff_client.get("/api/settings/activity?person=someone").json()["count"] == 2
    assert staff_client.get("/api/settings/activity?action=backup").json()["count"] == 1
    assert staff_client.get(f"/api/settings/activity?action={actions.SETTINGS_AI}").json()["count"] == 1
    today = timezone.localdate().isoformat()
    assert staff_client.get(f"/api/settings/activity?from={today}").json()["count"] == 5
    assert staff_client.get(f"/api/settings/activity?to={today}").json()["count"] == 6
    week_ago = (timezone.localdate() - dt.timedelta(days=7)).isoformat()
    assert staff_client.get(f"/api/settings/activity?to={week_ago}").json()["count"] == 1
    assert staff_client.get("/api/settings/activity?from=yesterday").status_code == 400

    filters = staff_client.get("/api/settings/activity/filters").json()
    assert {"value": "backup", "label": "Backups"} in filters["areas"]
    assert filters["people"] == ["auditor", "someone"] and filters["cases"] == ["AUD1"]


def test_list_is_staff_only_and_read_only(staff, staff_client):
    get_user_model().objects.create_user("plain", password=PASSWORD)
    plain = APIClient()
    assert plain.login(username="plain", password=PASSWORD)
    assert plain.get("/api/settings/activity").status_code == 403
    assert plain.get("/api/settings/activity/filters").status_code == 403
    assert APIClient().get("/api/settings/activity").status_code in (401, 403)
    for method in ("post", "put", "patch", "delete"):
        assert getattr(staff_client, method)("/api/settings/activity").status_code == 405

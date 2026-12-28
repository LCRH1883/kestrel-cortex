"""Requests kept on an email: what it asks for, who asks, the answer, and that nothing hidden is named. Made up."""

from datetime import date, datetime, timezone

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_legal.register.models import CorrespondenceEntry, CorrespondenceRequest, CorrespondenceRequestActivity

from .test_correspondence_features import _make_email, case_setup, client_authed, user  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db
BASE = "/api/proceedings/C1/case-correspondence"
ASK = {"subject": "Could you send me the drawings?", "asked_by": "them", "responsible_party": "Alice Sample",
       "asked_on": "2026-03-02"}


@pytest.fixture
def mail(user, case_setup):  # noqa: F811
    for n, subject in (("COR-0001", "Drawings"), ("COR-0002", "Re: Drawings"), ("COR-0003", "Other")):
        _make_email(user, case_setup[0], n, subject, datetime(2026, 3, int(n[-1]) + 1, 17, tzinfo=timezone.utc))
    return case_setup[0]


def post(client, url, data, status=201):
    r = client.post(f"{BASE}/{url}", data, format="json")
    assert r.status_code == status, r.content
    return r.json()


def outstanding(client):
    return client.get(f"{BASE}/requests").json()


def hide(label):
    UseGrant.objects.filter(acquisition__evidence_item__label=label).update(status=UseGrant.Status.REVOKED)


def test_a_request_on_an_email_tracks_it_once(client_authed, mail):  # noqa: F811
    first = post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK})
    second = post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK, "subject": "The survey"})
    assert (first["asked_by"], first["email_label"], first["origin_direction"]) == ("them", "COR-0001", "incoming")
    assert first["origin_id"] == second["origin_id"]
    assert CorrespondenceEntry.objects.filter(source_email__label="COR-0001").count() == 1
    assert [r["email_label"] for r in outstanding(client_authed)] == ["COR-0001", "COR-0001"]


def test_nothing_is_kept_when_the_request_is_not_complete(client_authed, mail):  # noqa: F811
    post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK, "deadline": "2026-04-01"}, 400)
    post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK, "asked_by": ""}, 400)
    post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK, "asked_by": "someone"}, 400)
    post(client_authed, "requests/from-email", ASK, 400)
    assert not CorrespondenceEntry.objects.exists() and not CorrespondenceRequest.objects.exists()


def test_a_reply_that_is_an_email_answers_and_closes_in_one_step(client_authed, mail):  # noqa: F811
    row = post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK})
    url = f"{row['origin_id']}/request-activity"
    post(client_authed, url, {"kind": "response", "request_id": row["id"], "email_label": "COR-0001", "closes": True}, 400)
    assert outstanding(client_authed), "an email does not answer itself"
    post(client_authed, url, {"kind": "response", "request_id": row["id"], "email_label": "COR-0002", "closes": True})
    assert outstanding(client_authed) == []
    seen = client_authed.get(f"{BASE}/{row['origin_id']}/requests").json()
    assert [(a["kind"], (a["source"] or {}).get("email_label")) for a in seen["activity"]] == [
        ("response", "COR-0002"), ("close", None)]
    post(client_authed, url, {"kind": "response", "request_id": row["id"], "email_label": "COR-0003", "closes": True}, 400)
    assert not CorrespondenceEntry.objects.filter(source_email__label="COR-0003").exists()


def test_only_a_response_can_close(client_authed, mail):  # noqa: F811
    row = post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK})
    url = f"{row['origin_id']}/request-activity"
    for kind in ("acknowledgment", "partial"):
        post(client_authed, url, {"kind": kind, "request_id": row["id"], "email_label": "COR-0002", "closes": True}, 400)
    post(client_authed, url, {"kind": "response", "email_label": "COR-0002", "closes": True}, 400)
    assert outstanding(client_authed)


def test_one_added_by_mistake_is_closed_and_its_history_kept(client_authed, mail):  # noqa: F811
    row = post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK})
    url = f"{row['origin_id']}/request-activity"
    post(client_authed, url, {"kind": "not_request", "request_id": row["id"]})
    assert outstanding(client_authed) == []
    activity = client_authed.get(f"{BASE}/{row['origin_id']}/requests").json()["activity"]
    assert [a["label"] for a in activity] == ["Not a request"]
    post(client_authed, url, {"kind": "not_request", "request_id": row["id"]}, 400)
    post(client_authed, url, {"kind": "reopen", "request_id": row["id"]})
    assert len(outstanding(client_authed)) == 1


def test_the_case_as_it_was_shows_a_mistake_closed(client_authed, mail):  # noqa: F811
    from caseorg_core.documents import scope
    from caseorg_legal.register.reconstruction_correspondence import reconstruct_correspondence_as_of

    row = post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK})
    post(client_authed, f"{row['origin_id']}/request-activity", {"kind": "not_request", "request_id": row["id"]})
    requests = reconstruct_correspondence_as_of(mail, date(2100, 1, 1), *scope.visible_item_and_version_ids(mail))[2]
    assert [r["status_as_of"] for r in requests] == ["closed"]


def test_who_asked_can_be_set_later_on_an_old_row(client_authed, user, mail):  # noqa: F811
    entry = CorrespondenceEntry.objects.create(proceeding=mail, subject="Old letter", direction="incoming", created_by=user)
    old = CorrespondenceRequest.objects.create(origin=entry, subject="Invoices", responsible_party="Bob",
                                               asked_on=date(2026, 1, 1), created_by=user)
    assert outstanding(client_authed)[0]["asked_by"] == "", "nobody guesses for an old row"
    url = f"/api/proceedings/C1/case-correspondence/{entry.pk}/requests/{old.pk}"
    r = client_authed.patch(url, {"asked_by": "you", "deadline": "2026-05-01", "deadline_source": "The letter"}, format="json")
    assert r.status_code == 200, r.content
    assert (r.json()["asked_by"], r.json()["deadline"], r.json()["subject"]) == ("you", "2026-05-01", "Invoices")
    assert client_authed.patch(url, {"deadline": None}, format="json").status_code == 400, "a source without a date"
    assert client_authed.patch(url, {"deadline": None, "deadline_source": ""}, format="json").status_code == 200
    other = CorrespondenceEntry.objects.create(proceeding=mail, subject="Another", created_by=user)
    assert client_authed.patch(url.replace(f"/{entry.pk}/", f"/{other.pk}/"), {"asked_by": "you"}, format="json").status_code == 404


def test_a_hidden_email_gives_no_request_and_takes_none(client_authed, mail):  # noqa: F811
    row = post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK})
    hide("COR-0001")
    hide("COR-0003")
    assert outstanding(client_authed) == []
    post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK}, 404)
    post(client_authed, "requests/from-email", {"email_label": "COR-0003", **ASK}, 404)
    url = f"/api/proceedings/C1/case-correspondence/{row['origin_id']}/requests/{row['id']}"
    assert client_authed.patch(url, {"asked_by": "you"}, format="json").status_code == 404


def test_a_hidden_reply_is_not_linked(client_authed, mail):  # noqa: F811
    row = post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK})
    hide("COR-0002")
    post(client_authed, f"{row['origin_id']}/request-activity",
         {"kind": "response", "request_id": row["id"], "email_label": "COR-0002", "closes": True}, 404)
    assert outstanding(client_authed)


def test_the_number_of_queries_does_not_grow(client_authed, mail):  # noqa: F811
    def count():
        with CaptureQueriesContext(connection) as queries:
            assert client_authed.get(f"{BASE}/requests").status_code == 200
        return len(queries)

    post(client_authed, "requests/from-email", {"email_label": "COR-0001", **ASK})
    before = count()
    for label in ("COR-0002", "COR-0003"):
        post(client_authed, "requests/from-email", {"email_label": label, **ASK})
    assert count() == before and len(outstanding(client_authed)) == 3


def test_it_reaches_a_paired_copy(client_authed, user, mail, settings, tmp_path):  # noqa: F811
    from caseorg_core.sync import applier, serializer
    from caseorg_core.sync.models import SyncDevice
    from caseorg_core.sync.s3_testing import SPOKE

    settings.VAULT_DIR = tmp_path
    entry = CorrespondenceEntry.objects.create(proceeding=mail, subject="Records", created_by=user)
    request = CorrespondenceRequest.objects.create(origin=entry, subject="Invoices", responsible_party="Bob",
                                                   asked_on=date(2026, 1, 1), asked_by="them", created_by=user)
    CorrespondenceRequestActivity.objects.create(origin=entry, request=request, kind="not_request", created_by=user)
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    device, _ = SyncDevice.mint("Request desktop", SPOKE, user)
    changes = [c for c in serializer.export_changes(device, since=0, limit=500)["changes"] if "CorrespondenceRequest" in c["model"]]
    CorrespondenceRequestActivity.objects.all().delete()
    CorrespondenceRequest.objects.all().delete()
    result = applier.apply_batch(changes, default_user=user)
    assert not result["errors"], result
    assert CorrespondenceRequest.objects.get().asked_by == "them"
    assert CorrespondenceRequestActivity.objects.get().kind == "not_request"
    assert EvidenceItem.objects.count() == 3

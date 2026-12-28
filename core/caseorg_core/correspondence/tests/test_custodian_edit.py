"""Change whose mailbox an email came from after import: the direction follows, and the change is logged.
Synthetic fixtures only."""

import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import Correspondence


def _import(client, custodian=""):
    resp = client.post("/api/imports/mail-files", {
        "files": [SimpleUploadedFile("e.eml", fixtures.email_e())], "request_ids": [uuid.uuid4().hex],
        "proceeding": "C1", "custodian": custodian,
    }, format="multipart")
    assert resp.status_code == 200, resp.content
    return resp.json()["results"][0]["label"]


def _patch(client, label, custodian, code="C1"):
    return client.patch(f"/api/proceedings/{code}/correspondence/{label}/custodian", {"custodian": custodian},
                        format="json")


@pytest.mark.django_db
def test_changing_the_custodian_works_out_the_direction_again(client):
    label = _import(client)
    corr = Correspondence.objects.get(evidence_item__label=label)
    assert (corr.custodian, corr.direction) == ("", "")

    resp = _patch(client, label, "  jordan.lee@example.invalid ")
    assert resp.status_code == 200, resp.content
    assert resp.json() == {"custodian": "jordan.lee@example.invalid", "direction": "incoming"}

    sender = fixtures.SEOUL.split("<")[-1].rstrip(">")
    assert _patch(client, label, sender).json()["direction"] == "outgoing"
    # A name without an address can't tell sent from received.
    assert _patch(client, label, "Jordan's work laptop").json() == {"custodian": "Jordan's work laptop", "direction": ""}
    detail = client.get(f"/api/proceedings/C1/correspondence/{label}").json()
    assert detail["custodian"] == "Jordan's work laptop"

    events = AuditEvent.objects.filter(action=actions.CORRESPONDENCE_CUSTODIAN).order_by("id")
    assert events.count() == 3
    assert events.first().detail["to"] == "jordan.lee@example.invalid"
    assert events.first().detail["direction_to"] == "incoming"


@pytest.mark.django_db
def test_same_custodian_again_logs_nothing(client):
    label = _import(client, "jordan.lee@example.invalid")
    assert _patch(client, label, "jordan.lee@example.invalid").status_code == 200
    assert not AuditEvent.objects.filter(action=actions.CORRESPONDENCE_CUSTODIAN).exists()


@pytest.mark.django_db
def test_unknown_email_or_other_case_answers_404_and_bad_input_400(client):
    label = _import(client)
    assert _patch(client, "COR-9999", "x").status_code == 404
    assert _patch(client, label, "x", code="NOPE").status_code == 404
    assert client.patch(f"/api/proceedings/C1/correspondence/{label}/custodian", {"custodian": "x" * 201},
                        format="json").status_code == 400
    assert client.patch(f"/api/proceedings/C1/correspondence/{label}/custodian", {}, format="json").status_code == 400

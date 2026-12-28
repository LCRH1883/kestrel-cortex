"""Placeholders (CF3): a physical item with no file is an evidence item readers can show without breaking."""

import pytest

from caseorg_core.documents import fixtures
from caseorg_core.documents.models import Acquisition, EvidenceItem
from caseorg_core.documents.tests import client, upload  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db(transaction=True)

URL = "/api/proceedings/C1/evidence-placeholders"


def _add(client, request_id="placeholder-0001", **extra):  # noqa: F811
    return client.post(URL, {"title": "Signed original contract", "request_id": request_id,
                             "received_from": "Synthetic client", "description": "Kept in the safe", **extra},
                       format="json")


def test_create_and_read_a_placeholder(client, isolated_vault):  # noqa: F811
    res = _add(client)
    assert res.status_code == 201, res.content
    label = res.json()["label"]
    assert label.startswith("EV-")
    acquisition = Acquisition.objects.get(evidence_item__label=label)
    assert acquisition.blob_id is None

    rows = client.get("/api/proceedings/C1/evidence").json()
    row = next(r for r in rows if r["label"] == label)
    assert row["placeholder"] is True and row["version"] is None and row["kind"] is None
    detail = client.get(f"/api/proceedings/C1/evidence/{label}").json()
    assert detail["placeholder"] is True and detail["versions"] == []
    details = client.get(f"/api/proceedings/C1/evidence/{label}/details").json()
    assert details["placeholder"] is True and details["suggestion"] is None
    assert details["details"]["memo"] == "Kept in the safe"
    # The Evidence Inbox lists it without a file size.
    inbox = client.get("/api/inbox?status=classified")
    assert inbox.status_code == 200, inbox.content
    listed = inbox.json()
    listed = listed.get("results", listed) if isinstance(listed, dict) else listed
    assert [r["size"] for r in listed if r["label"] == label] == [0]
    # Not visible in another case.
    assert client.get(f"/api/proceedings/C2/evidence/{label}").status_code == 404


def test_placeholder_retry_is_idempotent(client, isolated_vault):  # noqa: F811
    first = _add(client).json()["label"]
    again = _add(client)
    assert again.status_code == 200 and again.json()["label"] == first
    assert EvidenceItem.objects.count() == 1


def test_placeholder_needs_a_title(client, isolated_vault):  # noqa: F811
    assert _add(client, title="  ").status_code == 400


def test_a_file_can_be_added_to_a_placeholder_later(client, isolated_vault):  # noqa: F811
    label = _add(client).json()["label"]
    res = upload(client, fixtures.text_pdf([["Synthetic scan of the original"]]), name="scan.pdf",
                 attach_to=label, replace_file=True)
    assert res.status_code == 201, res.content
    detail = client.get(f"/api/proceedings/C1/evidence/{label}").json()
    assert detail["placeholder"] is False and len(detail["versions"]) == 1

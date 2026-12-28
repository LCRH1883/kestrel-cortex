from base64 import b64decode
from email.message import EmailMessage
from io import BytesIO
from uuid import uuid4

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import EvidenceItem, FamilyLink, UseGrant

from .test_numbers import ingest

pytestmark = pytest.mark.django_db
BASE = "/api/proceedings/C1/evidence-emails"


def test_direct_embedded_preview_verifies_type_version_and_scope(user, client):
    msg = EmailMessage()
    msg["From"] = "test@example.invalid"
    msg.set_content("Synthetic")
    png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
    for data in [png, b"<html><script>alert(1)</script></html>"]:
        msg.add_attachment(data, maintype="image", subtype="png", filename="image.png")
    direct = import_file(user=user, stream=BytesIO(msg.as_bytes()), filename="test.eml",
                         proceeding=Proceeding.objects.get(code="C1"), request_id=uuid4().hex, synthetic=True)
    url = f"{BASE}/{direct.version.evidence_item.label}"
    safe, fake = client.get(url).json()["attachments"]
    endpoint = f"{url}/1/preview"
    query = {"part": safe["path"]}
    response = client.get(endpoint, query)
    assert response.content == png
    assert response["Content-Type"] == "image/png"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in response["Cache-Control"]
    assert client.get(endpoint, {"part": fake["path"]}).status_code == 404
    assert client.get(endpoint, {"part": "unknown"}).status_code == 404
    assert client.get(f"{url}/2/preview", query).status_code == 404
    assert client.get(endpoint.replace("/C1/", "/C2/"), query).status_code == 404


def test_embedded_pdf_preview_rechecks_attachment_grant(user, client):
    original = ingest(user, fixtures.email_a(), in_evidence=True)
    copy = EvidenceItem.objects.get(copied_from__label=original.label)
    url = f"{BASE}/{copy.label}"
    attachment = client.get(url).json()["attachments"][0]
    query = {"part": attachment["path"]}
    endpoint = f"{url}/1/preview"
    response = client.get(endpoint, query)
    assert response["Content-Type"] == "application/pdf"
    assert response.content.startswith(b"%PDF-")
    child = FamilyLink.objects.get(
        parent_version__evidence_item__label=original.label, locator=attachment["path"],
    ).child_item
    UseGrant.objects.filter(proceeding__code="C1", acquisition__evidence_item=child).update(
        status=UseGrant.Status.REVOKED,
    )
    assert client.get(endpoint, query).status_code == 404

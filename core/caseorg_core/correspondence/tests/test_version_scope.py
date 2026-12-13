"""Reading another version of an item must not reveal the earlier mail or attachment."""

from email.message import EmailMessage
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.documents import scope
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import FamilyLink, UseGrant
from caseorg_core.search.service import search

from .test_mail import ingest, message

pytestmark = pytest.mark.django_db
MAIL = "/api/proceedings/C1/correspondence"


def _keep_another_version(user, version):
    case = Proceeding.objects.get(code="C1")
    item = version.evidence_item
    other = import_file(user=user, stream=BytesIO(b"Date,Amount\n2026-05-15,15.25\n"),
                        filename="other.csv", proceeding=case, request_id=uuid4().hex,
                        attach_to=item, synthetic=True, area=item.area)
    original = UseGrant.objects.filter(proceeding=case, acquisition__evidence_item=item,
                                       acquisition__blob=version.blob)
    assert original.update(status=UseGrant.Status.REVOKED) == 1
    assert list(scope.visible_versions(case, item)) == [other.version]
    return case


def test_attachment_details_counts_and_search_require_the_linked_version(user, client):
    mail = EmailMessage()
    mail["From"] = "sender@example.invalid"
    mail["Subject"] = "Monthly report"
    mail.set_content("Report attached.")
    mail.add_attachment(b"Date,Amount\n2026-05-01,48.25\n", maintype="text", subtype="csv",
                        filename="StatementUnlisted.csv")
    label = ingest(user, mail.as_bytes()).label
    msg = message(label)
    link = FamilyLink.objects.get(parent_version=msg.native_version)
    detail = f"{MAIL}/{label}"
    assert client.get(MAIL, {"q": "StatementUnlisted"}).json()["count"] == 1
    assert client.get(detail).json()["attachments"][0]["sha256"] == link.child_version.blob.sha256
    case = _keep_another_version(user, link.child_version)

    response = client.get(detail)
    assert response.status_code == 200 and response.json()["attachments"] == []
    assert b"StatementUnlisted" not in response.content
    assert link.child_version.blob.sha256.encode() not in response.content
    assert client.get(f"{detail}/parts/{link.locator}").status_code == 404
    assert client.get(f"{detail}/family").json()["children"] == []
    assert client.get(f"{detail}/conversation").json()["messages"][0]["attachment_count"] == 0
    assert client.get(MAIL).json()["results"][0]["attachment_count"] == 0
    assert client.get(MAIL, {"q": "has:attachment"}).json()["count"] == 0
    assert client.get(MAIL, {"q": "-has:attachment"}).json()["count"] == 1
    assert client.get(MAIL, {"q": "StatementUnlisted"}).json()["count"] == 0
    assert not search(user, case, "StatementUnlisted", kinds=["correspondence"])["results"]


def test_list_search_and_thread_require_the_native_message_version(user, client):
    parent = ingest(user, fixtures.email_a()).label
    reply = ingest(user, fixtures.email_b()).label
    thread = f"{MAIL}/{reply}/conversation"
    assert len(client.get(thread).json()["messages"]) == 2
    case = _keep_another_version(user, message(parent).native_version)
    assert client.get(f"{MAIL}/{parent}").status_code == 404
    listing = client.get(MAIL).json()
    assert listing["count"] == 1 and listing["results"][0]["label"] == reply
    assert listing["results"][0]["thread_count"] == 1
    assert [m["label"] for m in client.get(thread).json()["messages"]] == [reply]
    hits = search(user, case, "subject:Renovation", kinds=["correspondence"])["results"]
    assert all(hit["label"] != parent for hit in hits)


def test_matching_file_links_exclude_a_restricted_version_of_another_item(user, client):
    data = fixtures.invoice_pdf(7)
    one = ingest(user, fixtures.with_attachment("First", "<one@example.invalid>", data, "invoice.pdf"))
    two = ingest(user, fixtures.with_attachment("Second", "<two@example.invalid>", data, "invoice.pdf"))
    link = FamilyLink.objects.get(parent_version=message(two.label).native_version)

    def matches():
        return client.get(f"{MAIL}/{one.label}/family").json()["children"][0]["same_bytes_as"]

    assert matches() == [link.child_item.label]
    _keep_another_version(user, link.child_version)
    assert matches() == []


def test_embedded_message_only_names_a_visible_parent_version(user, client):
    outer = ingest(user, fixtures.email_d())
    parent = message(outer.label).native_version
    inner = FamilyLink.objects.get(parent_version=parent, role=FamilyLink.Role.EMBEDDED_MESSAGE)
    url = f"{MAIL}/{inner.child_item.label}/family"
    assert client.get(url).json()["parents"][0]["label"] == outer.label
    _keep_another_version(user, parent)
    response = client.get(url)
    assert response.status_code == 200 and response.json()["parents"] == []


def test_a_second_permitted_acquisition_of_the_same_bytes_remains_readable(user, client):
    data = fixtures.email_a()
    first = ingest(user, data)
    version = message(first.label).native_version
    ingest(user, data, code="C2", attach_to=version.evidence_item)
    attachment = FamilyLink.objects.get(parent_version=version, role=FamilyLink.Role.ATTACHMENT)
    UseGrant.objects.filter(acquisition=attachment.child_acquisition).update(status=UseGrant.Status.REVOKED)
    kept = client.get(f"{MAIL}/{first.label}").json()["attachments"]
    assert [(part["role"], part["filename"]) for part in kept] == [("inline", "site-photo.png")]
    assert client.get(f"{MAIL}/{first.label}/parts/{attachment.locator}").status_code == 404
    second = MAIL.replace("/C1/", "/C2/")
    assert client.get(second, {"q": "has:attachment"}).json()["count"] == 1
    part = client.get(f"{second}/{first.label}/parts/{attachment.locator}")
    assert part.status_code == 200
    assert sha256(b"".join(part.streaming_content)).hexdigest() == attachment.child_version.blob.sha256

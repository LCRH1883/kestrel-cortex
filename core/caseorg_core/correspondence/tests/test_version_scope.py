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
    second_item = ingest(user, data, code="C2")
    attachment = FamilyLink.objects.get(parent_version=version, role=FamilyLink.Role.ATTACHMENT)
    UseGrant.objects.filter(acquisition=attachment.child_acquisition).update(status=UseGrant.Status.REVOKED)
    kept = client.get(f"{MAIL}/{first.label}").json()["attachments"]
    assert [(part["role"], part["filename"]) for part in kept] == [("inline", "site-photo.png")]
    assert client.get(f"{MAIL}/{first.label}/parts/{attachment.locator}").status_code == 404
    second = MAIL.replace("/C1/", "/C2/")
    assert client.get(second, {"q": "has:attachment"}).json()["count"] == 1
    part = client.get(f"{second}/{second_item.label}/parts/{attachment.locator}")
    assert part.status_code == 200
    assert sha256(b"".join(part.streaming_content)).hexdigest() == attachment.child_version.blob.sha256


@pytest.mark.parametrize("name", ["20260721 Ltr to Recipient.pdf", "Letter.pdf", "cover_letter_01.PDF"])
def test_attached_letter_keeps_email_and_requires_linked_version(user, client, name):
    label = ingest(user, fixtures.with_attachment("Update", "<note@example.invalid>", fixtures.invoice_pdf(1), name)).label
    link = FamilyLink.objects.get(parent_version=message(label).native_version)
    params = {"attached_letters": "1", "type": "letter"}
    page = client.get(MAIL, params).json()
    linked = client.get(MAIL, {"label": label, "limit": 1, "attached_letters": "1"}).json()["results"][0]
    assert linked["label"] == label
    assert linked["attached_letters"] == page["results"][0]["attached_letters"]
    assert client.get(MAIL, {"label": "MSG-999999"}).json()["results"] == []
    assert page["filter_type"] == "letter"
    assert page["results"][0]["label"] == label
    assert page["results"][0]["attached_letters"] == [{
        "filename": name, "label": link.child_item.label, "version": link.child_version.number,
        "path": link.locator, "kind": "pdf",
    }]
    assert client.get(f"{MAIL}/{label}").json()["attachments"][0]["label"] == link.child_item.label
    _keep_another_version(user, link.child_version)
    assert client.get(MAIL, params).json()["count"] == 0
    assert name.encode() not in client.get(MAIL, {"attached_letters": "1"}).content


def test_unrelated_pdf_stays_in_email(user, client):
    ingest(user, fixtures.with_attachment("Letter", "<invoice@example.invalid>", fixtures.invoice_pdf(1), "newsletter.pdf"))
    assert client.get(MAIL, {"attached_letters": "1", "q": "type:letter"}).json()["count"] == 0


@pytest.mark.parametrize("name, automatic", [("scan.pdf", False), ("Letter.pdf", True)])
def test_manual_letter_choice_overrides_filename_and_respects_scope(user, client, name, automatic):
    label = ingest(user, fixtures.with_attachment("Scan", "<scan@example.invalid>", fixtures.invoice_pdf(2), name)).label
    link = FamilyLink.objects.get(parent_version=message(label).native_version)
    detail = f"{MAIL}/{label}"
    url = f"{detail}/parts/{link.locator}/letter"
    query = {"attached_letters": "1", "type": "letter"}
    original = client.get(detail).json()["attachments"][0]
    assert original["is_letter"] is automatic
    assert client.patch(url, {"is_letter": "false"}, format="json").status_code == 400
    for choice in [True, False, True]:
        assert client.patch(url, {"is_letter": choice}, format="json").status_code == 200
        assert client.get(detail).json()["attachments"][0] == {**original, "is_letter": choice}
        page = client.get(MAIL, query).json()
        assert page["count"] == int(choice)
        if choice:
            assert page["results"][0]["attached_letters"][0]["label"] == original["label"]
    _keep_another_version(user, link.child_version)
    assert client.patch(url, {"is_letter": False}, format="json").status_code == 404
    assert client.get(MAIL, query).json()["count"] == 0


def test_same_name_letter_choices_are_separate_by_part_and_case(user, client):
    mail = EmailMessage()
    mail["From"] = "sender@example.invalid"
    mail["Subject"] = "Two scans"
    mail.set_content("See attachments.")
    for number in (1, 2):
        mail.add_attachment(fixtures.invoice_pdf(number), maintype="application", subtype="pdf", filename="scan.pdf")
    data = mail.as_bytes()
    label = ingest(user, data).label
    ingest(user, data, code="C2")
    second = MAIL.replace("/C1/", "/C2/")
    detail = f"{MAIL}/{label}"
    first, last = client.get(detail).json()["attachments"]
    assert first["filename"] == last["filename"]
    assert first["path"] != last["path"]
    url = f"{detail}/parts/{last['path']}/letter"
    assert client.patch(url, {"is_letter": True}, format="json").status_code == 200
    query = {"type": "letter", "attached_letters": "1"}
    assert client.get(second, query).json()["count"] == 0
    assert [p["is_letter"] for p in client.get(detail).json()["attachments"]] == [False, True]
    result = client.get(MAIL, query).json()["results"][0]
    assert result["label"] == label
    assert [p["path"] for p in result["attached_letters"]] == [last["path"]]
    assert client.get(MAIL, {**query, "q": last["label"]}).json()["count"] == 1
    assert client.get(MAIL, {**query, "q": first["label"]}).json()["count"] == 0
    assert client.patch(url, {"is_letter": False}, format="json").status_code == 200
    assert client.get(MAIL, query).json()["count"] == 0
    assert len(client.get(detail).json()["attachments"]) == 2

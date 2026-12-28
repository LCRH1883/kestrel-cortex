from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import api_evidence_emails, fixtures
from caseorg_core.correspondence.services.ingest import MailOptions, process_email
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import EvidenceItem, FamilyLink, UseGrant

from .test_numbers import ingest

pytestmark = pytest.mark.django_db
BASE = "/api/proceedings/C1/evidence-emails"


def test_direct_and_converted_email_only(user, client):
    original = ingest(user, fixtures.email_a(), in_evidence=True)
    copy = EvidenceItem.objects.get(copied_from__label=original.label)
    direct = import_file(user=user, stream=BytesIO(fixtures.email_b()), filename="reply.eml",
                         proceeding=Proceeding.objects.get(code="C1"), request_id=uuid4().hex, synthetic=True)
    rows = client.get(BASE).json()["results"]
    assert [row["label"] for row in rows] == [direct.version.evidence_item.label, copy.label]
    assert rows[0]["source_label"] is None and rows[0]["subject"].startswith("Re:")
    assert rows[1]["source_label"] == original.label and rows[1]["attachment_count"] == 1
    # The sender's own clock, never converted, for both a direct email and a correspondence copy.
    assert [row["sent_at_reported"] for row in rows] == ["2024-05-06T09:12:00-07:00", "2024-05-03T16:05:00-07:00"]
    assert rows[1]["sent_at_raw"] == "Fri, 03 May 2024 16:05:00 -0700"
    detail = client.get(f"{BASE}/{copy.label}").json()
    assert detail["from"] and detail["to"] and "Dear Jordan" in detail["body_text"]
    assert len(detail["attachments"]) == 1 and detail["attachments"][0]["label"] is None
    assert client.get(f"{BASE}/{original.label}").status_code == 404
    assert client.get(f"/api/proceedings/C2/evidence-emails/{copy.label}").status_code == 404


def test_copy_and_original_require_independent_grants(user, client):
    original = ingest(user, fixtures.email_a(), in_evidence=True)
    copy = EvidenceItem.objects.get(copied_from__label=original.label)
    grants = UseGrant.objects.filter(proceeding__code="C1")
    grants.filter(acquisition__evidence_item__label=original.label).update(status=UseGrant.Status.REVOKED)
    detail = client.get(f"{BASE}/{copy.label}").json()
    assert detail["source_label"] is None and detail["attachments"] == []
    assert "Dear Jordan" in detail["body_text"]
    grants.filter(acquisition__evidence_item=copy).update(status=UseGrant.Status.REVOKED)
    assert client.get(f"{BASE}/{copy.label}").status_code == 404
    assert client.get(BASE).json()["count"] == 0


def test_legacy_derivative_keeps_its_permitted_native_attachment(user, client):
    original = ingest(user, fixtures.email_a())
    case = Proceeding.objects.get(code="C1")
    independent = import_file(user=user, stream=BytesIO(fixtures.email_a()), filename="message.eml",
                              proceeding=case, request_id=uuid4().hex, synthetic=True)
    process_email(user=user, acquisition=independent.acquisition, version=independent.version,
                  options=MailOptions(proceeding=case))
    child = FamilyLink.objects.get(parent_version=independent.version, role=FamilyLink.Role.ATTACHMENT)
    copy = independent.version.evidence_item
    copy.copied_from = EvidenceItem.objects.get(label=original.label)
    copy.copied_from_version = 1
    copy.save(update_fields=["copied_from", "copied_from_version"])

    url = f"{BASE}/{copy.label}"
    detail = client.get(url).json()
    assert detail["attachment_count"] == 1
    assert detail["attachments"][0]["label"] == child.child_item.label
    assert client.get(BASE, {"q": "consultant-review.pdf"}).json()["count"] == 1

    grants = UseGrant.objects.filter(proceeding=case)
    grants.filter(acquisition__evidence_item=copy.copied_from).update(status=UseGrant.Status.REVOKED)
    detail = client.get(url).json()
    assert detail["source_label"] is None
    assert detail["attachments"][0]["label"] == child.child_item.label
    assert client.get(BASE).json()["results"][0]["attachment_count"] == 1

    grants.filter(acquisition__evidence_item=child.child_item).update(status=UseGrant.Status.REVOKED)
    assert client.get(url).json()["attachments"] == []
    assert client.get(BASE, {"q": "consultant-review.pdf"}).json()["count"] == 0


def test_direct_email_keeps_embedded_names_but_does_not_infer_original(user, client):
    case = Proceeding.objects.get(code="C1")
    direct = import_file(user=user, stream=BytesIO(fixtures.email_a()), filename="message.eml",
                         proceeding=case, request_id=uuid4().hex, synthetic=True)
    item = direct.version.evidence_item
    detail = client.get(f"{BASE}/{item.label}").json()
    assert detail["source_label"] is None
    assert detail["attachment_count"] == 1 and detail["attachments"][0]["label"] is None
    import_file(user=user, stream=BytesIO(b"a,b,c\n1,2,3\n"), filename="version.csv", proceeding=case,
                request_id=uuid4().hex, synthetic=True, attach_to=item)
    assert client.get(f"{BASE}/{item.label}").status_code == 404
    assert client.get(BASE).json()["count"] == 0


def test_attachment_copy_link_requires_visible_evidence(user, client):
    original = ingest(user, fixtures.email_a(), in_evidence=True)
    grouped = client.patch(f"/api/proceedings/C1/correspondence/{original.label}/evidence-status",
                           {"in_evidence": True, "include_attachments": True}, format="json").json()
    url = f"{BASE}/{grouped['evidence_label']}"
    attachment = client.get(url).json()["attachments"][0]["label"]
    assert attachment in {a["evidence_label"] for a in grouped["attachments"]}
    UseGrant.objects.filter(proceeding__code="C1", acquisition__evidence_item__label=attachment).update(
        status=UseGrant.Status.REVOKED,
    )
    assert client.get(url).json()["attachments"][0]["label"] is None


def test_encrypted_email_keeps_its_status(user, client):
    direct = import_file(user=user, stream=BytesIO(fixtures.encrypted()), filename="sealed.eml",
                         proceeding=Proceeding.objects.get(code="C1"), request_id=uuid4().hex, synthetic=True)
    detail = client.get(f"{BASE}/{direct.version.evidence_item.label}").json()
    assert detail["parse_status"] == "blocked"
    assert detail["body_text"] == ""


def test_separate_message_parts_do_not_join_words(user, client):
    raw = (b"From: sender@example.org\r\nSubject: Two parts\r\nMIME-Version: 1.0\r\n"
           b'Content-Type: multipart/mixed; boundary="part"\r\n\r\n'
           b"--part\r\nContent-Type: text/plain\r\n\r\nFirst\r\n"
           b"--part\r\nContent-Type: text/plain\r\n\r\nSecond\r\n--part--\r\n")
    direct = import_file(user=user, stream=BytesIO(raw), filename="parts.eml",
                         proceeding=Proceeding.objects.get(code="C1"), request_id=uuid4().hex, synthetic=True)
    detail = client.get(f"{BASE}/{direct.version.evidence_item.label}").json()
    assert detail["body_text"] == "First\n\nSecond"


def test_combined_search_and_threads_only_include_visible_evidence(user, client):
    original = ingest(user, fixtures.email_a(), in_evidence=True)
    copy = EvidenceItem.objects.get(copied_from__label=original.label)
    direct = import_file(user=user, stream=BytesIO(fixtures.email_b()), filename="reply.eml",
                         proceeding=Proceeding.objects.get(code="C1"), request_id=uuid4().hex, synthetic=True)
    reply = direct.version.evidence_item.label
    # A matching conversation in ordinary correspondence adds nothing to the evidence thread.
    ingest(user, fixtures.email_b())
    rows = client.get(BASE).json()["results"]
    assert len(rows) == 2
    assert rows[0]["thread_id"] == rows[1]["thread_id"]
    assert rows[0]["thread_count"] == rows[1]["thread_count"] == 2
    q = f"{original.label} {copy.label} JORDAN consultant-review.pdf membrane 2024-05-03"
    matches = client.get(BASE, {"q": q}).json()
    assert matches["count"] == 1
    assert matches["results"] == [rows[1]]
    with patch.object(api_evidence_emails, "_parse", wraps=api_evidence_emails._parse) as parse:
        assert client.get(f"{BASE}/{copy.label}").json()["thread_id"] == rows[0]["thread_id"]
        assert parse.call_count == 1
        assert parse.call_args.args[0].evidence_item.label == copy.label
    assert client.get(f"{BASE}/{reply}").json()["thread_id"] == rows[0]["thread_id"]
    assert client.get(BASE, {"q": "designer consultant-review.pdf"}).json()["count"] == 0
    UseGrant.objects.filter(proceeding__code="C1", acquisition__evidence_item=copy).update(
        status=UseGrant.Status.REVOKED,
    )
    assert client.get(f"{BASE}/{reply}").json()["thread_count"] == 1
    assert client.get(BASE, {"q": q}).json()["count"] == 0


def test_search_cc_local_date_and_unrelated_same_subject(user, client, settings):
    settings.TIME_ZONE = "America/Vancouver"
    case = Proceeding.objects.get(code="C1")
    for i in range(2):
        raw = (f"From: a@example.invalid\r\nCc: copy{i}@example.invalid\r\nSubject: Update\r\n"
               f"Date: Tue, 07 May 2024 02:00:00 +0000\r\nMessage-ID: <m{i}@example.invalid>\r\n\r\nHello").encode()
        import_file(user=user, stream=BytesIO(raw), filename=f"update{i}.eml",
                    proceeding=case, request_id=uuid4().hex, synthetic=True)
    result = client.get(BASE, {"q": "hello copy1@ 2024-05-06"}).json()
    assert result["count"] == 1 and result["results"][0]["thread_count"] == 1
    assert len({r["thread_id"] for r in client.get(BASE).json()["results"]}) == 2


def test_search_excludes_ungranted_original_and_hidden_attachment_names(user, client):
    original = ingest(user, fixtures.email_a(), in_evidence=True)
    grants = UseGrant.objects.filter(proceeding__code="C1")
    grants.filter(acquisition__evidence_item__area="correspondence").exclude(
        acquisition__evidence_item__label=original.label,
    ).update(status=UseGrant.Status.REVOKED)
    assert client.get(BASE, {"q": "consultant-review.pdf"}).json()["count"] == 0
    grants.filter(acquisition__evidence_item__label=original.label).update(status=UseGrant.Status.REVOKED)
    assert client.get(BASE, {"q": original.label}).json()["count"] == 0
    assert client.get(BASE, {"q": "membrane"}).json()["count"] == 1

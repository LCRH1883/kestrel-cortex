"""Outlook .msg adapter, exercised with synthetic .msg files built by tests/msg_builder.py."""

import hashlib
from datetime import datetime, timezone

import pytest

from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import EmailMessage, SourceMessageOccurrence
from caseorg_core.correspondence.msg_builder import Att, Msg, build
from caseorg_core.correspondence.tests.test_mail import ingest, message
from caseorg_core.documents.models import DocumentVersion, FamilyLink
from caseorg_core.extraction.models import SourceBlock

PDF = fixtures.consultant_pdf()


def outlook_message(**extra) -> bytes:
    inner = Msg(subject="Inner Outlook note", body="Inner note body.\n", sender_name="Inner Sender",
                sender_email="inner@example.invalid", attachments=[Att(filename="inner.pdf", data=fixtures.invoice_pdf(9),
                                                                       mime="application/pdf")])
    base = dict(
        subject="Outlook: drainage detail",
        body="Please see the drainage detail.\n\nOn Mon, May 6, 2024 Jordan Lee wrote:\n> Can you send the detail?\n",
        html=b'<html><body><p>Please see the <b>drainage</b> detail.</p><img src="cid:detail-png">'
             b'<img src="https://tracker.example.invalid/o.gif"></body></html>',
        message_id="<outlook-1@harbour-envelope.example.invalid>",
        in_reply_to=fixtures.ID_B,
        sender_name="Envelope Consultant", sender_email="consultant@harbour-envelope.example.invalid",
        to=[("Jordan Lee", "jordan.lee@example.invalid")], cc=[("Northgate Approvals", "approvals@northgate.example.invalid")],
        sent=datetime(2024, 5, 8, 18, 0, tzinfo=timezone.utc),
        attachments=[
            Att(filename="drainage-detail.pdf", data=PDF, mime="application/pdf"),
            Att(filename="detail.png", data=fixtures.png("detail"), mime="image/png", content_id="detail-png", hidden=True),
            Att(filename="Inner Outlook note", embedded=inner),
        ],
    )
    base.update(extra)
    return build(Msg(**base))


@pytest.mark.django_db
def test_msg_native_kept_and_parsed_into_shared_structures(user):
    data = outlook_message()
    out = ingest(user, data, name="drainage.msg")
    msg = message(out.label)
    version = msg.native_version
    assert version.kind == DocumentVersion.Kind.EMAIL
    assert version.blob.media_type == "application/vnd.ms-outlook"
    assert version.blob.sha256 == hashlib.sha256(data).hexdigest()
    assert version.blob.path.read_bytes() == data
    assert msg.parse_status == "parsed"
    assert "NoTransportHeaders" in {d["defect"] for d in msg.defects}  # recorded honestly
    assert msg.parser_version.startswith("msg-v1/extract-msg")
    assert msg.message_id == "outlook-1@harbour-envelope.example.invalid"
    corr = msg.correspondence
    assert corr.subject == "Outlook: drainage detail"
    assert corr.sent_at == datetime(2024, 5, 8, 18, 0, tzinfo=timezone.utc)
    assert corr.tz_offset_minutes is None  # MAPI times carry no sender offset; none is invented
    roles = {(p.role, p.address) for p in corr.participants.all()}
    assert ("from", "consultant@harbour-envelope.example.invalid") in roles
    assert ("cc", "approvals@northgate.example.invalid") in roles

    links = {link.filename: link for link in FamilyLink.objects.filter(parent_version=version)}
    assert links["drainage-detail.pdf"].child_version.blob.path.read_bytes() == PDF
    assert links["detail.png"].role == FamilyLink.Role.INLINE
    embedded = links["Inner Outlook note.msg"]
    assert embedded.role == FamilyLink.Role.EMBEDDED_MESSAGE
    inner = EmailMessage.objects.get(correspondence__evidence_item=embedded.child_item)
    assert inner.correspondence.subject == "Inner Outlook note"
    occ = SourceMessageOccurrence.objects.get(acquisition=embedded.child_acquisition)
    assert occ.derivation == SourceMessageOccurrence.Derivation.RECONSTRUCTED and not occ.native
    assert [link.filename for link in FamilyLink.objects.filter(parent_version=inner.native_version)] == ["inner.pdf"]

    blocks = {b.geometry["segment"]: b.text for b in SourceBlock.objects.filter(run__version=version)}
    assert "drainage detail" in blocks["body"] and blocks["quote"].startswith("On Mon, May 6")


@pytest.mark.django_db
def test_msg_threads_with_eml_and_renders_safely(user, client):
    b = ingest(user, fixtures.email_b())
    out = ingest(user, outlook_message(), name="drainage.msg")
    link = message(out.label).links_out.get(basis="header")
    assert link.target == message(b.label)

    resp = client.get(f"/api/proceedings/C1/correspondence/{out.label}/html")
    body = resp.content.decode()
    assert "tracker.example.invalid" not in body and "[external image omitted]" in body
    png_path = message(out.label).parts.get(role="inline").path
    assert f"/correspondence/{out.label}/parts/{png_path}?t=" in body


@pytest.mark.django_db
def test_msg_transport_headers_supply_date_offset_and_references(user):
    headers = (
        "From: Envelope Consultant <consultant@harbour-envelope.example.invalid>\r\n"
        "To: Jordan Lee <jordan.lee@example.invalid>\r\n"
        "Subject: Outlook: drainage detail\r\n"
        "Date: Thu, 09 May 2024 08:00:00 +0900\r\n"
        f"Message-ID: <outlook-1@harbour-envelope.example.invalid>\r\n"
        f"References: {fixtures.ID_A} {fixtures.ID_B}\r\n\r\n"
    )
    out = ingest(user, outlook_message(headers=headers), name="with-headers.msg")
    msg = message(out.label)
    assert "NoTransportHeaders" not in {d["defect"] for d in msg.defects}
    assert msg.raw_header_block.startswith("From: Envelope Consultant")
    assert msg.correspondence.sent_at_raw == "Thu, 09 May 2024 08:00:00 +0900"
    assert msg.correspondence.tz_offset_minutes == 540
    assert msg.references == [fixtures.ID_A.strip("<>"), fixtures.ID_B.strip("<>")]


@pytest.mark.django_db
def test_rtf_only_msg_bodies(user):
    encapsulated = (b"{\\rtf1\\ansi\\ansicpg1252\\fromtext \\deff0{\\fonttbl{\\f0 Arial;}}\\f0 "
                    b"Encapsulated plain body about the sill.\\par}")
    out = ingest(user, build(Msg(subject="RTF wrapped text", rtf=encapsulated)), name="rtf-text.msg")
    msg = message(out.label)
    assert msg.parse_status == "parsed"
    text = " ".join(SourceBlock.objects.filter(run__version=msg.native_version).values_list("search_text", flat=True))
    assert "encapsulated plain body about the sill" in text
    assert msg.parts.get(path="1.1").note.startswith("Plain text de-encapsulated from the RTF")
    assert not msg.parts.filter(role="body_html").exists()  # no invented HTML body

    native_rtf = b"{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Arial;}}\\f0 Native RTF only.\\par}"
    out = ingest(user, build(Msg(subject="RTF only", rtf=native_rtf)), name="rtf-only.msg")
    msg = message(out.label)
    assert msg.parse_status == "partial"
    assert "RtfBodyNotRendered" in {d["defect"] for d in msg.defects}
    assert msg.parts.get(path="1.3").content_type == "application/rtf"


@pytest.mark.django_db
def test_damaged_msg_is_stored_with_a_failure_status(user):
    data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600
    out = ingest(user, data, name="damaged.msg")
    msg = message(out.label)
    assert msg.native_version.blob.path.read_bytes() == data
    assert msg.parse_status == "failed"
    assert "could not be opened" in msg.parse_message

"""Native email import and review, with synthetic fixtures only."""

import hashlib
import io
import uuid
from datetime import datetime, timezone

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import (
    ConversationLink,
    Correspondence,
    EmailMessage,
    MimePart,
    SourceMessageOccurrence,
)
from caseorg_core.correspondence.parsers import eml
from caseorg_core.correspondence.services import render
from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, FamilyLink, UseGrant
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

def ingest_shared(user, data, item, code, **kw):
    """Another received copy of ``item`` that only case ``code`` may use: how cases shared mail before evidence was
    per case. Such records still exist, though a new copy can no longer be added this way."""
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.documents.models import Acquisition, CaseEvidence, EvidenceItem, UseGrant

    before = set(Acquisition.objects.values_list("pk", flat=True))
    row = ingest(user, data, attach_to=item, code=item.proceeding.code, **kw)
    added = Acquisition.objects.exclude(pk__in=before)
    case = Proceeding.objects.get(code=code)
    UseGrant.objects.filter(acquisition__in=added).update(proceeding=case)
    for shared in EvidenceItem.objects.filter(acquisitions__in=added).distinct():
        CaseEvidence.objects.get_or_create(proceeding=case, evidence_item=shared)
    return row


def ingest(user, data: bytes, code: str | None = "C1", name="message.eml", rid=None, attach_to=None, **opts):
    proceeding = Proceeding.objects.get(code=code) if code else None
    return import_mail_file(user=user, stream=io.BytesIO(data), filename=name, request_id=rid or uuid.uuid4().hex,
                            options=MailOptions(proceeding=proceeding, **opts), attach_to=attach_to)


def message(label: str) -> EmailMessage:
    return EmailMessage.objects.get(correspondence__evidence_item__label=label)


def child_bytes(msg: EmailMessage, path: str) -> bytes:
    link = FamilyLink.objects.get(parent_version=msg.native_version, locator=path)
    return link.child_version.blob.path.read_bytes()


# ---------------------------------------------------------------- storage and MIME


@pytest.mark.django_db
def test_raw_digest_preserved_and_bodies_and_children_decoded(user):
    data = fixtures.email_a()
    out = ingest(user, data)
    msg = message(out.label)
    assert msg.native_version.blob.sha256 == hashlib.sha256(data).hexdigest()
    assert msg.native_version.blob.path.read_bytes() == data
    assert msg.native_version.kind == DocumentVersion.Kind.EMAIL
    assert msg.parse_status == "parsed"

    roles = {p.path: p.role for p in msg.parts.all()}
    assert roles["1.1"] == "body_text" and roles["1.2"] == "other"  # multipart/related holds html + image
    assert "body_html" in roles.values() and "inline" in roles.values() and "attachment" in roles.values()
    pdf_part = msg.parts.get(filename="consultant-review.pdf")
    assert child_bytes(msg, pdf_part.path) == fixtures.consultant_pdf()
    png_part = msg.parts.get(role="inline")
    assert child_bytes(msg, png_part.path) == fixtures.png()
    assert png_part.content_id == "<site-photo@northgate.example.invalid>"
    # Children are ordinary evidence with their own acquisition and grant in the same proceeding.
    child = FamilyLink.objects.get(parent_version=msg.native_version, locator=pdf_part.path)
    assert child.child_acquisition.grants.get().proceeding.code == "C1"
    assert child.child_version.kind == DocumentVersion.Kind.PDF
    # Headers kept in order with repeats, raw block kept.
    assert [h[0] for h in msg.headers][:3] == ["From", "To", "Subject"]
    assert msg.raw_header_block.startswith("From: Northgate Approvals")
    occ = SourceMessageOccurrence.objects.get(acquisition__evidence_item__label=out.label)
    assert occ.native and occ.retrieval_method == "file_import"


@pytest.mark.django_db
def test_duplicate_filenames_nested_message_and_missing_message_id(user):
    out = ingest(user, fixtures.email_d())
    msg = message(out.label)
    assert msg.message_id_raw is None and msg.message_id == ""
    links = list(FamilyLink.objects.filter(parent_version=msg.native_version).order_by("occurrence"))
    invoices = [link for link in links if link.filename == "invoice.pdf"]
    assert len(invoices) == 2
    assert len({link.locator for link in invoices}) == 2
    assert len({link.occurrence for link in invoices}) == 2
    assert len({link.child_item_id for link in invoices}) == 2
    assert child_bytes(msg, invoices[0].locator) == fixtures.invoice_pdf(1)
    assert child_bytes(msg, invoices[1].locator) == fixtures.invoice_pdf(2)

    nested_link = next(link for link in links if link.role == FamilyLink.Role.EMBEDDED_MESSAGE)
    inner = EmailMessage.objects.get(correspondence__evidence_item=nested_link.child_item)
    assert inner.correspondence.subject == "Invoice query"
    assert inner.message_id == "inner-invoice-query@northgate.example.invalid"
    inner_links = FamilyLink.objects.filter(parent_version=inner.native_version)
    assert [link.filename for link in inner_links] == ["invoice.pdf"]
    occ = SourceMessageOccurrence.objects.get(acquisition=nested_link.child_acquisition)
    assert not occ.native and occ.archive_locator == f"mime:{nested_link.locator}"
    assert occ.derivation == SourceMessageOccurrence.Derivation.ARCHIVE_MEMBER  # cut byte-for-byte


@pytest.mark.django_db
def test_deep_nesting_is_bounded(user):
    out = ingest(user, fixtures.deeply_nested(30))
    # The top message plus at most MAX_DEPTH levels of attached messages are parsed.
    assert EmailMessage.objects.count() <= eml.MAX_DEPTH + 1
    assert EmailMessage.objects.count() >= eml.MAX_DEPTH
    noted = MimePart.objects.filter(note__contains="levels deep")
    assert noted.exists()
    assert message(out.label).parse_status == "parsed"


@pytest.mark.django_db
def test_retry_with_same_request_id_is_idempotent(user):
    rid = uuid.uuid4().hex
    first = ingest(user, fixtures.email_d(), rid=rid)
    counts = (EvidenceItem.objects.count(), Acquisition.objects.count(), FamilyLink.objects.count(),
              EmailMessage.objects.count(), MimePart.objects.count(), SourceBlock.objects.count())
    again = ingest(user, fixtures.email_d(), rid=rid)
    assert again.replayed and again.label == first.label
    assert sorted(again.children) == sorted(first.children)
    assert counts == (EvidenceItem.objects.count(), Acquisition.objects.count(), FamilyLink.objects.count(),
                      EmailMessage.objects.count(), MimePart.objects.count(), SourceBlock.objects.count())


@pytest.mark.django_db
def test_same_attachment_in_two_messages_shares_blob_not_provenance(user):
    pdf = fixtures.invoice_pdf(7)
    one = ingest(user, fixtures.with_attachment("First", "<one@example.invalid>", pdf, "invoice-7.pdf"))
    same_case = ingest(user, fixtures.with_attachment("Second", "<two-c1@example.invalid>", pdf, "invoice-7.pdf"))
    two = ingest(user, fixtures.with_attachment("Third", "<two@example.invalid>", pdf, "invoice-7.pdf"), code="C2")
    sha = hashlib.sha256(pdf).hexdigest()
    # Deduplicated within each case's vault, isolated across cases (1 blob in C1 + 1 blob in C2).
    assert Blob.objects.filter(sha256=sha, proceeding__code="C1").count() == 1
    assert Blob.objects.filter(sha256=sha, proceeding__code="C2").count() == 1
    assert Blob.objects.filter(sha256=sha).count() == 2
    links = FamilyLink.objects.filter(child_version__blob__sha256=sha)
    assert links.count() == 3
    assert {link.parent_version.evidence_item.label for link in links} == {one.label, same_case.label, two.label}
    assert len({link.child_acquisition_id for link in links}) == 3
    grants = {link.child_acquisition.grants.get().proceeding.code for link in links}
    assert grants == {"C1", "C2"}


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["report.csv", "report.ods"])
def test_disabled_spreadsheet_import_retains_original_email_attachment(user, settings, name):
    from caseorg_core.extraction.test_opendocument_layout import ledger

    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"spreadsheet-import"}
    raw = ledger() if name.endswith(".ods") else b"Date,Amount\n2025-01-12,10.25\n"
    email = fixtures.with_attachment("Synthetic", "<report@example.invalid>", raw, name)
    msg = message(ingest(user, email).label)
    link = FamilyLink.objects.get(parent_version=msg.native_version, filename=name)
    assert msg.parse_status == "parsed"
    assert link.child_version.blob.path.read_bytes() == raw
    assert link.child_version.extraction_runs.get().status == ExtractionRun.Status.UNSUPPORTED


@pytest.mark.django_db
def test_path_traversal_filename_is_stored_safely(user, isolated_vault):
    out = ingest(user, fixtures.with_attachment("Odd name", "<odd@example.invalid>", b"root:x:0:0\n",
                                                "../../etc/passwd"))
    part = message(out.label).parts.get(role="attachment")
    assert part.filename_raw == "../../etc/passwd"
    assert part.filename == "passwd"
    link = FamilyLink.objects.get(parent_version=message(out.label).native_version)
    assert link.filename == "passwd" and link.child_acquisition.original_filename == "passwd"
    stored = link.child_version.blob.path.resolve()
    assert str(stored).startswith(str(isolated_vault.resolve()))
    assert stored.read_bytes() == b"root:x:0:0\n"
    # An unrecognised attachment type is still kept (as "other"), never dropped.
    assert link.child_version.kind == DocumentVersion.Kind.OTHER


@pytest.mark.django_db
def test_malformed_mime_kept_with_visible_defects(user):
    data = fixtures.malformed()
    out = ingest(user, data)
    msg = message(out.label)
    assert msg.native_version.blob.path.read_bytes() == data
    assert msg.parse_status == "partial"
    kinds = {d["defect"] for d in msg.defects}
    assert "InvalidDateHeader" in kinds
    assert any("Boundary" in k for k in kinds)
    assert msg.correspondence.sent_at is None
    assert msg.correspondence.sent_at_raw == "someday soon"


@pytest.mark.django_db
def test_encrypted_message_kept_and_blocked(user):
    data = fixtures.encrypted()
    out = ingest(user, data)
    msg = message(out.label)
    assert msg.parse_status == "blocked"
    assert "S/MIME" in msg.parse_message
    assert msg.native_version.blob.path.read_bytes() == data


@pytest.mark.django_db
def test_date_crossing_utc_midnight_keeps_offset_and_raw(user):
    out = ingest(user, fixtures.email_e())
    corr = Correspondence.objects.get(evidence_item__label=out.label)
    assert corr.sent_at == datetime(2024, 5, 3, 23, 30, tzinfo=timezone.utc)
    assert corr.sent_at_reported == "2024-05-04T08:30:00+09:00"
    assert corr.sent_at_raw == "Sat, 04 May 2024 08:30:00 +0900"
    assert corr.tz_offset_minutes == 540
    assert corr.date_precision == "second"
    assert not corr.participants.filter(role="bcc").exists()  # never invented


# ---------------------------------------------------------------- MBOX


@pytest.mark.django_db
def test_mbox_escaped_from_line_keeps_boundaries(user):
    archive = fixtures.mbox_archive()
    out = ingest(user, archive, name="site-visit.mbox")
    assert out.kind == DocumentVersion.Kind.MAILBOX
    assert len(out.messages) == 2
    first, second = (message(label) for label in out.messages)
    assert ">From the balcony the drain outlet is blocked." in first.native_version.blob.path.read_text()
    blocks = " ".join(SourceBlock.objects.filter(run__version=first.native_version).values_list("text", flat=True))
    assert ">From the balcony" in blocks
    assert second.correspondence.subject == "Re: Site visit notes"
    # Exact archive slices (no From_ separator line), labelled archive-derived with locators.
    assert first.native_version.blob.path.read_bytes() in archive
    occs = SourceMessageOccurrence.objects.filter(derivation="archive_member").order_by("archive_locator")
    assert [o.archive_locator.split(";")[0] for o in occs] == ["mbox:index=0", "mbox:index=1"]
    assert all(not o.native for o in occs)
    assert occs[1].archive_locator.endswith(f"offset={archive.index(b'From approvals@')}")
    # The archive itself stays the parent acquisition.
    archive_item = EvidenceItem.objects.get(label=out.label)
    assert FamilyLink.objects.filter(parent_version__evidence_item=archive_item, role="archive_member").count() == 2
    assert ConversationLink.objects.get(source=second).target == first


# ---------------------------------------------------------------- threading


@pytest.mark.django_db
def test_thread_fork_and_missing_parent_placeholder(user):
    b = ingest(user, fixtures.email_b())
    c = ingest(user, fixtures.email_c())
    mb, mc = message(b.label), message(c.label)
    for m in (mb, mc):
        link = m.links_out.get(basis="header")
        assert link.target is None and link.target_reference == fixtures.ID_A.strip("<>")
    assert mb.conversation_id == mc.conversation_id

    a = ingest(user, fixtures.email_a())
    ma = message(a.label)
    for m in (mb, mc):
        assert m.links_out.get(basis="header").target == ma  # placeholder resolved
    mb.refresh_from_db()
    assert ma.conversation_id == mb.conversation_id
    # Both branches kept, with the fork's unique attachment.
    assert {link.source for link in ma.links_in.filter(type="reply")} == {mb, mc}
    assert FamilyLink.objects.filter(parent_version=mc.native_version, filename="revised-schedule.pdf").exists()
    assert not ConversationLink.objects.filter(source=ma).exists()


@pytest.mark.django_db
def test_same_message_id_different_content_kept_as_candidates(user):
    one = ingest(user, fixtures.with_attachment("Copy one", "<dup@example.invalid>", b"one", "a.txt"))
    two = ingest(user, fixtures.with_attachment("Copy two", "<dup@example.invalid>", b"two", "a.txt"))
    assert EmailMessage.objects.filter(message_id="dup@example.invalid").count() == 2
    link = ConversationLink.objects.get(type="related")
    assert {link.source.correspondence.evidence_item.label, link.target.correspondence.evidence_item.label} == {
        one.label, two.label}
    assert "different content" in link.note


@pytest.mark.django_db
def test_subject_heuristic_only_proposes(user):
    first = ingest(user, fixtures.email_e())
    reply = fixtures.email_e().replace(b"Subject: Revised", b"Subject: Re: Revised").replace(
        b"seoul-e.20240504", b"seoul-e-reply").replace(b"08:30:00 +0900", b"10:30:00 +0900")
    second = ingest(user, reply)
    link = message(second.label).links_out.get()
    assert link.basis == "heuristic" and not link.confirmed and link.confidence < 1
    assert link.target == message(first.label)
    assert message(second.label).conversation_id != message(first.label).conversation_id


# ---------------------------------------------------------------- text


@pytest.mark.django_db
def test_body_text_is_searchable_by_segment(user, client):
    out = ingest(user, fixtures.email_b())
    run = ExtractionRun.objects.get(version=message(out.label).native_version, profile="email-v1")
    assert run.status == ExtractionRun.Status.READY
    segments = {b.geometry["segment"]: b for b in run.blocks.all()}
    assert set(segments) >= {"header", "body", "quote"}
    assert "revised drawing this week" in segments["body"].search_text
    assert segments["quote"].text.startswith("On Fri, May 3, 2024")
    assert all(b.page is None for b in run.blocks.exclude(block_type="page"))
    assert run.blocks.filter(block_type="page", page=1).exists()

    hits = client.get("/api/proceedings/C1/correspondence", {"q": "Revised Drawing"}).json()["results"]
    assert [h["label"] for h in hits] == [out.label]
    assert client.get("/api/proceedings/C2/correspondence", {"q": "revised drawing"}).json()["results"] == []


# ---------------------------------------------------------------- safe rendering


@pytest.mark.django_db
def test_html_view_resolves_cid_locally_and_drops_remote_content(user, client):
    out = ingest(user, fixtures.email_a())
    resp = client.get(f"/api/proceedings/C1/correspondence/{out.label}/html")
    assert resp.status_code == 200
    assert resp["Content-Security-Policy"].startswith("default-src 'none'; img-src 'self'")
    assert "sandbox" in resp["Content-Security-Policy"]
    assert resp["X-Frame-Options"] == "SAMEORIGIN"
    body = resp.content.decode()
    assert "tracker.example.invalid" not in body
    assert "url(" not in body.split("</style>", 1)[1]
    for bad in ("<script", "<form", "<input", "onload", "javascript:", "portal.example.invalid\">", "href="):
        assert bad not in body
    assert render.OMITTED in body
    png_path = message(out.label).parts.get(role="inline").path
    src = f"/api/proceedings/C1/correspondence/{out.label}/parts/{png_path}?t="
    assert src in body

    # The sandboxed viewer has no session: the bound token alone authorizes that one part.
    url = body.split('src="', 1)[1].split('"', 1)[0].replace("&amp;", "&")
    anonymous = APIClient()
    got = anonymous.get(url)
    assert got.status_code == 200 and b"".join(got.streaming_content) == fixtures.png()
    other = url.replace(f"/parts/{png_path}?", "/parts/2?")
    assert anonymous.get(other).status_code == 403
    assert anonymous.get(url[:-3] + "xyz").status_code == 403
    assert anonymous.get(f"/api/proceedings/C1/correspondence/{out.label}/html").status_code == 403


@pytest.mark.django_db
def test_inbox_reading_pane_previews_the_stored_email_and_its_attachment(user, client):
    out = ingest(user, fixtures.email_a(), code=None, destination="correspondence")
    acquisition = Acquisition.objects.get(evidence_item__label=out.label)
    endpoint = f"/api/correspondence/inbox-messages/{acquisition.pk}"
    detail = client.get(endpoint).json()
    assert detail["subject"] == "Renovation approval: consultant review"
    assert "balcony membrane drawings" in detail["body"]
    assert detail["participants"][0]["address"]
    assert detail["has_html"]
    attachment, = detail["attachments"]
    assert (attachment["filename"], attachment["preview"]) == ("consultant-review.pdf", "pdf")
    url = f"{endpoint}/parts/{attachment['path']}"

    preview = client.get(url, HTTP_RANGE="bytes=0-3")
    assert preview.status_code == 206 and b"".join(preview.streaming_content) == b"%PDF"
    download = client.get(f"{url}?download=1")
    assert download["Content-Disposition"].startswith("attachment;")
    assert b"".join(download.streaming_content) == fixtures.consultant_pdf()
    assert APIClient().get(url).status_code in {401, 403}

    other = ingest(user, fixtures.email_b(), code=None, destination="correspondence")
    other_acq = Acquisition.objects.get(evidence_item__label=other.label)
    assert client.get(f"/api/correspondence/inbox-messages/{other_acq.pk}/parts/{attachment['path']}").status_code == 404
    inline = message(out.label).parts.get(role="inline")
    assert client.get(f"{endpoint}/parts/{inline.path}").status_code == 404

    html = client.get(f"{endpoint}/html")
    assert html.status_code == 200 and "sandbox" in html["Content-Security-Policy"]
    assert html["X-Frame-Options"] == "SAMEORIGIN"
    for unwanted in (b"tracker.example.invalid", b"<script", b"href=", b"cid:"):
        assert unwanted not in html.content
    assert not UseGrant.objects.filter(acquisition=acquisition).exists()


def test_sanitizer_removes_active_content():
    nasty = (
        "<html><head><link rel=stylesheet href='https://x.example.invalid/s.css'>"
        "<style>@import url(https://x.example.invalid/i.css)</style></head>"
        "<body onload='steal()'><script>steal()</script><iframe src='https://x.example.invalid'></iframe>"
        "<form action='https://x.example.invalid'><input name=p><button>Go</button></form>"
        "<div style='background:url(https://x.example.invalid/b.png)' onclick='x()'>a</div>"
        "<p style='color:red'>kept</p><a href='javascript:alert(1)'>js</a>"
        "<img src='http://x.example.invalid/a.png' onerror='x()'><img srcset='https://x.example.invalid/1x.png 1x'>"
        "<object data='https://x.example.invalid/o'></object><embed src='https://x.example.invalid/e'>"
        "<svg><image href='https://x.example.invalid/s.png'/></svg><table background='https://x.example.invalid/t.png'>"
        "<tr><td>cell</td></tr></table><meta http-equiv='refresh' content='0;url=https://x.example.invalid'>"
        "</body></html>"
    )
    out = render.sanitize(nasty, lambda cid: None)
    assert "x.example.invalid" not in out.replace("Link not opened", "")
    for bad in ("<script", "<iframe", "<form", "<input", "<button", "<object", "<embed", "<svg", "<meta", "<link",
                "onload", "onclick", "onerror", "url(", "@import", "srcset", "background=", "href="):
        assert bad not in out, bad
    assert '<p style="color:red">kept</p>' in out
    assert "cell" in out


# ---------------------------------------------------------------- scope


@pytest.mark.django_db
def test_other_proceeding_sees_nothing_of_a_c1_message(user, client):
    out = ingest(user, fixtures.email_a())
    msg = message(out.label)
    pdf = msg.parts.get(filename="consultant-review.pdf")
    base = f"/api/proceedings/C2/correspondence/{out.label}"
    listing = client.get("/api/proceedings/C2/correspondence")
    assert listing.json()["count"] == 0
    assert b"consultant-review" not in listing.content
    for suffix in ("", "/headers", "/family", "/conversation", "/html", f"/parts/{pdf.path}"):
        assert client.get(base + suffix).status_code == 404, suffix
    assert client.get(f"/api/proceedings/C2/evidence/{pdf.child_item.label}").status_code == 404
    # A token minted for C1 cannot be replayed against C2.
    token = render.part_token(user.id, "C1", out.label, pdf.path)
    assert APIClient().get(f"{base}/parts/{pdf.path}?t={token}").status_code == 403


@pytest.mark.django_db
def test_hidden_attachment_leaks_no_name_or_count(user, client):
    out = ingest(user, fixtures.email_a())
    msg = message(out.label)
    pdf = msg.parts.get(filename="consultant-review.pdf")
    UseGrant.objects.filter(acquisition__evidence_item=pdf.child_item).update(status=UseGrant.Status.REVOKED)

    base = f"/api/proceedings/C1/correspondence/{out.label}"
    detail = client.get(base)
    assert detail.status_code == 200
    assert b"consultant-review" not in detail.content
    assert pdf.child_item.label.encode() not in detail.content
    assert pdf.sha256.encode() not in detail.content
    assert pdf.path not in [p["path"] for p in detail.json()["parts"]]
    assert b"consultant-review" not in client.get(base + "/family").content
    row = client.get("/api/proceedings/C1/correspondence").json()["results"][0]
    assert row["attachment_count"] == 0
    assert client.get(f"{base}/parts/{pdf.path}").status_code == 404
    assert client.get("/api/proceedings/C1/correspondence", {"q": "consultant-review"}).json()["count"] == 0


@pytest.mark.django_db
def test_conversation_in_other_proceeding_shows_placeholder_not_hidden_parent(user, client):
    a = ingest(user, fixtures.email_a())
    b = ingest(user, fixtures.email_b())
    b_c2 = ingest(user, fixtures.email_b(), code="C2")
    c1 = client.get(f"/api/proceedings/C1/correspondence/{b.label}/conversation").json()
    assert {m["label"] for m in c1["messages"]} == {a.label, b.label}
    assert c1["links"][0]["target"] == a.label

    c2 = client.get(f"/api/proceedings/C2/correspondence/{b_c2.label}/conversation")
    body = c2.json()
    assert [m["label"] for m in body["messages"]] == [b_c2.label]
    assert body["links"][0]["target"] is None
    assert body["missing"][0]["reference"] == fixtures.ID_A.strip("<>")
    assert b"consultant review" not in c2.content.lower().replace(
        b"re: renovation approval: consultant review", b"")


# ---------------------------------------------------------------- HTTP import


@pytest.mark.django_db
def test_mail_files_endpoint_imports_batch_and_inbox(client):
    rid1, rid2 = uuid.uuid4().hex, uuid.uuid4().hex
    resp = client.post(
        "/api/imports/mail-files",
        {
            "files": [SimpleUploadedFile("a.eml", fixtures.email_a()), SimpleUploadedFile("e.eml", fixtures.email_e())],
            "request_ids": [rid1, rid2],
            "proceeding": "",
            "custodian": "jordan.lee@example.invalid",
        },
        format="multipart",
    )
    assert resp.status_code == 200, resp.content
    results = resp.json()["results"]
    assert [r["status"] for r in results] == ["imported", "imported"]
    assert results[0]["parse_status"] == "parsed" and len(results[0]["children"]) == 2
    # Inbox: stored and parsed, but visible in no proceeding until someone decides.
    for code in ("C1", "C2", "C3"):
        assert client.get(f"/api/proceedings/{code}/correspondence").json()["count"] == 0
    assert Correspondence.objects.get(evidence_item__label=results[1]["label"]).direction == "incoming"

    again = client.post("/api/imports/mail-files", {"files": [SimpleUploadedFile("a.eml", fixtures.email_a())],
                                                    "request_ids": [rid1], "proceeding": ""}, format="multipart")
    assert again.json()["results"][0]["status"] == "replayed"
    assert EmailMessage.objects.count() == 2


@pytest.mark.django_db
def test_seed_is_idempotent_and_removable(user):
    from caseorg_core.correspondence import seed

    first = seed.seed(user)
    count = EmailMessage.objects.count()
    seed.seed(user)
    assert EmailMessage.objects.count() == count
    assert len(first) == 8
    assert seed.remove_synthetic() == count
    assert EmailMessage.objects.count() == 0


@pytest.mark.django_db
def test_mail_imports_are_correspondence_and_evidence_copies_stay_out_of_case_mailbox(user, client):
    from caseorg_core.correspondence.separate import separate_correspondence
    from caseorg_core.extraction.jobs import run_extraction

    mail = ingest(user, fixtures.email_a())
    mailbox_url = "/api/proceedings/C1/correspondence"
    evidence_url = "/api/proceedings/C1/evidence"
    for filename, data in [
        ("evidence.eml", fixtures.email_b()),
        ("evidence.mbox", fixtures.mbox_archive()),
    ]:
        uploaded = client.post("/api/imports/mail-files", {
            "files": SimpleUploadedFile(filename, data), "destination": "evidence", "proceeding": "C1",
        }, format="multipart")
        assert uploaded.status_code == 200, uploaded.content
        result = uploaded.json()["results"][0]
        # Mail is always correspondence. Asking for evidence makes evidence copies; it never files the mail as evidence.
        for label in [result["label"], *result["messages"], *result["children"]]:
            assert EvidenceItem.objects.get(label=label).area == "correspondence"

    generic_upload = client.post("/api/imports", {
        "file": SimpleUploadedFile("general-intake.eml", fixtures.email_b()), "proceeding": "C1",
        "request_id": uuid.uuid4().hex,
    }, format="multipart")
    assert generic_upload.status_code == 201, generic_upload.content
    general_label = generic_upload.json()["label"]
    assert generic_upload.json()["area"] == "correspondence"  # an email dropped anywhere is correspondence
    general_run = EvidenceItem.objects.get(label=general_label).versions.get().extraction_runs.get()
    run_extraction(general_run.pk)
    assert EmailMessage.objects.filter(correspondence__evidence_item__label=general_label).exists()
    assert client.get(f"{mailbox_url}/{general_label}").status_code == 200

    promoted = client.patch(f"{mailbox_url}/{mail.label}/evidence-status", {"in_evidence": True}, format="json")
    copy = EvidenceItem.objects.get(label=promoted.json()["evidence_label"])
    version = copy.versions.get()
    run = ExtractionRun.objects.create(version=version, generation=1, profile="default")
    run_extraction(run.pk)
    assert EmailMessage.objects.filter(correspondence__evidence_item=copy).exists()

    assert separate_correspondence() == []
    assert client.get(f"{mailbox_url}/{copy.label}").status_code == 404
    listed = {row["label"] for row in client.get(mailbox_url).json()["results"]}
    assert mail.label in listed and general_label in listed and copy.label not in listed
    thread = {row["label"] for row in client.get(f"{mailbox_url}/{mail.label}/conversation").json()["messages"]}
    assert mail.label in thread and copy.label not in thread  # the thread is correspondence; the copy is evidence
    visible_evidence = {row["label"] for row in client.get(evidence_url).json()}
    assert copy.label in visible_evidence
    assert client.get(mailbox_url, {"q": f"subject:{message(copy.label).correspondence.subject}"}).status_code == 200
    assert copy.label not in {row["label"] for row in client.get(mailbox_url, {"q": "type:email"}).json()["results"]}

    grouped = client.patch(f"{mailbox_url}/{mail.label}/evidence-status",
                           {"in_evidence": True, "include_attachments": True}, format="json")
    assert grouped.status_code == 200, grouped.content
    assert grouped.json()["evidence_label"] == copy.label
    assert grouped.json()["attachments"]
    for attachment in grouped.json()["attachments"]:
        item = EvidenceItem.objects.get(label=attachment["evidence_label"])
        assert item.area == "" and item.copied_from.label == attachment["source_label"]
        assert item.versions.get().blob_id == item.copied_from.versions.get().blob_id


@pytest.mark.django_db
def test_email_copy_extraction_does_not_promote_attachments(user, client):
    from caseorg_core.extraction.jobs import run_extraction

    original = ingest(user, fixtures.email_d())
    assert original.children
    before = set(EvidenceItem.objects.filter(area="").values_list("label", flat=True))
    url = f"/api/proceedings/C1/correspondence/{original.label}/evidence-status"
    response = client.patch(url, {"in_evidence": True}, format="json")
    assert response.status_code == 200
    assert response.json()["attachments"] == []
    label = response.json()["evidence_label"]
    version = EvidenceItem.objects.get(label=label).versions.get()
    run = ExtractionRun.objects.create(version=version, generation=1, profile="default")
    run_extraction(run.pk)
    assert EmailMessage.objects.filter(native_version=version).exists()
    assert set(EvidenceItem.objects.filter(area="").values_list("label", flat=True)) == before | {label}
    assert all(EvidenceItem.objects.get(label=child).area == "correspondence" for child in original.children)
    detail = f"/api/proceedings/C1/evidence-emails/{label}"
    attachments = client.get(detail).json()["attachments"]
    assert attachments and all(row["label"] is None for row in attachments)
    response = client.patch(url, {"in_evidence": True, "include_attachments": True}, format="json")
    selected = {row["evidence_label"] for row in response.json()["attachments"]}
    assert selected
    assert {row["label"] for row in client.get(detail).json()["attachments"]} == selected
    again = ExtractionRun.objects.create(version=version, generation=version.extraction_runs.latest("generation").generation + 1, profile="default")
    run_extraction(again.pk)
    assert set(EvidenceItem.objects.filter(area="").values_list("label", flat=True)) == before | selected | {label}
    UseGrant.objects.filter(acquisition__evidence_item__label=original.label).update(status=UseGrant.Status.REVOKED)
    assert client.get(detail).json()["attachments"] == []


@pytest.mark.django_db
def test_refiling_repeated_email_assigns_only_that_custodians_parts(user, client):
    from caseorg_core.correspondence.services import sorting

    data = fixtures.email_d()
    first = ingest(user, data, code="C1", received_from="First mailbox")
    item = EvidenceItem.objects.get(label=first.label)
    second = ingest(user, data, code=None, attach_to=item, received_from="Second mailbox")
    assert second.label == first.label
    later = item.acquisitions.get(received_from="Second mailbox")
    response = client.post("/api/inbox/bulk", {
        "ids": [later.pk], "action": "assign", "proceedings": ["C2"],
    }, format="json")
    assert response.status_code == 200, response.content
    parts = sorting.with_parts([later])
    assert len(parts) > 3
    assert {part.received_from for part in parts} == {"Second mailbox"}
    granted = UseGrant.objects.filter(
        proceeding__code="C2", status=UseGrant.Status.APPROVED,
        acquisition__evidence_item__area="correspondence",
    ).select_related("acquisition__evidence_item__proceeding")
    assert granted.count() == len(parts)
    assert {g.acquisition.received_from for g in granted} == {"Second mailbox"}
    assert {g.acquisition.evidence_item.proceeding.code for g in granted} == {"C2"}
    assert not (set(granted.values_list("acquisition_id", flat=True)) & {part.pk for part in parts})

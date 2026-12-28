"""Header search operators, email fixed PDF reading copy, and binder family placement."""

import io

import pytest

from caseorg_legal.binders.models import Audience, Binder, BinderEdition
from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun, Rendition, SourceBlock
from caseorg_core.review.models import PrivilegeAssessment

pytestmark = pytest.mark.django_db


def _import_email(user, raw: bytes, filename: str, proceeding: Proceeding, rid: str):
    return import_mail_file(
        user=user,
        stream=io.BytesIO(raw),
        filename=filename,
        request_id=rid,
        options=MailOptions(proceeding=proceeding, custodian="alice@example.invalid", synthetic=True),
    )


def _raw_eml(*, frm: str, to: str, subject: str, date: str, body: str, mid: str) -> bytes:
    return (
        f"From: {frm}\r\n"
        f"To: {to}\r\n"
        f"Subject: {subject}\r\n"
        f"Date: {date}\r\n"
        f"Message-ID: <{mid}>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n"
        f"\r\n"
        f"{body}\r\n"
    ).encode("utf-8")


def test_header_search_operators_and_global_provider(user, client):
    c1 = Proceeding.objects.get(code="C1")
    r1 = _import_email(
        user,
        fixtures.with_attachment(
            "Revised schedule of work",
            "<gatec-op-1@example.invalid>",
            fixtures.schedule_pdf(),
            "schedule.pdf",
        ),
        "sched.eml",
        c1,
        "gatec-op-0001",
    )
    r2 = _import_email(
        user,
        _raw_eml(
            frm="Bob Builder <bob@example.invalid>",
            to="Carol Counsel <carol@example.invalid>",
            subject="Site inspection notes",
            date="Mon, 15 Jan 2024 09:00:00 +0000",
            body="Visited the balcony yesterday.",
            mid="gatec-op-2@example.invalid",
        ),
        "notes.eml",
        c1,
        "gatec-op-0002",
    )
    from django.utils import timezone

    item1 = EvidenceItem.objects.get(label=r1.label)
    PrivilegeAssessment.objects.create(
        item=item1,
        state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT],
        reviewer=user,
        reviewed_at=timezone.now(),
    )

    def labels(q: str, **extra):
        resp = client.get("/api/proceedings/C1/correspondence", {"q": q, **extra})
        assert resp.status_code == 200, resp.content
        return [r["label"] for r in resp.json()["results"]]

    assert labels("from:bob") == [r2.label]
    assert labels("to:carol") == [r2.label]
    assert labels('subject:"Revised schedule"') == [r1.label]
    assert labels("has:attachment") == [r1.label]
    assert labels("-has:attachment") == [r2.label]
    assert labels("before:2024-02-01") == [r2.label]
    assert labels("after:2024-02-01") == [r1.label]
    assert labels("privilege:claimed") == [r1.label]
    assert labels("privilege:none") == [r2.label]

    # Global search provider understands header operators too
    g = client.get("/api/proceedings/C1/search", {"q": "from:bob subject:inspection", "kinds": "correspondence"})
    assert g.status_code == 200
    hits = g.json()["results"]
    assert [h["label"] for h in hits] == [r2.label]
    assert hits[0]["url"] == f"/c/C1/correspondence/{r2.label}"

    # Revoking attachment grant hides it from has:attachment
    att_item = EvidenceItem.objects.get(label=r1.children[0])
    UseGrant.objects.filter(acquisition__evidence_item=att_item, proceeding=c1).update(status="revoked")
    assert labels("has:attachment") == []

    # C2 cannot see C1 emails through operators
    c2 = client.get("/api/proceedings/C2/correspondence", {"q": "from:bob"}).json()["results"]
    assert c2 == []


def test_email_fixed_pdf_reading_copy_and_detail(user, client):
    c1 = Proceeding.objects.get(code="C1")
    out = _import_email(
        user,
        _raw_eml(
            frm="Alice <alice@example.invalid>",
            to="Bob <bob@example.invalid>",
            subject="Fixed PDF check",
            date="Tue, 20 Feb 2024 10:00:00 +0000",
            body="First paragraph of the message.\n\nSecond paragraph with unique token gatecpdf99.",
            mid="gatec-pdf-1@example.invalid",
        ),
        "fixed.eml",
        c1,
        "gatec-pdf-0001",
    )
    item = EvidenceItem.objects.get(label=out.label)
    version = item.versions.get(number=1)
    run = version.extraction_runs.get(status=ExtractionRun.Status.READY)
    assert run.rendition is not None
    assert run.rendition.kind == Rendition.Kind.FIXED_PDF
    assert run.page_count >= 1
    assert SourceBlock.objects.filter(run=run, page=1, block_type="page", search_text="").exists()
    sec = SourceBlock.objects.filter(run=run, page__isnull=True, search_text__contains="gatecpdf99").first()
    assert sec is not None and sec.page_hint == 1

    # Reading copy file endpoint serves PDF bytes
    f = client.get(f"/api/proceedings/C1/evidence/{out.label}/versions/1/file?copy=reading")
    assert f.status_code == 200
    data = b"".join(f.streaming_content)
    assert data.startswith(b"%PDF-")

    # Detail endpoint exposes has_reading_copy, page_count, and only section blocks in text.blocks
    detail = client.get(f"/api/proceedings/C1/correspondence/{out.label}").json()
    assert detail["native"]["has_reading_copy"] is True
    assert detail["native"]["page_count"] == run.page_count
    assert all(b["segment"] != "page" for b in detail["text"]["blocks"])


def test_place_email_and_attachments_in_binder_respects_privilege(user, client):
    c1 = Proceeding.objects.get(code="C1")
    out = _import_email(
        user,
        fixtures.with_attachment(
            "Invoice packet",
            "<gatec-bind-1@example.invalid>",
            fixtures.invoice_pdf(1),
            "invoice.pdf",
        ),
        "packet.eml",
        c1,
        "gatec-bind-0001",
    )
    assert len(out.children) == 1
    att_label = out.children[0]
    att_item = EvidenceItem.objects.get(label=att_label)
    att_version = att_item.versions.get(number=1)
    # Give the attachment a READY extraction run with 2 pages (as the worker would)
    ExtractionRun.objects.create(
        version=att_version,
        generation=99,
        profile="pdf-v1",
        status=ExtractionRun.Status.READY,
        page_count=2,
    )

    priv_binder = Binder.objects.create(proceeding=c1, title="Private working", audience=Audience.PRIVATE, created_by=user)
    priv_ed = BinderEdition.objects.create(binder=priv_binder, number=1)

    resp = client.post(
        f"/api/proceedings/C1/binder-editions/{priv_ed.id}/place-family",
        {"label": out.label, "volume": 1, "tab": "A", "leaf_start": 10, "include_attachments": True, "printed_label": "10"},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert [p["label"] for p in body["placed"]] == [out.label, att_label]
    assert body["placed"][0]["leaf_start"] == 10
    assert body["placed"][1]["pages"] == 2
    assert body["skipped"] == []

    # Correspondence detail now reports binder_locations on both email and attachment
    detail = client.get(f"/api/proceedings/C1/correspondence/{out.label}").json()
    assert len(detail["binder_locations"]) >= 1
    assert len(detail["attachments"][0]["binder_locations"]) == 2

    from django.utils import timezone

    # Tag ONLY the attachment as privileged, then place into a shareable binder
    PrivilegeAssessment.objects.create(
        item=att_item,
        state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.LITIGATION],
        reviewer=user,
        reviewed_at=timezone.now(),
    )
    court_binder = Binder.objects.create(proceeding=c1, title="Court book", audience=Audience.SHAREABLE, created_by=user)
    court_ed = BinderEdition.objects.create(binder=court_binder, number=1)

    # Default refuses because the attachment is privileged
    refused = client.post(
        f"/api/proceedings/C1/binder-editions/{court_ed.id}/place-family",
        {"label": out.label, "volume": 1, "tab": "1", "leaf_start": 1, "include_attachments": True},
        format="json",
    )
    assert refused.status_code == 400
    assert att_label in refused.json()["detail"]

    # With skip_privileged=True, places the non-privileged email and skips the privileged attachment
    ok = client.post(
        f"/api/proceedings/C1/binder-editions/{court_ed.id}/place-family",
        {"label": out.label, "volume": 1, "tab": "1", "leaf_start": 1, "include_attachments": True, "skip_privileged": True},
        format="json",
    )
    assert ok.status_code == 201, ok.content
    assert [p["label"] for p in ok.json()["placed"]] == [out.label]
    assert len(ok.json()["skipped"]) == 1 and ok.json()["skipped"][0]["reason"] == "privileged"


def test_recipient_roles_and_intersecting_mail_filters(user, client):
    case = Proceeding.objects.get(code="C1")
    labels = []
    for i, role in enumerate(["To", "Cc", "Bcc"]):
        recipients = "Sam <sam@example.invalid>"
        if role != "To":
            recipients = f"Lee <lee@example.invalid>\r\n{role}: {recipients}"
        mail = _raw_eml(frm="Pat <pat@example.invalid>", to=recipients, subject="Filtered mail",
                        date=f"Sat, {14 + i} Mar 2026 13:45:00 +0000", body="Items arrived.",
                        mid=f"recipients-{i}@example.invalid")
        labels.append(_import_email(user, mail, f"recipients-{i}.eml", case, f"recipients-{i}").label)

    def results(q, **filters):
        res = client.get("/api/proceedings/C1/correspondence", {"q": q, **filters})
        assert res.status_code == 200
        return [h["label"] for h in res.json()["results"]]

    assert results("to:Sam") == labels
    assert results("cc:Sam") == labels[1:2]
    assert results("bcc:Sam") == labels[2:]
    assert results('to:Lee cc:"Sam"') == labels[1:2]
    assert results("to:Lee bcc:Sam") == labels[2:]
    assert results("after:2026-03-16 after:2026") == labels[2:]
    assert results("before:2026-03-14 before:2026") == labels[:1]
    assert results("after:2026-03-16", after="2026-03-15") == labels[2:]
    assert results("before:2026-03-14", before="2026-03-15") == labels[:1]
    for q, filters in (
        ("after:0000", {}), ("before:2025-02-29", {}), ("", {"after": "2025-02-31"}),
        ("privilege:typo", {}), ("privilege:claimed privilege:none", {}),
        ("privilege:claimed", {"privilege": "none"}), ("has:attachment -has:attachment", {}),
        ("-has:attachment", {"has_attachment": "1"}), ("type:letter", {"type": "email"}),
    ):
        response = client.get("/api/proceedings/C1/correspondence", {"q": q, **filters})
        assert response.status_code == 200 and not response.json()["results"], (q, filters)
        assert response.json().get("notice"), (q, filters)
    for query, expected in (("cc:Sam", labels[1:2]), ("bcc:Sam", labels[2:]), ("privilege:typo", [])):
        result = client.get("/api/proceedings/C1/search", {"q": query, "kinds": "correspondence"}).json()
        assert [r["label"] for r in result["results"]] == expected
        if not expected:
            assert result["notice"]

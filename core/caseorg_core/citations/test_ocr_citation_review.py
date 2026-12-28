"""Review and resolve citations after OCR or extraction generation changes (``citations.ocr_review``)."""

import io
import uuid

import pikepdf
import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.documents.models import Blob, UseGrant
from caseorg_core.extraction import fixtures, pdf_review, pdf_review_runtime
from caseorg_core.extraction.models import ExtractionRun, Rendition, SourceBlock
from caseorg_core.extraction.tests import ingest
from caseorg_core.review.models import Restriction, Tag

from . import ocr_review
from .models import Anchor, AnchorTag, SourceComment
from .services import Segment, create_region_anchor, create_text_anchor
from .testing import make_source, words_for

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-password"


@pytest.fixture
def user(monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture
def c1(user):
    return Proceeding.objects.get(code="C1")


def _anchor_text(version, user, page: int, needle: str, page_text: str, run=None) -> Anchor:
    start = page_text.index(needle)
    return create_text_anchor(
        version=version,
        segments=[Segment(page=page, start=start, end=start + len(needle))],
        user=user,
        run=run,
    )


def _add_generation(version, pages: list[tuple[str, str]], *, profile: str = "ocr-v2", rendition=None) -> ExtractionRun:
    run = ExtractionRun.objects.create(
        version=version,
        generation=version.extraction_runs.count() + 1,
        profile=profile,
        status=ExtractionRun.Status.READY,
        rendition=rendition,
        page_count=len(pages),
        ocr_pages=[i for i, (_, origin) in enumerate(pages, start=1) if origin == "ocr"],
    )
    for idx, (text, origin) in enumerate(pages, start=1):
        SourceBlock.objects.create(
            run=run,
            order=idx,
            page=idx,
            block_type="page",
            origin=origin,
            text=text,
            search_text=text.casefold(),
            words=words_for(text),
            page_width=612,
            page_height=792,
        )
    return run


def _make_rendition(version, seed: str) -> Rendition:
    digest = uuid.uuid5(uuid.NAMESPACE_DNS, seed).hex * 2
    blob = Blob.objects.create(
        sha256=digest,
        size=10,
        media_type="application/pdf",
        relative_path=f"t/{digest}",
    )
    return Rendition.objects.create(
        source_version=version,
        blob=blob,
        kind=Rendition.Kind.OCR_PDF,
        pipeline_version="test-ocr",
    )


def _review_url(code: str, label: str, number: int, anchor_id: int | None = None) -> str:
    base = f"/api/proceedings/{code}/evidence/{label}/versions/{number}/ocr-citation-review"
    return f"{base}/{anchor_id}" if anchor_id is not None else base


def test_detects_exact_match_text_changed_and_region_anchors(user, client, c1):
    p1 = "The tenant paid the deposit on March 1."
    p2 = "Invoice total: CAD 1,000.00 due immediately."
    item, version, _ = make_source(user, c1, "EV-8101", [(p1, "ocr"), (p2, "ocr")])
    gen1 = version.extraction_runs.get()

    exact = _anchor_text(version, user, 1, "paid the deposit", p1, run=gen1)
    changed = _anchor_text(version, user, 2, "CAD 1,000.00", p2, run=gen1)
    region = create_region_anchor(
        version=version,
        page=1,
        rect=[0.1, 0.1, 0.4, 0.4],
        description="Handwritten signature",
        user=user,
    )
    unused = _anchor_text(version, user, 1, "March 1", p1, run=gen1)

    tag = Tag.objects.create(name="deposit-tag")
    SourceComment.objects.create(proceeding=c1, anchor=exact, body="confirmed", created_by=user)
    AnchorTag.objects.create(proceeding=c1, anchor=exact, tag=tag, added_by=user)
    SourceComment.objects.create(proceeding=c1, anchor=changed, body="check figure", created_by=user)
    SourceComment.objects.create(proceeding=c1, anchor=region, body="verify signature", created_by=user)

    # Gen 2 has a new OCR rendition, whitespace reflow on p1, and a corrected figure + long text on p2.
    rendition2 = _make_rendition(version, "ev-8101-r2")
    p1_new = "The tenant paid\nthe deposit on March 1."
    p2_new = ("Invoice total: CAD 1,800.00 due immediately. " + ("extra OCR details " * 60)).strip()
    gen2 = _add_generation(version, [(p1_new, "ocr"), (p2_new, "ocr")], profile="ocr-v2", rendition=rendition2)

    resp = client.get(_review_url("C1", item.label, version.number))
    assert resp.status_code == 200, resp.content
    data = resp.json()
    assert data["current_run"] == {"id": gen2.id, "generation": 2, "profile": "ocr-v2"}
    assert data["pending_count"] == 3
    assert data["total_count"] == 3

    by_id = {row["anchor_id"]: row for row in data["items"]}
    assert set(by_id) == {exact.id, changed.id, region.id}
    assert unused.id not in by_id

    exact_row = by_id[exact.id]
    assert exact_row["status"] == "exact_match"
    assert exact_row["old_run"] == {"id": gen1.id, "generation": 1, "profile": "test"}
    assert exact_row["old_quote"] == "paid the deposit"
    assert exact_row["usage_counts"] == {"comments": 1, "tags": 1}
    assert exact_row["suggested_segments"] == [
        {
            "page": 1,
            "block": None,
            "start": p1_new.index("paid\nthe deposit"),
            "end": p1_new.index("paid\nthe deposit") + len("paid\nthe deposit"),
        }
    ]
    assert "paid\nthe deposit" in exact_row["new_page_text_excerpt"]
    assert exact_row["reviewed"] is False

    changed_row = by_id[changed.id]
    assert changed_row["status"] == "text_changed"
    assert changed_row["suggested_segments"] is None
    assert changed_row["old_quote"] == "CAD 1,000.00"
    assert "CAD 1,800.00" in changed_row["new_page_text_excerpt"]
    assert len(changed_row["new_page_text_excerpt"]) <= 600

    region_row = by_id[region.id]
    assert region_row["status"] == "region_or_non_text"
    assert region_row["suggested_segments"] is None
    assert region_row["old_quote"] == "Handwritten signature"
    assert region_row["old_run"] is None


def test_reanchor_auto_and_manual_moves_mutable_refs_and_preserves_old_anchor_and_frozen_binder(user, client, c1):
    p1 = "The buyer paid 100 dollars."
    p2 = "Receipt number 0042."
    item, version, acq = make_source(user, c1, "EV-8102", [(p1, "ocr"), (p2, "ocr")])
    gen1 = version.extraction_runs.get()

    exact = _anchor_text(version, user, 1, "paid 100 dollars", p1, run=gen1)
    changed = _anchor_text(version, user, 2, "0042", p2, run=gen1)
    old_exact_snapshot = (exact.run_id, exact.quote, exact.segments)

    tag = Tag.objects.create(name="payment")
    c_exact = SourceComment.objects.create(proceeding=c1, anchor=exact, body="exact ref", created_by=user)
    t_exact = AnchorTag.objects.create(proceeding=c1, anchor=exact, tag=tag, added_by=user)
    c_changed = SourceComment.objects.create(proceeding=c1, anchor=changed, body="receipt ref", created_by=user)

    evidence_use = None
    if apps.is_installed("caseorg_legal.arguments"):
        EvidenceUse = apps.get_model("arguments", "EvidenceUse")
        claim = ClaimIssue.objects.create(proceeding=c1, local_id="CL-OCR-1", title="Payment amount")
        evidence_use = EvidenceUse.objects.create(
            proceeding=c1,
            claim=claim,
            evidence_item=item,
            acquisition=acq,
            anchor=exact,
            direction="supports",
            explanation="Shows payment",
            author=user,
        )

    frozen_placement = None
    if apps.is_installed("caseorg_legal.binders"):
        Binder = apps.get_model("binders", "Binder")
        BinderEdition = apps.get_model("binders", "BinderEdition")
        BinderLeaf = apps.get_model("binders", "BinderLeaf")
        BinderPlacement = apps.get_model("binders", "BinderPlacement")
        binder = Binder.objects.create(proceeding=c1, title="Hearing Record", created_by=user)
        edition = BinderEdition.objects.create(binder=binder, number=1, status="draft")
        leaf = BinderLeaf.objects.create(edition=edition, volume=1, leaf=1, kind="source", version=version, source_page=1)
        frozen_placement = BinderPlacement.objects.create(
            edition=edition, leaf=leaf, anchor=exact, version=version, page_start=1, page_end=1
        )
        edition.status = "frozen"
        edition.frozen_at = timezone.now()
        edition.frozen_by = user
        edition.manifest = {"leaves": 1}
        edition.manifest_sha256 = "f" * 64
        edition.save()

    p1_new = "The buyer paid  100 dollars."
    p2_new = "Receipt number 0049."
    gen2 = _add_generation(version, [(p1_new, "ocr"), (p2_new, "ocr")], profile="ocr-v2")

    # Verify frozen binder count is surfaced before re-anchoring.
    listing = client.get(_review_url("C1", item.label, version.number)).json()
    exact_entry = next(r for r in listing["items"] if r["anchor_id"] == exact.id)
    if frozen_placement is not None:
        assert exact_entry["immutable_usage_counts"] == {"frozen_binders": 1}
    if evidence_use is not None:
        assert exact_entry["usage_counts"]["evidence_uses"] == 1

    # 1. Auto-matched reanchor (no segments supplied).
    resp = client.post(
        _review_url("C1", item.label, version.number, exact.id),
        {"action": "reanchor", "run_id": gen2.id},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    payload = resp.json()
    new_exact_id = payload["new_anchor_id"]
    assert new_exact_id != exact.id
    assert payload["new_anchor"]["run"]["id"] == gen2.id
    assert payload["new_anchor"]["quote"] == "paid  100 dollars"
    assert payload["moved"]["comments"] == 1
    assert payload["moved"]["tags"] == 1
    if evidence_use is not None:
        assert payload["moved"]["evidence_uses"] == 1
        evidence_use.refresh_from_db()
        assert evidence_use.anchor_id == new_exact_id

    c_exact.refresh_from_db()
    t_exact.refresh_from_db()
    assert c_exact.anchor_id == new_exact_id
    assert t_exact.anchor_id == new_exact_id

    # Old anchor is strictly immutable and untouched; frozen binder placement still points to old anchor.
    exact.refresh_from_db()
    assert (exact.run_id, exact.quote, exact.segments) == old_exact_snapshot
    if frozen_placement is not None:
        frozen_placement.refresh_from_db()
        assert frozen_placement.anchor_id == exact.id

    # Audit event recorded cleanly.
    ev = AuditEvent.objects.filter(
        action=actions.CITATION_OCR_REVIEWED,
        target_type="citations.anchor",
        target_id=str(exact.id),
    ).first()
    assert ev is not None
    assert ev.detail["anchor_id"] == exact.id
    assert ev.detail["new_anchor_id"] == new_exact_id
    assert ev.detail["old_run_id"] == gen1.id
    assert ev.detail["target_run_id"] == gen2.id
    assert ev.detail["action"] == "reanchor"

    # 2. Manually adjusted segments reanchor for text_changed.
    start = p2_new.index("0049")
    manual_resp = client.post(
        _review_url("C1", item.label, version.number, changed.id),
        {
            "action": "reanchor",
            "run_id": gen2.id,
            "segments": [{"page": 2, "block": None, "start": start, "end": start + 4}],
        },
        format="json",
    )
    assert manual_resp.status_code == 200, manual_resp.content
    new_changed_id = manual_resp.json()["new_anchor_id"]
    assert manual_resp.json()["new_anchor"]["quote"] == "0049"
    c_changed.refresh_from_db()
    assert c_changed.anchor_id == new_changed_id
    changed.refresh_from_db()
    assert changed.quote == "0042" and changed.run_id == gen1.id

    # Pending count is now 0, while include_reviewed=1 still shows the frozen-referenced old anchor as reviewed.
    after = client.get(_review_url("C1", item.label, version.number)).json()
    assert after["pending_count"] == 0
    assert after["items"] == []
    if frozen_placement is not None:
        with_reviewed = client.get(_review_url("C1", item.label, version.number) + "?include_reviewed=1").json()
        assert len(with_reviewed["items"]) == 1
        assert with_reviewed["items"][0]["anchor_id"] == exact.id
        assert with_reviewed["items"][0]["reviewed"] is True
        assert with_reviewed["items"][0]["review_decision"]["action"] == "reanchor"


def test_keep_original_clears_gen2_and_resurfaces_on_gen3(user, client, c1):
    p1 = "Signed on 5 May."
    item, version, _ = make_source(user, c1, "EV-8103", [(p1, "ocr")])
    gen1 = version.extraction_runs.get()
    anchor = _anchor_text(version, user, 1, "5 May", p1, run=gen1)
    comment = SourceComment.objects.create(proceeding=c1, anchor=anchor, body="date check", created_by=user)

    gen2 = _add_generation(version, [("Signed on 6 May.", "ocr")], profile="ocr-v2")

    resp = client.post(
        _review_url("C1", item.label, version.number, anchor.id),
        {"action": "keep_original", "run_id": gen2.id},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["action"] == "keep_original"
    assert resp.json()["new_anchor_id"] is None
    comment.refresh_from_db()
    assert comment.anchor_id == anchor.id

    # Cleared for gen 2 when include_reviewed is false; visible with include_reviewed=1.
    pending = client.get(_review_url("C1", item.label, version.number)).json()
    assert pending["pending_count"] == 0
    assert pending["items"] == []

    all_items = client.get(_review_url("C1", item.label, version.number) + "?include_reviewed=1").json()
    assert len(all_items["items"]) == 1
    assert all_items["items"][0]["reviewed"] is True
    assert all_items["items"][0]["review_decision"]["action"] == "keep_original"

    # Publishing gen 3 re-surfaces the anchor as pending for the new generation!
    gen3 = _add_generation(version, [("Signed on 8 May.", "ocr")], profile="ocr-v3")
    resurfaced = client.get(_review_url("C1", item.label, version.number)).json()
    assert resurfaced["current_run"]["id"] == gen3.id
    assert resurfaced["pending_count"] == 1
    assert [row["anchor_id"] for row in resurfaced["items"]] == [anchor.id]
    assert resurfaced["items"][0]["reviewed"] is False


def test_error_cases_stale_run_access_control_and_validation(user, client, c1):
    p1 = "Clause 7 applies."
    item, version, acq = make_source(user, c1, "EV-8104", [(p1, "ocr")])
    gen1 = version.extraction_runs.get()
    changed = _anchor_text(version, user, 1, "Clause 7", p1, run=gen1)
    region = create_region_anchor(version=version, page=1, rect=[0.1, 0.1, 0.3, 0.3], description="Seal", user=user)
    SourceComment.objects.create(proceeding=c1, anchor=changed, body="clause", created_by=user)
    SourceComment.objects.create(proceeding=c1, anchor=region, body="seal", created_by=user)

    rendition2 = _make_rendition(version, "ev-8104-r2")
    gen2 = _add_generation(version, [("Clause 9 applies.", "ocr")], profile="ocr-v2", rendition=rendition2)

    # Stale run_id -> 409.
    stale = client.post(
        _review_url("C1", item.label, version.number, changed.id),
        {"action": "keep_original", "run_id": gen1.id},
        format="json",
    )
    assert stale.status_code == 409

    # text_changed reanchor without explicit segments -> 400.
    missing_segs = client.post(
        _review_url("C1", item.label, version.number, changed.id),
        {"action": "reanchor", "run_id": gen2.id},
        format="json",
    )
    assert missing_segs.status_code == 400

    # Non-text (region) anchor cannot be reanchored -> 400.
    region_reanchor = client.post(
        _review_url("C1", item.label, version.number, region.id),
        {"action": "reanchor", "run_id": gen2.id, "segments": [{"page": 1, "start": 0, "end": 6}]},
        format="json",
    )
    assert region_reanchor.status_code == 400

    # Anchor already on current reading -> 400.
    current_anchor = _anchor_text(version, user, 1, "Clause 9", "Clause 9 applies.", run=gen2)
    already_current = client.post(
        _review_url("C1", item.label, version.number, current_anchor.id),
        {"action": "keep_original", "run_id": gen2.id},
        format="json",
    )
    assert already_current.status_code == 400

    # Sealed restriction denies UI policy -> 404 on both GET and POST.
    restriction = Restriction.objects.create(acquisition=acq, category="sealed", created_by=user)
    assert client.get(_review_url("C1", item.label, version.number)).status_code == 404
    assert client.post(
        _review_url("C1", item.label, version.number, changed.id),
        {"action": "keep_original", "run_id": gen2.id},
        format="json",
    ).status_code == 404
    restriction.delete()

    # Revoked grant -> 404 on both GET and POST.
    UseGrant.objects.filter(acquisition=acq).update(status=UseGrant.Status.REVOKED)
    assert client.get(_review_url("C1", item.label, version.number)).status_code == 404
    assert client.post(
        _review_url("C1", item.label, version.number, changed.id),
        {"action": "keep_original", "run_id": gen2.id},
        format="json",
    ).status_code == 404


def test_no_ready_reading_returns_empty_list(user, client, c1):
    item, version, _ = make_source(user, c1, "EV-8105", [("Pending", "ocr")])
    version.extraction_runs.update(status=ExtractionRun.Status.PENDING)
    resp = client.get(_review_url("C1", item.label, version.number))
    assert resp.status_code == 200
    assert resp.json()["current_run"] is None
    assert resp.json()["items"] == []
    assert resp.json()["pending_count"] == 0


def test_pdf_review_promote_and_restore_include_affected_citations(
    user, client, c1, tmp_path, monkeypatch, django_capture_on_commit_callbacks,
):
    original = fixtures.statement_pdf(pages=2)
    version = ingest(user, original, "ocr-review-count.pdf")
    run = version.extraction_runs.get()
    run.status, run.page_count = ExtractionRun.Status.READY, 2
    run.save(update_fields=["status", "page_count"])
    for page, text in enumerate(("Stored quote", "Unchanged page"), 1):
        SourceBlock.objects.create(
            run=run,
            order=page,
            page=page,
            block_type="page",
            origin=SourceBlock.Origin.EMBEDDED,
            text=text,
            search_text=text.lower(),
            words=[[0, len(text), 0.2, 0.1, 0.6, 0.15]],
            page_width=595.28,
            page_height=841.89,
        )

    old_anchor = _anchor_text(version, user, 1, "Stored quote", "Stored quote", run=run)
    SourceComment.objects.create(proceeding=c1, anchor=old_anchor, body="important", created_by=user)

    monkeypatch.setattr(pdf_review_runtime, "pack_for", lambda engine: tmp_path if engine == "ocr" else None)

    def recognize(engine, data):
        with pikepdf.open(io.BytesIO(data)) as document:
            assert len(document.pages) == 1
        return {
            "width": 595.28,
            "height": 841.89,
            "lines": [
                {
                    "text": "Corrected OCR quote",
                    "polygon": [[0.1, 0.2], [0.6, 0.21], [0.59, 0.27], [0.11, 0.26]],
                    "confidence": 0.95,
                }
            ],
        }

    monkeypatch.setattr(pdf_review_runtime, "infer", recognize)
    monkeypatch.setattr(pdf_review, "async_task", lambda name, pk, **kwargs: None)

    base = f"/api/proceedings/C1/evidence/{version.evidence_item.label}/versions/{version.number}"
    with django_capture_on_commit_callbacks(execute=True):
        submitted = client.post(f"{base}/pdf-reviews", {"engine": "ocr", "page": 1, "parent": run.pk}, format="json")
    assert submitted.status_code == 202, submitted.content
    review_id = submitted.json()["id"]
    assert pdf_review.run_preview(review_id) == "ready"

    promoted = client.post(f"{base}/pdf-reviews/{review_id}", {"confirmed": True}, format="json")
    assert promoted.status_code == 200, promoted.content
    assert promoted.json()["affected_citations"] == 1
    gen2_id = promoted.json()["run"]

    # Resolve for gen 2, then restore gen 1 as gen 3 -> affected_citations is still 1 (gen 1 != gen 3).
    resolved = client.post(
        _review_url("C1", version.evidence_item.label, version.number, old_anchor.id),
        {"action": "keep_original", "run_id": gen2_id},
        format="json",
    )
    assert resolved.status_code == 200
    assert ocr_review.pending_count(c1, version, actor=user) == 0

    restored = client.post(
        f"{base}/pdf-reviews/restore",
        {"parent": gen2_id, "prior": run.pk, "confirmed": True},
        format="json",
    )
    assert restored.status_code == 200, restored.content
    assert restored.json()["affected_citations"] == 1


def test_shared_version_reviews_are_independent_and_decisions_cannot_be_replaced(user, client, c1):
    from .testing import grant

    other = Proceeding.objects.create(code="OCR2", label="Second case", is_synthetic=True)
    original = "One shared quote and a separate citation."
    item, version, _ = make_source(user, c1, "EV-8106", [(original, "ocr")])
    grant(user, other, item, version.blob)
    shared = _anchor_text(version, user, 1, "shared quote", original)
    other_only = _anchor_text(version, user, 1, "separate citation", original)
    comment = SourceComment.objects.create(proceeding=c1, anchor=shared, body="First case", created_by=user)
    other_comment = SourceComment.objects.create(proceeding=other, anchor=shared, body="Second case", created_by=user)
    SourceComment.objects.create(proceeding=other, anchor=other_only, body="Second case only", created_by=user)
    gen2 = _add_generation(version, [(original, "ocr")])
    first_url = _review_url(c1.code, item.label, version.number)
    other_url = _review_url(other.code, item.label, version.number)

    rows = client.get(first_url).json()["items"]
    assert [(row["anchor_id"], row["usage_counts"]) for row in rows] == [(shared.id, {"comments": 1})]
    assert client.post(
        f"{first_url}/{other_only.id}", {"action": "keep_original", "run_id": gen2.id}, format="json",
    ).status_code == 404

    reviewed = client.post(
        f"{first_url}/{shared.id}", {"action": "reanchor", "run_id": gen2.id}, format="json",
    )
    assert reviewed.status_code == 200, reviewed.content
    comment.refresh_from_db()
    other_comment.refresh_from_db()
    assert comment.anchor_id == reviewed.json()["new_anchor_id"]
    assert other_comment.anchor_id == shared.id
    assert reviewed.json()["moved"] == {"comments": 1}

    assert client.post(
        f"{first_url}/{shared.id}", {"action": "keep_original", "run_id": gen2.id}, format="json",
    ).status_code == 409
    other_rows = client.get(f"{other_url}?include_reviewed=1").json()["items"]
    assert len(other_rows) == 2
    assert all(row["review_decision"] is None for row in other_rows)
    assert client.post(
        f"{other_url}/{shared.id}", {"action": "keep_original", "run_id": gen2.id}, format="json",
    ).status_code == 200
    assert AuditEvent.objects.filter(action=actions.CITATION_OCR_REVIEWED, target_id=str(shared.id)).count() == 2


def test_reanchor_rolls_back_if_audit_cannot_record_decision(user, c1, monkeypatch):
    original = "Quote from the original reading."
    _, version, _ = make_source(user, c1, "EV-8107", [(original, "ocr")])
    anchor = _anchor_text(version, user, 1, "original reading", original)
    comment = SourceComment.objects.create(proceeding=c1, anchor=anchor, body="Check quote", created_by=user)
    gen2 = _add_generation(version, [(original, "ocr")])
    monkeypatch.setattr(ocr_review.audit, "record", lambda *args, **kwargs: None)

    with pytest.raises(ocr_review.AnchorError, match="could not be recorded"):
        ocr_review.resolve_citation(c1, version, anchor.id, actor=user, action="reanchor", run_id=gen2.id)

    comment.refresh_from_db()
    assert comment.anchor_id == anchor.id
    assert not Anchor.objects.filter(run=gen2).exists()
    assert ocr_review.pending_count(c1, version, actor=user) == 1


def test_reanchor_preserves_accepted_link_basis_and_its_evidence_use(user, client, c1):
    if not apps.is_installed("caseorg_legal.arguments"):
        pytest.skip("Requires legal evidence uses")
    EvidenceUse = apps.get_model("arguments", "EvidenceUse")
    FactualProposition = apps.get_model("analysis", "FactualProposition")
    LinkBasis = apps.get_model("analysis", "LinkBasis")
    Proposal = apps.get_model("ai", "Proposal")

    original = "Quote retained in the accepted proposal."
    item, version, acquisition = make_source(user, c1, "EV-8108", [(original, "ocr")])
    anchor = _anchor_text(version, user, 1, "accepted proposal", original)
    proposition = FactualProposition.objects.create(proceeding=c1, local_id="P-OCR", text=original, created_by=user)
    proposal = Proposal.objects.create(
        proceeding=c1, title="Accepted source", kind="evidence_use", status="accepted", created_by=user,
    )
    use = EvidenceUse.objects.create(
        proceeding=c1, proposition=proposition, evidence_item=item, acquisition=acquisition, anchor=anchor,
        direction="supports", author=user, review_status="reviewed",
    )
    basis = LinkBasis.objects.create(
        proceeding=c1, proposition=proposition, proposal=proposal, acquisition=acquisition, anchor=anchor,
        direction="supports", actor=user, match_key="ocr",
    )
    comment = SourceComment.objects.create(proceeding=c1, anchor=anchor, body="Review reading", created_by=user)
    gen2 = _add_generation(version, [(original, "ocr")])
    url = _review_url(c1.code, item.label, version.number)

    rows = client.get(url).json()["items"]
    assert rows[0]["usage_counts"] == {"comments": 1}
    assert rows[0]["immutable_usage_counts"] == {"pinned_evidence_uses": 1}
    reviewed = client.post(f"{url}/{anchor.id}", {"action": "reanchor", "run_id": gen2.id}, format="json")
    assert reviewed.status_code == 200, reviewed.content
    assert reviewed.json()["moved"] == {"comments": 1}
    use.refresh_from_db()
    basis.refresh_from_db()
    comment.refresh_from_db()
    assert use.anchor_id == basis.anchor_id == anchor.id
    assert comment.anchor_id == reviewed.json()["new_anchor_id"]


def test_reanchor_conflict_keeps_both_citations_intact(user, client, c1):
    if not apps.is_installed("caseorg_legal.arguments"):
        pytest.skip("Requires legal evidence uses")
    EvidenceUse = apps.get_model("arguments", "EvidenceUse")
    original = "This source has an existing link."
    item, version, acquisition = make_source(user, c1, "EV-8109", [(original, "ocr")])
    old = _anchor_text(version, user, 1, "existing link", original)
    gen2 = _add_generation(version, [(original, "ocr")])
    new = _anchor_text(version, user, 1, "existing link", original, run=gen2)
    claim = ClaimIssue.objects.create(proceeding=c1, local_id="CL-OCR-2", title="Shared claim")
    first, second = [
        EvidenceUse.objects.create(
            proceeding=c1, claim=claim, evidence_item=item, acquisition=acquisition, anchor=anchor,
            direction="supports", author=user,
        )
        for anchor in (old, new)
    ]
    comment = SourceComment.objects.create(proceeding=c1, anchor=old, body="Keep with first link", created_by=user)
    url = _review_url(c1.code, item.label, version.number)

    response = client.post(f"{url}/{old.id}", {"action": "reanchor", "run_id": gen2.id}, format="json")
    assert response.status_code == 409, response.content
    first.refresh_from_db()
    second.refresh_from_db()
    comment.refresh_from_db()
    assert first.anchor_id == comment.anchor_id == old.id
    assert second.anchor_id == new.id
    assert ocr_review.pending_count(c1, version, actor=user) == 1

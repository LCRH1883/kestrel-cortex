"""Canonical access policy, inbox, privilege review and family holds.

Negative-heavy: most tests prove something is NOT visible or NOT allowed.
Family fixtures are built directly with documents.FamilyLink (synthetic only).
"""

import io
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures, scope
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import Acquisition, CaseEvidence, EvidenceItem, FamilyLink, UseGrant
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy, services
from caseorg_core.review.models import (
    ImportBatch,
    InboxEntry,
    ItemTag,
    PrivilegeAssessment,
    Restriction,
    ReviewDecision,
    Tag,
)

PASSWORD = "a-long-test-password"
pytestmark = pytest.mark.django_db


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture
def user(client):
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def cases(client):
    return {p.code: p for p in Proceeding.objects.filter(code__in=["C1", "C2", "C3"])}


def pdf(*lines: str) -> bytes:
    return fixtures.text_pdf([list(lines)])


def imp(user, data, proceeding=None, name="doc.pdf", **kw):
    return import_file(
        user=user, stream=io.BytesIO(data), filename=name, proceeding=proceeding,
        request_id=uuid.uuid4().hex, synthetic=True, **kw,
    )


def imp_shared(user, data, proceeding, name, item):
    """Another copy on ``item`` that only ``proceeding`` may use, as cases shared items before evidence was per case."""
    out = imp(user, data, item.proceeding, name, attach_to=item)
    out.acquisition.grants.update(proceeding=proceeding)
    CaseEvidence.objects.get_or_create(proceeding=proceeding, evidence_item=item)
    return out


def grant(acq, proceeding, audience=UseGrant.Audience.PRIVATE):
    return UseGrant.objects.create(
        acquisition=acq, proceeding=proceeding, audience=audience, status=UseGrant.Status.APPROVED,
        basis="test",
    )


def run_pending():
    for run in ExtractionRun.objects.filter(status=ExtractionRun.Status.PENDING):
        jobs.run_extraction(run.id)


def endpoints(code, label):
    base = f"/api/proceedings/{code}/evidence/{label}"
    return [base, f"{base}/versions/1/file", f"{base}/versions/1/text"]


def assert_invisible(client, code, label):
    assert label not in [r["label"] for r in client.get(f"/api/proceedings/{code}/evidence").json()]
    for url in endpoints(code, label):
        assert client.get(url).status_code == 404, url


def assert_visible(client, code, label):
    assert label in [r["label"] for r in client.get(f"/api/proceedings/{code}/evidence").json()]
    for url in endpoints(code, label):
        assert client.get(url).status_code == 200, url


@pytest.fixture
def family(user, cases):
    """Email (parent) with an attached invoice (child, via FamilyLink) in C1, plus an
    independently acquired copy of the same invoice bytes as a separate item in C1."""
    c1 = cases["C1"]
    email = imp(user, pdf("From: counsel@example.test", "Re: settlement (synthetic)"), c1, "email.pdf",
                meta=ImportMeta(title="Email to counsel"))
    invoice_bytes = pdf("Invoice 5521 (synthetic)", "Amount due: $3,150.00")
    child = imp(user, invoice_bytes, None, "invoice.pdf", meta=ImportMeta(title="Attached invoice"))
    grant(child.acquisition, c1, UseGrant.Audience.SHAREABLE)
    FamilyLink.objects.create(
        parent_version=email.version, child_item=child.acquisition.evidence_item, child_version=child.version,
        child_acquisition=child.acquisition, role=FamilyLink.Role.ATTACHMENT, locator="1.2",
        filename="invoice.pdf",
    )
    independent = imp(user, invoice_bytes, None, "invoice from supplier.pdf",
                      meta=ImportMeta(title="Invoice from supplier", received_from="Supplier"))
    grant(independent.acquisition, c1, UseGrant.Audience.SHAREABLE)
    return {
        "email": email.acquisition.evidence_item,
        "email_acq": email.acquisition,
        "invoice": child.acquisition.evidence_item,
        "invoice_acq": child.acquisition,
        "independent": independent.acquisition.evidence_item,
        "invoice_bytes": invoice_bytes,
    }


# ---------------------------------------------------------------- inbox visibility (rule d)


def test_unreviewed_inbox_item_is_invisible_in_every_proceeding(client, user, cases):
    res = imp(user, pdf("Unsorted letter (synthetic)"), None, "letter.pdf")
    run_pending()
    label = res.acquisition.evidence_item.label
    assert InboxEntry.objects.get(acquisition=res.acquisition).intake_status == InboxEntry.Status.UNREVIEWED
    assert not UseGrant.objects.exists()
    for code, proceeding in cases.items():
        assert_invisible(client, code, label)
        assert not scope.visible_items(proceeding).filter(label=label).exists()
        for dest in policy.DESTINATIONS:
            if dest == policy.REVIEW:
                continue
            d = policy.decide(user, proceeding, item=res.acquisition.evidence_item, destination=dest)
            assert (d.allowed, d.reason_code) == (False, policy.NO_GRANT)
    # The private review mode is the only place it shows up.
    d = policy.decide(user, None, item=res.acquisition.evidence_item, destination=policy.REVIEW)
    assert d.allowed and d.reason_code == policy.PRIVATE_REVIEW
    rows = client.get("/api/inbox?status=unreviewed").json()["results"]
    assert [r["label"] for r in rows] == [label]
    assert rows[0]["proceedings"] == []


def test_import_with_proceeding_is_classified_explicit_choice(user, cases):
    res = imp(user, pdf("Chosen at import"), cases["C1"])
    assert res.acquisition.inbox_entry.intake_status == InboxEntry.Status.CLASSIFIED
    assert scope.visible_items(cases["C1"]).filter(pk=res.acquisition.evidence_item_id).exists()


def test_assign_preview_writes_nothing_then_assign_grants_only_that_proceeding(client, user, cases):
    res = imp(user, pdf("Inbox letter"), None, "letter.pdf",
              meta=ImportMeta(origin_proceeding=cases["C1"], conditions="Produced in C1"))
    run_pending()
    acq, label = res.acquisition, res.acquisition.evidence_item.label

    preview = client.post(f"/api/inbox/{acq.id}/assign?dry_run=1", {"proceeding": "C2"}, format="json")
    assert preview.status_code == 200
    body = preview.json()
    assert body["dry_run"] is True and body["items"][0]["action"] == "create_grant"
    assert any("implied undertaking" in w for w in body["items"][0]["warnings"])
    assert not UseGrant.objects.exists() and not ReviewDecision.objects.exists()
    assert_invisible(client, "C2", label)

    done = client.post(f"/api/inbox/{acq.id}/assign", {"proceeding": "C2", "relevance": "relevant"}, format="json")
    assert done.status_code == 200, done.content
    assert_visible(client, "C2", label)
    assert_invisible(client, "C1", label)
    assert_invisible(client, "C3", label)
    acq.inbox_entry.refresh_from_db()
    assert acq.inbox_entry.intake_status == InboxEntry.Status.CLASSIFIED
    decision = ReviewDecision.objects.get()
    assert (decision.proceeding.code, decision.relevance) == ("C2", "relevant")
    assert CaseEvidence.objects.filter(proceeding__code="C2", evidence_item=acq.evidence_item).exists()


def test_bulk_assign_preview_lists_affected_items(client, user):
    a = imp(user, pdf("Bulk one"), None).acquisition
    b = imp(user, pdf("Bulk two"), None).acquisition
    payload = {"ids": [a.id, b.id], "action": "assign", "proceeding": "C3"}
    preview = client.post("/api/inbox/bulk?dry_run=1", payload, format="json").json()
    assert preview["count"] == 2 and {i["label"] for i in preview["items"]} == {
        a.evidence_item.label, b.evidence_item.label
    }
    assert not UseGrant.objects.exists()
    assert client.post("/api/inbox/bulk", payload, format="json").status_code == 200
    assert UseGrant.objects.filter(proceeding__code="C3", status="approved").count() == 2
    # Status-only bulk action.
    resp = client.post("/api/inbox/bulk", {"ids": [a.id], "action": "status", "status": "deferred"}, format="json")
    assert resp.status_code == 200
    assert InboxEntry.objects.get(acquisition=a).intake_status == "deferred"
    assert client.post("/api/inbox/bulk", {"ids": [999999], "action": "status", "status": "deferred"},
                       format="json").status_code == 404


def test_inbox_import_endpoint_creates_batch_without_any_grant(client):
    rid = uuid.uuid4().hex
    files = [SimpleUploadedFile("a.pdf", pdf("Batch A")), SimpleUploadedFile("b.pdf", pdf("Batch B"))]
    resp = client.post("/api/inbox/import", {"files": files, "request_id": rid}, format="multipart")
    assert resp.status_code == 201, resp.content
    batch = ImportBatch.objects.get(request_id=rid)
    assert batch.status == "complete" and batch.entries.count() == 2
    assert not UseGrant.objects.exists()
    rows = client.get(f"/api/inbox?batch={batch.id}").json()["results"]
    assert len(rows) == 2 and all(r["status"] == "unreviewed" for r in rows)
    assert len(client.get("/api/inbox?no_case=1").json()["results"]) == 2


def test_inbox_filters(client, user, cases, family):
    PrivilegeAssessment.objects.create(item=family["email"], state="potential", reviewer=user,
                                       reviewed_at=timezone.now())
    rows = client.get("/api/inbox?needs_privilege_review=1").json()["results"]
    labels = {r["label"] for r in rows}
    # Only the email itself: its attachment keeps its own (unreviewed) tag.
    assert family["email"].label in labels
    assert family["invoice"].label not in labels and family["independent"].label not in labels
    by_label = {r["label"]: r for r in client.get("/api/inbox").json()["results"]}
    for key in ("email", "invoice", "independent"):
        item = family[key]
        assert by_label[item.label]["flags"] == policy.flags_for(None, item)
    dup = {r["label"] for r in client.get("/api/inbox?duplicates=1").json()["results"]}
    assert dup == {family["invoice"].label, family["independent"].label}
    assert client.get("/api/inbox?q=supplier").json()["total"] == 1
    assert client.get("/api/inbox?status=deferred").json()["total"] == 0
    c1_labels = {r["label"] for r in client.get("/api/inbox?proceeding=C1").json()["results"]}
    c2_before = {r["label"] for r in client.get("/api/inbox?proceeding=C2").json()["results"]}
    assert {family["email"].label, family["invoice"].label, family["independent"].label} <= c1_labels
    assert family["email"].label not in c2_before
    resp = client.post(
        f"/api/inbox/{family['email'].acquisitions.first().id}/assign",
        {"proceeding": "C2"},
        format="json",
    )
    assert resp.status_code == 200
    assert {r["label"] for r in client.get("/api/inbox?proceeding=C2").json()["results"]} == c2_before | {
        family["email"].label
    }
    assert family["email"].label not in {r["label"] for r in client.get("/api/inbox?proceeding=C3").json()["results"]}


def test_inbox_requires_sign_in(db):
    anon = APIClient()
    assert anon.get("/api/inbox").status_code == 403
    assert anon.get("/api/processing-jobs").status_code == 403


# ---------------------------------------------------------------- family notice (rule b)
# An email and each attachment carry their own privilege tag (owner decision 2026-12-06).
# A tagged family member only adds an informational flag; it never blocks the others.


def test_privileged_email_does_not_block_its_attachment(user, cases, family):
    c1 = cases["C1"]
    services.record_assessment(item=family["email"], user=user, state="asserted", grounds=["solicitor_client"])

    inv = family["invoice"]
    for dest in (policy.UI, policy.LOCAL_AI, policy.HOSTED_AI, policy.EXPORT_PRIVATE, policy.EXPORT_SHARED):
        d = policy.decide(user, c1, item=inv, destination=dest)
        assert d.allowed, dest
        assert policy.FAMILY_HOLD in d.flags, dest
    # The tag is never copied to the attachment, and it is not privileged itself.
    assert not PrivilegeAssessment.objects.filter(item=inv).exists()
    assert policy.privilege_block(c1, item=inv) is None
    assert {f["code"] for f in scope.flags_for(c1, inv)} == {policy.FAMILY_HOLD}

    # The email itself: usable in the user's own work, kept out of court and hosted AI.
    email = family["email"]
    for dest in (policy.UI, policy.LOCAL_AI, policy.EXPORT_PRIVATE):
        assert policy.decide(user, c1, item=email, destination=dest).allowed, dest
    for dest in (policy.HOSTED_AI, policy.EXPORT_SHARED):
        d = policy.decide(user, c1, item=email, destination=dest)
        assert (d.allowed, d.reason_code) == (False, policy.PRIVILEGE_ASSERTED), dest
    assert policy.privilege_block(c1, item=email) == policy.PRIVILEGE_ASSERTED

    # Independently acquired copy of the same bytes: no family notice at all.
    assert scope.flags_for(c1, family["independent"]) == []


def test_batched_badges_match_independent_policy_for_protected_families(client, user, cases, family):
    case = cases["C1"]
    services.record_assessment(item=family["invoice"], user=user, state="asserted", grounds=["litigation"])
    Restriction.objects.create(acquisition=family["email_acq"], category="private", created_by=user)
    items = list(scope.visible_items(case))
    expected = {item.pk: scope.flags_for(case, item) for item in items}
    assert not expected[family["independent"].pk]
    assert {f["code"] for f in expected[family["email"].pk]} == {"family_hold", "restricted"}
    rows = client.get("/api/proceedings/C1/evidence").json()
    assert {row["id"]: row["flags"] for row in rows} == expected


def test_privileged_attachment_does_not_block_its_email(user, cases, family):
    c1 = cases["C1"]
    grant(family["email_acq"], c1, UseGrant.Audience.SHAREABLE)
    services.record_assessment(item=family["invoice"], user=user, state="asserted", grounds=["litigation"])

    email = family["email"]
    d = policy.decide(user, c1, item=email, destination=policy.EXPORT_SHARED)
    assert d.allowed and policy.FAMILY_HOLD in d.flags
    assert policy.privilege_block(c1, item=email) is None
    d = policy.decide(user, c1, item=family["invoice"], destination=policy.EXPORT_SHARED)
    assert (d.allowed, d.reason_code) == (False, policy.PRIVILEGE_ASSERTED)


def test_restriction_on_nested_child_only_flags_the_family(user, cases, family):
    c1 = cases["C1"]
    note = imp(user, pdf("Embedded note (synthetic)"), None, "note.pdf")
    grant(note.acquisition, c1, UseGrant.Audience.SHAREABLE)
    FamilyLink.objects.create(
        parent_version=family["invoice"].versions.get(), child_item=note.acquisition.evidence_item,
        child_version=note.version, child_acquisition=note.acquisition, role="embedded_message", locator="1",
    )
    grant(family["email_acq"], c1, UseGrant.Audience.SHAREABLE)
    Restriction.objects.create(item=note.acquisition.evidence_item, category="personal_sensitive", created_by=user)

    d = policy.decide(user, c1, item=family["email"], destination=policy.EXPORT_SHARED)
    assert d.allowed and policy.FAMILY_HOLD in d.flags
    d = policy.decide(user, c1, item=note.acquisition.evidence_item, destination=policy.HOSTED_AI)
    assert (d.allowed, d.reason_code) == (False, policy.RESTRICTED)


def test_independent_acquisition_on_same_item_keeps_its_own_scope(user, cases, family):
    c2 = cases["C2"]
    own = imp(user, family["invoice_bytes"], None, "own copy.pdf", attach_to=family["invoice"]).acquisition
    grant(own, c2, UseGrant.Audience.SHAREABLE)
    d = policy.decide(user, c2, item=family["invoice"], destination=policy.HOSTED_AI)
    assert d.allowed and d.acquisition_id == own.id
    d = policy.decide(user, c2, acquisition=family["invoice_acq"], destination=policy.HOSTED_AI)
    assert (d.allowed, d.reason_code) == (False, policy.NO_GRANT)
    # C2 sees neither the parent email nor its existence.
    assert not scope.visible_items(c2).filter(pk=family["email"].pk).exists()


# ---------------------------------------------------------------- privilege changes (rule c)


def test_changed_assessment_takes_effect_on_next_read(client, user, cases, family):
    c1, email, inv = cases["C1"], family["email"], family["invoice"]
    grant(family["email_acq"], c1, UseGrant.Audience.SHAREABLE)
    run_pending()

    def post(state, **extra):
        resp = client.post("/api/privilege-assessments", {"label": email.label, "state": state, **extra},
                           format="json")
        assert resp.status_code == 201, resp.content
        return resp.json()

    assert policy.decide(user, c1, item=inv, destination=policy.HOSTED_AI).allowed
    post("potential", grounds=["settlement"], private_rationale="Mentions an offer")
    # The attachment keeps its own tag: still allowed, only noted.
    assert policy.decide(user, c1, item=inv, destination=policy.HOSTED_AI).allowed
    assert not policy.decide(user, c1, item=email, destination=policy.EXPORT_SHARED).allowed

    post("reviewed_no_privilege")
    assert policy.decide(user, c1, item=inv, destination=policy.HOSTED_AI).allowed
    assert policy.decide(user, c1, item=email, destination=policy.EXPORT_SHARED).allowed

    post("asserted", grounds=["solicitor_client"], approved_public_description="Email to counsel, May 2024")
    ui = policy.decide(user, c1, item=email, destination=policy.UI)
    assert ui.allowed and ui.reason_code == policy.PRIVILEGE_ASSERTED
    for dest in (policy.HOSTED_AI, policy.EXPORT_SHARED):
        d = policy.decide(user, c1, item=email, destination=dest)
        assert (d.allowed, d.reason_code) == (False, policy.PRIVILEGE_ASSERTED), dest
    # Privilege is the user's own "not for court" tag: their own work is unaffected.
    for dest in (policy.EXPORT_PRIVATE, policy.LOCAL_AI):
        assert policy.decide(user, c1, item=email, destination=dest).allowed, dest
    # Still visible to the local reviewer in case work, flagged.
    assert_visible(client, "C1", email.label)
    assert {f["code"] for f in scope.flags_for(c1, email)} == {policy.PRIVILEGE_ASSERTED}

    # Append-only history: three rows, chained, only the newest is current.
    rows = list(PrivilegeAssessment.objects.filter(item=email).order_by("id"))
    assert [r.state for r in rows] == ["potential", "reviewed_no_privilege", "asserted"]
    assert rows[1].supersedes_id == rows[0].id and rows[2].supersedes_id == rows[1].id
    assert list(policy.current_assessments().filter(item=email)) == [rows[2]]
    assert rows[0].private_rationale == "Mentions an offer"


def test_assessment_validation(client, family):
    label = family["email"].label
    assert client.post("/api/privilege-assessments", {"label": label, "state": "asserted"},
                       format="json").status_code == 400
    assert client.post("/api/privilege-assessments", {"label": label, "state": "potential", "grounds": ["other"]},
                       format="json").status_code == 400
    assert client.post("/api/privilege-assessments", {"label": label, "state": "potential", "grounds": ["bogus"]},
                       format="json").status_code == 400
    # A proceeding-scoped decision requires the item to be in that proceeding.
    assert client.post("/api/privilege-assessments", {"label": label, "state": "potential", "proceeding": "C3"},
                       format="json").status_code == 404


def test_proceeding_scoped_assessment_applies_only_there(user, cases, family):
    c1, c2 = cases["C1"], cases["C2"]
    grant(family["email_acq"], c2, UseGrant.Audience.SHAREABLE)
    grant(family["email_acq"], c1, UseGrant.Audience.SHAREABLE)
    services.record_assessment(item=family["email"], user=user, state="potential", proceeding=c1)
    assert not policy.decide(user, c1, item=family["email"], destination=policy.HOSTED_AI).allowed
    assert policy.decide(user, c2, item=family["email"], destination=policy.HOSTED_AI).allowed


def test_decisions_are_append_only(user, family):
    d1 = services.record_decision(item=family["email"], user=user, relevance="relevant")
    d1.relevance = "not_relevant"
    with pytest.raises(ValueError):
        d1.save()
    d2 = services.record_decision(item=family["email"], user=user, relevance="not_relevant")
    assert d2.supersedes_id == d1.id
    a = services.record_assessment(item=family["email"], user=user, state="potential")
    with pytest.raises(ValueError):
        a.save()


# ---------------------------------------------------------------- sealed (rule e) and restrictions


def test_sealed_restriction_hides_from_case_work_except_review_mode(client, user, cases):
    res = imp(user, pdf("Sealed affidavit (synthetic)"), cases["C1"], "affidavit.pdf")
    run_pending()
    item, label = res.acquisition.evidence_item, res.acquisition.evidence_item.label
    assert_visible(client, "C1", label)

    resp = client.post("/api/restrictions", {"label": label, "category": "sealed", "basis": "Order of Mar 3"},
                       format="json")
    assert resp.status_code == 201, resp.content
    assert resp.json()["latest_change"]["action"] == "created"
    assert resp.json()["latest_change"]["reason"] == "Order of Mar 3"
    assert_invisible(client, "C1", label)
    assert not client.get("/api/inbox?files=1&proceeding=C1&item_id=" + str(res.acquisition.pk)).json()["results"]
    d = policy.decide(user, cases["C1"], item=item, destination=policy.UI)
    assert (d.allowed, d.reason_code) == (False, policy.SEALED)
    for dest in (policy.LOCAL_AI, policy.HOSTED_AI, policy.EXPORT_PRIVATE, policy.EXPORT_SHARED):
        assert policy.decide(user, cases["C1"], item=item, destination=dest).reason_code == policy.SEALED
    assert scope.item_or_404(cases["C1"], label, review_mode=True) == item
    assert policy.decide(user, cases["C1"], item=item, destination=policy.REVIEW).allowed
    assert client.get(f"/api/items/{label}/review?proceeding=C1").status_code == 200

    lifted = client.post(f"/api/restrictions/{resp.json()['id']}/lift", {"reason": "Order varied"}, format="json")
    assert lifted.status_code == 200
    assert lifted.json()["latest_change"]["action"] == "lifted"
    assert lifted.json()["latest_change"]["reason"] == "Order varied"
    assert_visible(client, "C1", label)
    r = Restriction.objects.get()
    assert r.lift_reason == "Order varied"
    assert [(c.action, c.reason) for c in r.changes.order_by("id")] == [
        ("created", "Order of Mar 3"), ("lifted", "Order varied"),
    ]


def test_restriction_service_changes_audit_and_append_only_guard(user, cases):
    from django.db import IntegrityError, connection, transaction
    from caseorg_core.audit import actions
    from caseorg_core.audit.models import AuditEvent
    from caseorg_core.review import restrictions as restriction_service
    from caseorg_core.review.models import RestrictionChange

    res = imp(user, pdf("Restricted memo (synthetic)"), cases["C1"], "memo.pdf")
    item = res.acquisition.evidence_item
    r = restriction_service.create_restriction(
        item=item, category=Restriction.Category.SEALED, proceedings=[cases["C1"]],
        basis="Protective order", user=user,
    )
    created = restriction_service.latest_change(r)
    assert created is not None
    assert (created.action, created.reason, created.changed_by) == ("created", "Protective order", user)
    assert AuditEvent.objects.filter(action=actions.RESTRICTION_ADDED, detail__restriction=r.id).exists()

    r = restriction_service.lift_restriction(r, reason="Order expired", user=user)
    assert not r.active and r.lifted_by == user and r.lifted_at and r.lift_reason == "Order expired"
    lifted = restriction_service.latest_change(r)
    assert (lifted.action, lifted.reason, lifted.changed_by) == ("lifted", "Order expired", user)
    assert AuditEvent.objects.filter(action=actions.RESTRICTION_LIFTED, detail__restriction=r.id).exists()

    with pytest.raises(ValueError, match="already lifted"):
        restriction_service.lift_restriction(r, reason="again", user=user)

    # Append-only at ORM and PostgreSQL trigger levels.
    lifted.reason = "edited"
    with pytest.raises(ValueError, match="append-only"):
        lifted.save()
    with pytest.raises(ValueError, match="append-only"):
        lifted.delete()
    for sql in (
        "UPDATE review_restrictionchange SET reason = 'edited' WHERE id = %s",
        "DELETE FROM review_restrictionchange WHERE id = %s",
    ):
        with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(sql, [lifted.pk])
    assert RestrictionChange.objects.filter(pk=lifted.pk, reason="Order expired").exists()


def test_seal_scoped_to_one_proceeding_and_one_copy(client, user, cases):
    data = pdf("Two copies (synthetic)")
    first = imp(user, data, cases["C1"], "first.pdf")
    second = imp_shared(user, data, cases["C2"], "second.pdf", first.acquisition.evidence_item)
    grant(second.acquisition, cases["C1"])
    label = first.acquisition.evidence_item.label

    r = Restriction.objects.create(acquisition=first.acquisition, category="sealed", created_by=user)
    # C1 still sees the item through the unsealed second copy only.
    assert list(scope.visible_acquisitions(cases["C1"]).filter(evidence_item__label=label)) == [second.acquisition]
    r.active = False
    r.save()

    r2 = Restriction.objects.create(item=first.acquisition.evidence_item, category="sealed", created_by=user)
    r2.proceedings.set([cases["C1"]])
    assert_invisible(client, "C1", label)
    assert client.get(f"/api/proceedings/C2/evidence/{label}").status_code == 200


def test_expired_restriction_no_longer_applies(user, cases):
    res = imp(user, pdf("Old order"), cases["C1"])
    item = res.acquisition.evidence_item
    Restriction.objects.create(item=item, category="sealed", created_by=user,
                               effective_to=timezone.localdate() - timedelta(days=1))
    Restriction.objects.create(item=item, category="sealed", created_by=user,
                               effective_from=timezone.localdate() + timedelta(days=5))
    assert scope.visible_items(cases["C1"]).filter(pk=item.pk).exists()


def test_shared_audience_restriction_blocks_only_outgoing(user, cases):
    res = imp(user, pdf("Personal record"), None)
    grant(res.acquisition, cases["C1"], UseGrant.Audience.SHAREABLE)
    item = res.acquisition.evidence_item
    Restriction.objects.create(item=item, category="personal_sensitive", audience="shared", created_by=user)
    assert policy.decide(user, cases["C1"], item=item, destination=policy.LOCAL_AI).allowed
    assert policy.decide(user, cases["C1"], item=item, destination=policy.HOSTED_AI).reason_code == policy.RESTRICTED
    ui = policy.decide(user, cases["C1"], item=item, destination=policy.UI)
    assert ui.allowed and ui.flags == (policy.RESTRICTED,)


# ---------------------------------------------------------------- reason codes


def test_reason_codes(user, cases):
    res = imp(user, pdf("Plain"), cases["C1"])
    item = res.acquisition.evidence_item
    assert policy.decide(AnonymousUser(), cases["C1"], item=item).reason_code == policy.NOT_AUTHENTICATED
    assert policy.decide(user, None, item=item).reason_code == policy.NO_PROCEEDING
    assert policy.decide(user, cases["C2"], item=item).reason_code == policy.NO_GRANT
    assert policy.decide(user, cases["C1"], item=item) == policy.Decision(
        True, policy.OK, (), res.acquisition.id
    )
    # A private grant is not approval to share.
    d = policy.decide(user, cases["C1"], item=item, destination=policy.EXPORT_SHARED)
    assert (d.allowed, d.reason_code) == (False, policy.NOT_SHAREABLE)
    assert policy.decide(user, cases["C1"], item=item, destination=policy.HOSTED_AI).allowed
    # Revoked grants count for nothing.
    UseGrant.objects.update(status=UseGrant.Status.REVOKED)
    assert policy.decide(user, cases["C1"], item=item).reason_code == policy.NO_GRANT
    with pytest.raises(ValueError):
        policy.decide(user, cases["C1"], item=item, destination="email")


def test_version_and_acquisition_mismatch_is_denied(user, cases):
    a = imp(user, pdf("A"), cases["C1"])
    b = imp(user, pdf("B"), cases["C1"])
    d = policy.decide(user, cases["C1"], item=a.acquisition.evidence_item, acquisition=b.acquisition)
    assert (d.allowed, d.reason_code) == (False, policy.NO_GRANT)


# ---------------------------------------------------------------- processing centre


def test_processing_jobs_list_and_retry(client, user, cases, monkeypatch):
    res = imp(user, pdf("Will fail"), None, "broken.pdf")
    run = ExtractionRun.objects.get(version=res.version)
    ExtractionRun.objects.filter(pk=run.pk).update(status="failed", failed_step="ocr", error="Tesseract crashed")
    imp(user, b"# Synthetic note\n", None, "note.md")

    rows = client.get("/api/processing-jobs").json()
    by_name = {r["original_name"]: r for r in rows}
    assert by_name["broken.pdf"]["status"] == "failed" and by_name["broken.pdf"]["can_retry"]
    assert by_name["broken.pdf"]["failed_step"] == "ocr"
    # Markdown is processed now (W7), so it is queued rather than blocked.
    assert by_name["note.md"]["status"] == "queued"
    assert [r["original_name"] for r in client.get("/api/processing-jobs?status=failed").json()] == ["broken.pdf"]
    assert client.get("/api/inbox?has_failed_jobs=1").json()["total"] == 1
    assert client.get("/api/inbox?has_failed_jobs=1&count_only=1").json() == {"total": 1}

    monkeypatch.setattr(jobs, "_enqueue", lambda run_id: None)
    resp = client.post(f"/api/processing-jobs/{run.id}/retry")
    assert resp.status_code == 202 and resp.json()["status"] == "queued"
    assert client.post(f"/api/processing-jobs/{run.id}/retry").status_code == 409, "older generation"
    assert ExtractionRun.objects.filter(version=res.version).count() == 2


def test_processing_jobs_scoped_by_proceeding_and_no_case(client, user, cases):
    imp(user, pdf("C1 file"), cases["C1"], "c1.pdf")
    imp(user, pdf("C2 file"), cases["C2"], "c2.pdf")
    imp(user, pdf("Unassigned file"), None, "inbox.pdf")

    c1_names = [r["original_name"] for r in client.get("/api/processing-jobs?proceeding=C1").json()]
    c2_names = [r["original_name"] for r in client.get("/api/processing-jobs?proceeding=C2").json()]
    unassigned_names = [r["original_name"] for r in client.get("/api/processing-jobs?no_case=1").json()]
    all_names = [r["original_name"] for r in client.get("/api/processing-jobs").json()]

    assert c1_names == ["c1.pdf"]
    assert c2_names == ["c2.pdf"]
    assert unassigned_names == ["inbox.pdf"]
    assert set(all_names) == {"c1.pdf", "c2.pdf", "inbox.pdf"}


def test_inbox_count_only_counts_any_queue(client, user, cases):
    """The Inbox's queue counts: &count_only=1 answers {total} for any filter, not only failed processing."""
    imp(user, pdf("C1 file"), cases["C1"], "c1.pdf")
    imp(user, pdf("Unassigned one"), None, "one.pdf")
    imp(user, pdf("Unassigned two"), None, "two.pdf")
    assert client.get("/api/inbox?no_case=1&count_only=1").json() == {"total": 2}
    assert client.get("/api/inbox?proceeding=C1&count_only=1").json() == {"total": 1}
    assert client.get("/api/inbox?no_case=1&status=unreviewed&count_only=1").json() == {"total": 2}
    assert client.get("/api/inbox?no_case=1&status=deferred&count_only=1").json() == {"total": 0}


def test_inbox_files_leaves_out_mail(client, user, cases):
    """Inbox -> Files (&files=1) lists everything but emails and letters, which wait under Inbox -> Mail."""
    imp(user, pdf("A file"), None, "file.pdf")
    mail = imp(user, pdf("An email"), None, "mail.pdf").acquisition
    EvidenceItem.objects.filter(pk=mail.evidence_item_id).update(area="correspondence")
    assert client.get("/api/inbox?no_case=1&count_only=1").json() == {"total": 2}
    assert client.get("/api/inbox?no_case=1&files=1&count_only=1").json() == {"total": 1}
    body = client.get("/api/inbox?no_case=1&files=1").json()
    assert [r["original_filename"] for r in body["results"]] == ["file.pdf"]
    assert sum(body["status_counts"].values()) == 1


# ---------------------------------------------------------------- review endpoint, tags


def test_item_review_is_scoped_when_proceeding_given(client, user, cases, family):
    services.record_assessment(item=family["email"], user=user, state="potential", private_rationale="private!")
    services.record_decision(item=family["invoice"], user=user, relevance="relevant", proceeding=cases["C1"])
    label = family["invoice"].label
    assert client.get(f"/api/items/{label}/review?proceeding=C3").status_code == 404

    body = client.get(f"/api/items/{label}/review?proceeding=C1").json()
    assert body["destinations"]["hosted_ai"] == {"allowed": True, "reason_code": "family_hold"}
    assert body["destinations"]["ui"]["allowed"] is True
    assert body["family"]["parents"][0]["label"] == family["email"].label
    assert [d["relevance"] for d in body["relevance"]] == ["relevant"]
    assert body["privilege"] == []  # the child's own state: nothing copied from the parent

    # In C2 the parent email is not visible, so it is not named.
    own = imp(user, family["invoice_bytes"], None, "own.pdf", attach_to=family["invoice"]).acquisition
    grant(own, cases["C2"])
    body = client.get(f"/api/items/{label}/review?proceeding=C2").json()
    assert body["family"]["parents"] == [] and body["family"]["parents_hidden"] == 1
    assert body["relevance"] == []  # C1's decision stays in C1
    assert [a["id"] for a in body["acquisitions"]] == [own.id]


def test_tags_crud_and_item_tags(client, family):
    t = client.post("/api/tags", {"name": "opposing counsel", "color": "red"}, format="json").json()
    assert client.post("/api/tags", {"name": "opposing counsel"}, format="json").status_code == 400
    label = family["email"].label
    it = client.post(f"/api/items/{label}/tags", {"tag": t["id"]}, format="json")
    assert it.status_code == 201
    assert client.post(f"/api/items/{label}/tags", {"tag": t["id"]}, format="json").status_code == 200
    assert client.post(f"/api/items/{label}/tags", {"name": "follow-up"}, format="json").status_code == 201
    assert {x["name"] for x in client.get(f"/api/items/{label}/review").json()["tags"]} == {
        "opposing counsel", "follow-up"
    }
    assert client.delete(f"/api/tags/{t['id']}").status_code == 409
    assert client.patch(f"/api/tags/{t['id']}", {"color": "volcano"}, format="json").json()["color"] == "volcano"
    assert client.delete(f"/api/items/{label}/tags/{it.json()['id']}").status_code == 204
    assert client.delete(f"/api/tags/{t['id']}").status_code == 204
    assert ItemTag.objects.count() == 1 and Tag.objects.count() == 1


def test_inbox_status_change(client, user):
    acq = imp(user, pdf("Defer me"), None).acquisition
    resp = client.post(f"/api/inbox/{acq.id}/status", {"status": "out_of_scope", "notes": "Unrelated"},
                       format="json")
    assert resp.status_code == 200 and resp.json()["status"] == "out_of_scope"
    assert Acquisition.objects.filter(pk=acq.pk).exists(), "out of scope never deletes"


# ---------------------------------------------------------------- seed


def test_seed_and_remove_synthetic(user, cases):
    from caseorg_core.documents import seed as documents_seed
    from caseorg_core.review import seed as review_seed

    documents_seed.seed(user)
    out = review_seed.seed(user)
    assert any("Evidence Inbox" in line for line in out)
    entry = InboxEntry.objects.get(acquisition__request_id=review_seed.INBOX_RID)
    assert entry.intake_status == "unreviewed" and entry.batch.is_synthetic
    for p in cases.values():
        assert not scope.visible_items(p).filter(pk=entry.acquisition.evidence_item_id).exists()
    ev42 = PrivilegeAssessment.objects.get(item__label="EV-0042")
    assert ev42.state == "potential"
    review_seed.seed(user)  # idempotent
    assert PrivilegeAssessment.objects.count() == 1

    assert review_seed.remove_synthetic() > 0
    documents_seed.remove_synthetic()
    assert not InboxEntry.objects.exists() and not PrivilegeAssessment.objects.exists()


def test_legacy_waivers_never_release_protected_evidence(user, cases, family):
    c1 = cases["C1"]
    c2 = cases["C2"]
    item = family["email"]
    services.record_assessment(item=item, user=user, state="asserted", private_rationale="Solicitor-client")

    version = item.versions.get()
    for source in ({"item": item}, {"version": version}):
        denied = policy.decide(user, c1, destination=policy.HOSTED_AI, **source)
        assert not denied.allowed and denied.reason_code == policy.PRIVILEGE_ASSERTED
        assert policy.PRIVILEGE_ASSERTED in denied.flags
        for waiver in ({"override_item_ids": {item.id}}, {"override_version_ids": {version.id}}):
            assert policy.decide(user, c1, destination=policy.HOSTED_AI, **source, **waiver) == denied

    restricted = family["independent"]
    Restriction.objects.create(item=restricted, category="personal_sensitive", audience="shared", created_by=user)
    decision = policy.decide(
        user, c1, item=restricted, destination=policy.HOSTED_AI, override_item_ids={restricted.id}
    )
    assert not decision.allowed and decision.reason_code == policy.RESTRICTED

    # Override never applies to export_shared
    assert not policy.decide(
        user, c1, item=item, destination=policy.EXPORT_SHARED, override_item_ids={item.id}
    ).allowed

    # Override never applies when proceeding has no grant
    assert policy.decide(
        user, c2, item=item, destination=policy.HOSTED_AI, override_item_ids={item.id}
    ).reason_code == policy.NO_GRANT

    # Sealing overrides everything: even with override_item_ids, sealed is denied
    Restriction.objects.create(item=item, category="sealed", created_by=user)
    dec_sealed = policy.decide(
        user, c1, item=item, destination=policy.HOSTED_AI, override_item_ids={item.id}
    )
    assert dec_sealed.allowed is False and dec_sealed.reason_code == policy.SEALED


def test_bulk_read_policy_matches_individual_decisions(user, cases, family, django_assert_num_queries):
    from caseorg_core.documents.models import DocumentVersion

    case = cases["C1"]
    services.record_assessment(item=family["email"], user=user, state="asserted", private_rationale="Synthetic")
    Restriction.objects.create(acquisition=family["invoice_acq"], category="private", audience="all", created_by=user)
    for proceeding in (case, cases["C2"]):
        for dest in (policy.UI, policy.HOSTED_AI, policy.LOCAL_AI):
            versions = DocumentVersion.objects.all()
            expected = {v.pk for v in versions if policy.decide(user, proceeding, version=v, destination=dest).allowed}
            # One indexed derivative probe and one bulk query, independent of the ordinary version count.
            with django_assert_num_queries(2):
                actual = set(policy.readable_versions(user, proceeding, versions, dest).values_list("pk", flat=True))
            assert actual == expected


def test_this_case_excludes_other_case_duplicate_metadata_and_trashed_rows(client, user, cases):
    data = pdf("Matching bytes in separate proceedings")
    first = imp(user, data, cases["C1"])
    second = imp(user, data, cases["C2"])
    query = "/api/inbox?files=1&proceeding=C1"
    rows = client.get(query).json()["results"]
    assert [row["id"] for row in rows] == [first.acquisition.pk]
    assert rows[0]["duplicates"] == []
    assert not client.get(f"{query}&item_id={second.acquisition.pk}").json()["results"]
    EvidenceItem.objects.filter(pk=first.acquisition.evidence_item_id).update(trashed_at=timezone.now())
    assert client.get(query).json()["results"] == []
    assert client.get(query + "&count_only=1").json()["total"] == 0


def test_processing_jobs_scope_matches_the_version_bytes(client, user, cases):
    first = imp(user, pdf("Only in C1"), cases["C1"], "first.pdf")
    second = imp_shared(user, pdf("Only in C2"), cases["C2"], "second.pdf", first.version.evidence_item)
    imp(user, pdf("Awaiting assignment"), name="unassigned.pdf", attach_to=first.version.evidence_item)

    def names(query=""):
        return {row["original_name"] for row in client.get(f"/api/processing-jobs{query}").json()}

    assert names("?proceeding=C1") == {"first.pdf"}
    assert names("?proceeding=C2") == {"second.pdf"}
    assert names("?no_case=1") == {"unassigned.pdf"}
    assert names() == {"first.pdf", "second.pdf", "unassigned.pdf"}


def test_correspondence_inbox_scopes_attachment_flag_to_visible_child_version(client, user, cases):
    parent = imp(user, pdf("Container"), cases["C1"], "mail.pdf", area="correspondence")
    child = imp(user, pdf("Attached version"), cases["C2"], "attached.pdf")
    imp_shared(user, pdf("Other version"), cases["C1"], "different.pdf", child.version.evidence_item)
    FamilyLink.objects.create(
        parent_version=parent.version, child_item=child.version.evidence_item, child_version=child.version,
        child_acquisition=child.acquisition, role=FamilyLink.Role.ATTACHMENT, locator="1.2",
        filename="attached.pdf",
    )

    def has_attachments(query=""):
        rows = client.get(f"/api/inbox?correspondence=1&item_id={parent.acquisition.pk}{query}").json()["results"]
        row, = rows
        return row["has_attachments"]

    assert has_attachments()
    assert not has_attachments("&proceeding=C1")
    grant(child.acquisition, cases["C1"])
    assert has_attachments("&proceeding=C1")

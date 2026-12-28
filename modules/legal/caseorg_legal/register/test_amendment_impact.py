"""A comparison rechecks actual receipt access without touching accepted uses."""

from django.utils import timezone

from caseorg_core.cases.models import ClaimIssue, ProceedingParty
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, user  # noqa: F401
from caseorg_legal.analysis.models import ElementProposition, FactualProposition
from caseorg_legal.analysis.test_evidence_matching import _search, receipt_case  # noqa: F401
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.binders.models import Binder, BinderEdition, BinderLeaf, BinderPlacement

from .amendment_impact import paragraph_impact, register_paragraph_impact
from .models import (
    DocumentClass,
    DocumentFamily,
    DocumentFamilyVersion,
    DocumentType,
    ParagraphAnchor,
    ParagraphClaimLink,
    ResponseMatch,
    ReviewQueueItem,
)


def _make_family(user, proceeding, display_label):
    doc_type, _ = DocumentType.objects.get_or_create(
        code="notice-of-civil-claim",
        defaults={"name": "Notice of Civil Claim", "home_class": DocumentClass.PLEADINGS, "is_pleading": True},
    )
    return DocumentFamily.objects.create(
        proceeding=proceeding,
        doc_type=doc_type,
        home_class=DocumentClass.PLEADINGS,
        display_label=display_label,
        created_by=user,
    )


def _freeze_anchor_in_binder(user, proceeding, anchor):
    binder = Binder.objects.create(proceeding=proceeding, title="Trial Brief", created_by=user)
    edition = BinderEdition.objects.create(
        binder=binder,
        number=1,
        status=BinderEdition.Status.DRAFT,
    )
    leaf = BinderLeaf.objects.create(
        edition=edition,
        volume=1,
        tab="1",
        leaf=1,
        printed_label="1",
        kind=BinderLeaf.Kind.SOURCE,
        version=anchor.version,
        source_page=1,
    )
    BinderPlacement.objects.create(
        edition=edition,
        leaf=leaf,
        anchor=anchor,
        version=anchor.version,
        page_start=1,
        page_end=1,
    )
    edition.status = BinderEdition.Status.FROZEN
    edition.frozen_at = timezone.now()
    edition.frozen_by = user
    edition.manifest = {"pages": 1}
    edition.manifest_sha256 = "a" * 64
    edition.save(update_fields=["status", "frozen_at", "frozen_by", "manifest", "manifest_sha256"])
    return edition


def test_impact_by_paragraph_rechecks_copy_and_keeps_history(user, client, receipt_case):
    fact = FactualProposition.objects.get(proceeding=receipt_case, local_id="P1709")
    make_source(user, receipt_case, "EV-4521", [("R-1709 credited at 11:32.", "embedded")])
    candidate = _search(client)["candidates"][0]
    accept = f"/api/proceedings/C1/ai/proposals/{candidate['proposal_id']}/accept"
    assert client.post(accept, {}, format="json").status_code == 200
    use = EvidenceUse.objects.get(proposition=fact)
    before = paragraph_impact(user, receipt_case, {fact.paragraph_id})[fact.paragraph_id]
    assert [(row["fact"], row["uses"]) for row in before] == [("P1708", 0), ("P1709", 1)]
    assert paragraph_impact(user, receipt_case, set()) == {}
    UseGrant.objects.filter(acquisition=use.acquisition).update(status=UseGrant.Status.REVOKED)
    after = paragraph_impact(user, receipt_case, {fact.paragraph_id})[fact.paragraph_id]
    assert all(row["uses"] == 0 and row["frozen_editions"] == 0 for row in after)
    assert EvidenceUse.objects.get(pk=use.pk).anchor_id == use.anchor_id


def test_register_native_impact_and_split_selective_propagation(user, client, receipt_case):
    fact = FactualProposition.objects.get(proceeding=receipt_case, local_id="P1709")
    make_source(user, receipt_case, "EV-4521", [("R-1709 credited at 11:32.", "embedded")])
    candidate = _search(client)["candidates"][0]
    assert client.post(f"/api/proceedings/C1/ai/proposals/{candidate['proposal_id']}/accept", {}, format="json").status_code == 200
    use = EvidenceUse.objects.get(proposition=fact)
    edition = _freeze_anchor_in_binder(user, receipt_case, use.anchor)

    c1 = ClaimIssue.objects.create(proceeding=receipt_case, local_id="C-SPLIT-1", title="Deposit claim")
    c2 = ClaimIssue.objects.create(proceeding=receipt_case, local_id="C-SPLIT-2", title="Interest claim")
    c3 = ClaimIssue.objects.create(proceeding=receipt_case, local_id="C-SPLIT-3", title="Fee claim")
    ElementProposition.objects.create(claim=c1, proposition=fact, created_by=user)

    fam = _make_family(user, receipt_case, "Notice of Civil Claim")
    v1 = DocumentFamilyVersion.objects.create(
        family=fam, version_number=1, status=DocumentFamilyVersion.Status.ACTIVE, is_current=True, created_by=user
    )
    v2 = DocumentFamilyVersion.objects.create(
        family=fam, version_number=2, status=DocumentFamilyVersion.Status.PROPOSED, predecessor=v1, created_by=user
    )
    old_p = ParagraphAnchor.objects.create(
        family_version=v1, part="Part 1", label="10", order=1,
        text="Deposit R-1709 was paid with interest and fees.", created_by=user,
    )
    new_a = ParagraphAnchor.objects.create(
        family_version=v2, part="Part 1", label="10(a)", order=1,
        text="Deposit R-1709 was paid.", created_by=user,
    )
    new_b = ParagraphAnchor.objects.create(
        family_version=v2, part="Part 1", label="10(b)", order=2,
        text="Interest accrued on deposit R-1709.", created_by=user,
    )
    for claim in (c1, c2, c3):
        ParagraphClaimLink.objects.create(paragraph=old_p, claim=claim, created_by=user)

    defendant = ProceedingParty.objects.filter(proceeding=receipt_case).first()
    assert defendant is not None
    ResponseMatch.objects.create(
        source_paragraph=old_p, responding_party=defendant,
        stance=ResponseMatch.Stance.DENIES, reviewed_by=user,
    )

    # 1. Register-native paragraph (pleading_paragraph_id is None) gets live, policy-checked impact + frozen edition count.
    impact = register_paragraph_impact(user, receipt_case, [old_p])[old_p.id]
    assert impact == [{"fact": "P1709", "uses": 1, "frozen_editions": 1}]

    cmp_res = client.get(f"/api/proceedings/C1/documents/{fam.id}/compare?from_version_id={v1.id}&to_version_id={v2.id}")
    assert cmp_res.status_code == 200
    old_impacts = [m["old_paragraph"]["impact"] for m in cmp_res.data["mappings"] if m["old_paragraph_id"] == old_p.id]
    assert old_impacts and old_impacts[0] == [{"fact": "P1709", "uses": 1, "frozen_editions": 1}]

    # 2. Invalid carry_claim_ids rejected cleanly.
    bad = client.post(
        f"/api/proceedings/C1/documents/{fam.id}/compare/confirm",
        {
            "from_version_id": v1.id,
            "to_version_id": v2.id,
            "mappings": [{"old_paragraph_id": old_p.id, "new_paragraph_id": new_a.id, "kind": "split", "carry_claim_ids": [999999]}],
        },
        format="json",
    )
    assert bad.status_code == 400

    # 3. Selective 1-to-N routing across split children + orphan tracking + response & frozen binder review items.
    res = client.post(
        f"/api/proceedings/C1/documents/{fam.id}/compare/confirm",
        {
            "from_version_id": v1.id,
            "to_version_id": v2.id,
            "mappings": [
                {"old_paragraph_id": old_p.id, "new_paragraph_id": new_a.id, "kind": "split", "carry_claim_ids": [c1.id]},
                {"old_paragraph_id": old_p.id, "new_paragraph_id": new_b.id, "kind": "split", "carry_claim_ids": [c2.id]},
            ],
        },
        format="json",
    )
    assert res.status_code == 200
    assert list(ParagraphClaimLink.objects.filter(paragraph=new_a).values_list("claim_id", flat=True)) == [c1.id]
    assert list(ParagraphClaimLink.objects.filter(paragraph=new_b).values_list("claim_id", flat=True)) == [c2.id]
    # Historical links on from_version are never mutated or deleted.
    assert set(ParagraphClaimLink.objects.filter(paragraph=old_p).values_list("claim_id", flat=True)) == {c1.id, c2.id, c3.id}

    prop = res.data["propagation"]
    assert prop["carried_claim_links"] == 2
    assert prop["affected_frozen_editions"] == 1
    assert prop["split_groups"] == [{
        "old_paragraph_id": old_p.id,
        "old_label": "¶ 10",
        "target_labels": ["¶ 10(a)", "¶ 10(b)"],
        "carried_claims": ["C-SPLIT-1", "C-SPLIT-2"],
        "orphaned_claims": ["C-SPLIT-3"],
    }]

    items = list(ReviewQueueItem.objects.filter(family=fam))
    allegation_details = [i.detail for i in items if i.category == ReviewQueueItem.Category.ALLEGATION]
    assert any("Split group: ¶ 10 → ¶ 10(a), ¶ 10(b)." in d and "C-SPLIT-3" in d for d in allegation_details)
    response_details = [i.detail for i in items if i.category == ReviewQueueItem.Category.RESPONSE]
    assert any("¶ 10(a), ¶ 10(b)" in d for d in response_details)
    binder_items = [i for i in items if i.category == ReviewQueueItem.Category.BINDER]
    assert binder_items and "Trial Brief ed. 1" in binder_items[0].detail
    # Frozen edition remains untouched.
    edition.refresh_from_db()
    assert edition.status == BinderEdition.Status.FROZEN


def test_removed_paragraph_dispositions_preserve_history_and_shared_claims(user, client, receipt_case):
    c_orphan = ClaimIssue.objects.create(proceeding=receipt_case, local_id="C-REM-1", title="Orphaned claim")
    c_shared = ClaimIssue.objects.create(proceeding=receipt_case, local_id="C-REM-2", title="Shared claim")
    c_hist = ClaimIssue.objects.create(proceeding=receipt_case, local_id="C-REM-3", title="Historical claim")

    fam = _make_family(user, receipt_case, "Amended Claim")
    v1 = DocumentFamilyVersion.objects.create(
        family=fam, version_number=1, status=DocumentFamilyVersion.Status.ACTIVE, is_current=True, created_by=user
    )
    v2 = DocumentFamilyVersion.objects.create(
        family=fam, version_number=2, status=DocumentFamilyVersion.Status.PROPOSED, predecessor=v1, created_by=user
    )
    p_removed_1 = ParagraphAnchor.objects.create(family_version=v1, label="11", order=1, text="Removed allegation 1.", created_by=user)
    p_kept_old = ParagraphAnchor.objects.create(family_version=v1, label="12", order=2, text="Kept allegation.", created_by=user)
    p_removed_2 = ParagraphAnchor.objects.create(family_version=v1, label="13", order=3, text="Removed allegation 2.", created_by=user)
    p_kept_new = ParagraphAnchor.objects.create(family_version=v2, label="12", order=1, text="Kept allegation.", created_by=user)

    ParagraphClaimLink.objects.create(paragraph=p_removed_1, claim=c_orphan, created_by=user)
    ParagraphClaimLink.objects.create(paragraph=p_removed_1, claim=c_shared, created_by=user)
    ParagraphClaimLink.objects.create(paragraph=p_kept_old, claim=c_shared, created_by=user)
    ParagraphClaimLink.objects.create(paragraph=p_removed_2, claim=c_hist, created_by=user)

    res = client.post(
        f"/api/proceedings/C1/documents/{fam.id}/compare/confirm",
        {
            "from_version_id": v1.id,
            "to_version_id": v2.id,
            "mappings": [
                {
                    "old_paragraph_id": p_removed_1.id,
                    "new_paragraph_id": None,
                    "kind": "removed",
                    "carry_links": False,
                    "removed_disposition": "withdraw_orphaned_claims",
                },
                {
                    "old_paragraph_id": p_kept_old.id,
                    "new_paragraph_id": p_kept_new.id,
                    "kind": "unchanged",
                    "carry_links": True,
                },
                {
                    "old_paragraph_id": p_removed_2.id,
                    "new_paragraph_id": None,
                    "kind": "removed",
                    "carry_links": False,
                    "removed_disposition": "retain_historical",
                },
            ],
        },
        format="json",
    )
    assert res.status_code == 200

    c_orphan.refresh_from_db()
    c_shared.refresh_from_db()
    c_hist.refresh_from_db()
    assert c_orphan.status == ClaimIssue.Status.WITHDRAWN
    assert c_shared.status == ClaimIssue.Status.OPEN
    assert c_hist.status == ClaimIssue.Status.OPEN

    # Historical links on v1 remain intact.
    assert set(ParagraphClaimLink.objects.filter(paragraph=p_removed_1).values_list("claim_id", flat=True)) == {c_orphan.id, c_shared.id}
    assert list(ParagraphClaimLink.objects.filter(paragraph=p_removed_2).values_list("claim_id", flat=True)) == [c_hist.id]

    # Retain-historical review item is resolved as RETAINED_HISTORICAL.
    rem2_item = ReviewQueueItem.objects.get(mapping__old_paragraph=p_removed_2, category=ReviewQueueItem.Category.ALLEGATION)
    assert rem2_item.status == ReviewQueueItem.Status.RETAINED_HISTORICAL

    removed_summary = {row["old_paragraph_id"]: row for row in res.data["propagation"]["removed_paragraphs"]}
    assert removed_summary[p_removed_1.id]["withdrawn_claims"] == ["C-REM-1"]
    assert removed_summary[p_removed_1.id]["retained_elsewhere_claims"] == ["C-REM-2"]
    assert removed_summary[p_removed_2.id]["orphaned_claims"] == ["C-REM-3"]

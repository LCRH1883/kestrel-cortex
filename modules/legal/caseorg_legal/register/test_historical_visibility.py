"""The historical register shows only records and files that this case may see."""

from datetime import date

import pytest

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, user  # noqa: F401
from caseorg_legal.analysis.models import ElementProposition, FactualProposition
from caseorg_legal.analysis.test_evidence_matching import _search, receipt_case  # noqa: F401
from caseorg_legal.arguments.models import EvidenceUse

from .models import (
    DocumentClass,
    DocumentFamily,
    DocumentFamilyVersion,
    ParagraphAnchor,
    ParagraphClaimLink,
    ProceduralEvent,
    VersionFile,
)
from .test_amendment_impact import _freeze_anchor_in_binder
from .test_historical_shared import _doc_type, _make_evidence_version


@pytest.mark.django_db
def test_revoked_use_grant_zeroes_impact_and_hides_restricted_family_without_mutating_history(
    user, client, receipt_case
):
    fact = FactualProposition.objects.get(proceeding=receipt_case, local_id="P1709")
    make_source(user, receipt_case, "EV-4521", [("R-1709 credited at 11:32.", "embedded")])
    candidate = _search(client)["candidates"][0]
    assert client.post(
        f"/api/proceedings/C1/ai/proposals/{candidate['proposal_id']}/accept", {}, format="json"
    ).status_code == 200
    use = EvidenceUse.objects.get(proposition=fact)
    _freeze_anchor_in_binder(user, receipt_case, use.anchor)

    claim = ClaimIssue.objects.create(proceeding=receipt_case, local_id="C-IMPACT", title="Receipt claim")
    ElementProposition.objects.create(claim=claim, proposition=fact, created_by=user)

    nocc_type = _doc_type("notice-of-civil-claim", "Notice of Civil Claim")
    fam = DocumentFamily.objects.create(
        proceeding=receipt_case, doc_type=nocc_type, home_class=DocumentClass.PLEADINGS,
        display_label="Claim With Evidence Impact", created_by=user,
    )
    v1 = DocumentFamilyVersion.objects.create(
        family=fam, version_number=1, meaningful_date=date(2025, 1, 10),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )
    para = ParagraphAnchor.objects.create(
        family_version=v1, part="Part 1", label="5", order=1,
        text="Deposit R-1709 was credited.", created_by=user,
    )
    ParagraphClaimLink.objects.create(paragraph=para, claim=claim, created_by=user)

    # Also create a second family backed by a restricted (revoked grant) DocumentVersion.
    restricted_dv, restricted_acq, _ = _make_evidence_version(
        user, receipt_case, "EV-HIDDEN-1", grant_status=UseGrant.Status.REVOKED
    )
    hidden_fam = DocumentFamily.objects.create(
        proceeding=receipt_case, doc_type=nocc_type, home_class=DocumentClass.PLEADINGS,
        display_label="Revoked Filing", created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=hidden_fam, version_number=1, document_version=restricted_dv, acquisition=restricted_acq,
        meaningful_date=date(2025, 1, 12), date_kind=DocumentFamilyVersion.DateKind.FILED,
        status=DocumentFamilyVersion.Status.ACTIVE, is_current=True, created_by=user,
    )

    # Before revoking evidence grant: impact shows 1 use and 1 frozen edition; hidden family is never leaked.
    before = client.get(f"/api/proceedings/C1/register/as-of?date=2025-02-01")
    assert before.status_code == 200
    all_returned_ids = {
        f["id"]
        for bucket in ("families", "undated_families", "not_yet_existed_families")
        for f in before.data[bucket]
    }
    assert hidden_fam.id not in all_returned_ids
    assert client.get(f"/api/proceedings/C1/documents/{hidden_fam.id}/as-of?date=2025-02-01").status_code == 404

    fam_before = {f["id"]: f for f in before.data["families"]}[fam.id]
    assert fam_before["paragraphs"][0]["impact"] == [{"fact": "P1709", "uses": 1, "frozen_editions": 1}]

    # Revoke UseGrant on the evidence acquisition: impact zeroes out immediately without mutating EvidenceUse.
    UseGrant.objects.filter(acquisition=use.acquisition).update(status=UseGrant.Status.REVOKED)
    after = client.get(f"/api/proceedings/C1/documents/{fam.id}/as-of?date=2025-02-01")
    assert after.status_code == 200
    assert after.data["family"]["paragraphs"][0]["impact"] == [{"fact": "P1709", "uses": 0, "frozen_editions": 0}]
    # Historical EvidenceUse and ParagraphClaimLink remain intact.
    assert EvidenceUse.objects.get(pk=use.pk).anchor_id == use.anchor_id
    assert ParagraphClaimLink.objects.filter(paragraph=para, claim=claim).exists()


@pytest.mark.django_db
def test_related_children_as_of_excludes_post_dated_undated_and_invisible_children(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTREL", court="BCSC", court_file_number="S-251501", title="Related Children Case"
    )
    dt_app = _doc_type("notice_of_application", "Notice of Application", home_class=DocumentClass.APPLICATIONS, is_pleading=False)
    dt_ord = _doc_type("order", "Order", home_class=DocumentClass.DECISIONS, is_pleading=False)

    app_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_app, home_class=DocumentClass.APPLICATIONS,
        display_label="Application for Production", branch=DocumentFamily.Branch.APPLICATION, created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=app_fam, version_number=1, meaningful_date=date(2025, 2, 10),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )

    order_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_ord, home_class=DocumentClass.DECISIONS,
        display_label="Production Order", branch=DocumentFamily.Branch.APPLICATION,
        related_family=app_fam, created_by=user,
    )
    order_v1 = DocumentFamilyVersion.objects.create(
        family=order_fam, version_number=1, meaningful_date=date(2025, 3, 20),
        date_kind=DocumentFamilyVersion.DateKind.PRONOUNCED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )

    # Invisible child (revoked grant) pronounced earlier (Feb 15) must never leak
    revoked_dv, revoked_acq, _ = _make_evidence_version(
        user, proceeding, "EV-ORD-HIDDEN", grant_status=UseGrant.Status.REVOKED
    )
    hidden_order = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_ord, home_class=DocumentClass.DECISIONS,
        display_label="Sealed Restricted Order", branch=DocumentFamily.Branch.APPLICATION,
        related_family=app_fam, created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=hidden_order, version_number=1, document_version=revoked_dv, acquisition=revoked_acq,
        meaningful_date=date(2025, 2, 15), date_kind=DocumentFamilyVersion.DateKind.PRONOUNCED,
        status=DocumentFamilyVersion.Status.ACTIVE, is_current=True, created_by=user,
    )

    # Undated child must never be assumed operative
    undated_order = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_ord, home_class=DocumentClass.DECISIONS,
        display_label="Undated Draft Order", branch=DocumentFamily.Branch.APPLICATION,
        related_family=app_fam, created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=undated_order, version_number=1, meaningful_date=None,
        date_kind=DocumentFamilyVersion.DateKind.UNKNOWN, status=DocumentFamilyVersion.Status.ACTIVE,
        created_by=user,
    )

    # As of Mar 1: Application is operative; Mar 20 Order did not exist yet -> related_children_as_of is empty
    mar1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01")
    assert mar1.status_code == 200
    app_mar1 = {f["id"]: f for f in mar1.data["families"]}[app_fam.id]
    assert app_mar1["related_children_as_of"] == []

    # As of Apr 1: visible Order is now operative and linked; hidden & undated children stay excluded
    apr1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-04-01")
    assert apr1.status_code == 200
    app_apr1 = {f["id"]: f for f in apr1.data["families"]}[app_fam.id]
    assert len(app_apr1["related_children_as_of"]) == 1
    child = app_apr1["related_children_as_of"][0]
    assert child["id"] == order_fam.id
    assert child["display_label"] == "Production Order"
    assert child["operative_version_id"] == order_v1.id
    assert child["operative_version_date"] == "2025-03-20"

    # Single-family endpoint also populates related_children_as_of accurately
    single_mar1 = client.get(f"/api/proceedings/{proceeding.code}/documents/{app_fam.id}/as-of?date=2025-03-01")
    assert single_mar1.status_code == 200
    assert single_mar1.data["family"]["related_children_as_of"] == []

    single_apr1 = client.get(f"/api/proceedings/{proceeding.code}/documents/{app_fam.id}/as-of?date=2025-04-01")
    assert single_apr1.status_code == 200
    assert [c["id"] for c in single_apr1.data["family"]["related_children_as_of"]] == [order_fam.id]


@pytest.mark.django_db
def test_operative_version_files_enforce_scope_visibility(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTVF", court="BCSC", court_file_number="S-251502", title="Version Files Case"
    )
    dt = _doc_type("nocc", "Notice of Civil Claim")
    fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt, home_class=DocumentClass.PLEADINGS,
        display_label="NOCC With Attachments", created_by=user,
    )
    v1 = DocumentFamilyVersion.objects.create(
        family=fam, version_number=1, meaningful_date=date(2025, 1, 15),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )
    dv_vis, acq_vis, _ = _make_evidence_version(user, proceeding, "EV-VF-VISIBLE", grant_status=UseGrant.Status.APPROVED)
    dv_hid, _, _ = _make_evidence_version(user, proceeding, "EV-VF-HIDDEN", grant_status=UseGrant.Status.REVOKED)

    vf_vis = VersionFile.objects.create(
        family_version=v1, evidence_item=dv_vis.evidence_item,
        kind=VersionFile.Kind.STAMPED_COPY, note="Court stamped copy", created_by=user,
    )
    VersionFile.objects.create(
        family_version=v1, evidence_item=dv_hid.evidence_item,
        kind=VersionFile.Kind.BLACKLINE, note="Restricted blackline", created_by=user,
    )

    before = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-02-01")
    assert before.status_code == 200
    op_v = before.data["families"][0]["operative_version"]
    assert op_v["version_files"] == [{
        "id": vf_vis.id,
        "evidence_item_id": dv_vis.evidence_item_id,
        "evidence_label": "EV-VF-VISIBLE",
        "kind": VersionFile.Kind.STAMPED_COPY,
        "kind_label": "Registry-stamped copy",
        "note": "Court stamped copy",
    }]

    # Revoking the grant immediately hides the VersionFile on the next read
    UseGrant.objects.filter(acquisition=acq_vis).update(status=UseGrant.Status.REVOKED)
    after = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-02-01")
    assert after.status_code == 200
    assert after.data["families"][0]["operative_version"]["version_files"] == []


@pytest.mark.django_db
def test_proceeding_level_unattached_events_reconstructed_by_date_and_scope(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTPE", court="BCSC", court_file_number="S-251503", title="Proceeding Events Case"
    )
    dt = _doc_type("nocc", "Notice of Civil Claim")
    fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt, home_class=DocumentClass.PLEADINGS,
        display_label="NOCC", branch=DocumentFamily.Branch.MAIN, created_by=user,
    )
    v1 = DocumentFamilyVersion.objects.create(
        family=fam, version_number=1, meaningful_date=date(2025, 1, 10),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )
    ProceduralEvent.objects.create(
        proceeding=proceeding, family=fam, family_version=v1,
        event_kind=ProceduralEvent.Kind.FILED, event_date=date(2025, 1, 10),
        title="NOCC filed", recorded_by=user,
    )

    revoked_proof_dv, _, _ = _make_evidence_version(
        user, proceeding, "EV-PE-PROOF-HIDDEN", grant_status=UseGrant.Status.REVOKED
    )
    ev_feb = ProceduralEvent.objects.create(
        proceeding=proceeding, family=None,
        event_kind=ProceduralEvent.Kind.HEARD, event_date=date(2025, 2, 5),
        title="Case Planning Conference", proof_version=revoked_proof_dv, recorded_by=user,
    )
    ev_apr = ProceduralEvent.objects.create(
        proceeding=proceeding, family=None,
        event_kind=ProceduralEvent.Kind.DIRECTION, event_date=date(2025, 4, 10),
        title="Trial Management Direction", recorded_by=user,
    )
    ProceduralEvent.objects.create(
        proceeding=proceeding, family=None,
        event_kind=ProceduralEvent.Kind.NOTE, event_date=None,
        title="Undated Proceeding Note", recorded_by=user,
    )

    jan20 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-01-20")
    assert jan20.status_code == 200
    assert jan20.data["proceeding_events"] == []
    assert jan20.data["summary"]["proceeding_event_count"] == 0
    assert jan20.data["summary"]["as_of_event_count"] == 1

    mar1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01")
    assert mar1.status_code == 200
    assert [e["id"] for e in mar1.data["proceeding_events"]] == [ev_feb.id]
    assert mar1.data["proceeding_events"][0]["proof"] is None  # revoked proof not leaked
    assert mar1.data["summary"]["proceeding_event_count"] == 1
    assert mar1.data["summary"]["as_of_event_count"] == 2

    apr15 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-04-15")
    assert apr15.status_code == 200
    assert [e["id"] for e in apr15.data["proceeding_events"]] == [ev_feb.id, ev_apr.id]
    assert apr15.data["summary"]["proceeding_event_count"] == 2
    assert apr15.data["summary"]["as_of_event_count"] == 3

    # Branch-filtered and single-family calls do not include proceeding-wide unattached events
    branch_res = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-04-15&branch=main")
    assert branch_res.status_code == 200
    assert branch_res.data["proceeding_events"] == []
    assert branch_res.data["summary"]["proceeding_event_count"] == 0

    single_res = client.get(f"/api/proceedings/{proceeding.code}/documents/{fam.id}/as-of?date=2025-04-15")
    assert single_res.status_code == 200
    assert single_res.data["proceeding_events"] == []

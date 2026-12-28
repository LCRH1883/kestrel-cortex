"""The register on past dates while a pleading goes through three versions."""

from datetime import date

import pytest

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .models import (
    DocumentClass,
    DocumentFamily,
    DocumentFamilyVersion,
    ParagraphAnchor,
    ParagraphClaimLink,
    ProceduralEvent,
    ResponseMatch,
)
from .test_historical_shared import _doc_type


def _build_three_version_chain(user, client, proceeding: Proceeding):
    """Build v1 (Jan 10) -> v2 (Mar 15, split + removed) -> v3 (May 1), plus early & post-dated responses."""
    plaintiff_party = Party.objects.create(name="Pat Plaintiff", short_name="Pat")
    def1_party = Party.objects.create(name="Dana Defendant", short_name="Dana")
    def2_party = Party.objects.create(name="Evan Defendant", short_name="Evan")
    pp_plaintiff = ProceedingParty.objects.create(
        proceeding=proceeding, party=plaintiff_party, role=ProceedingParty.Role.PLAINTIFF
    )
    pp_def1 = ProceedingParty.objects.create(
        proceeding=proceeding, party=def1_party, role=ProceedingParty.Role.DEFENDANT
    )
    pp_def2 = ProceedingParty.objects.create(
        proceeding=proceeding, party=def2_party, role=ProceedingParty.Role.DEFENDANT
    )

    nocc_type = _doc_type("nocc", "Notice of Civil Claim")
    resp_type = _doc_type("response_civil_claim", "Response to Civil Claim")

    fam = DocumentFamily.objects.create(
        proceeding=proceeding,
        doc_type=nocc_type,
        home_class=DocumentClass.PLEADINGS,
        display_label="Notice of Civil Claim",
        party=pp_plaintiff,
        created_by=user,
    )

    v1 = DocumentFamilyVersion.objects.create(
        family=fam,
        version_number=1,
        role=DocumentFamilyVersion.Role.PRIMARY_TEXT,
        meaningful_date=date(2025, 1, 10),
        date_kind=DocumentFamilyVersion.DateKind.FILED,
        status=DocumentFamilyVersion.Status.SUPERSEDED,
        is_current=False,
        created_by=user,
    )
    v2 = DocumentFamilyVersion.objects.create(
        family=fam,
        version_number=2,
        role=DocumentFamilyVersion.Role.AMENDED,
        predecessor=v1,
        meaningful_date=date(2025, 3, 15),
        date_kind=DocumentFamilyVersion.DateKind.FILED,
        status=DocumentFamilyVersion.Status.SUPERSEDED,
        is_current=False,
        created_by=user,
    )
    v3 = DocumentFamilyVersion.objects.create(
        family=fam,
        version_number=3,
        role=DocumentFamilyVersion.Role.AMENDED,
        predecessor=v2,
        meaningful_date=date(2025, 5, 1),
        date_kind=DocumentFamilyVersion.DateKind.FILED,
        status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True,
        created_by=user,
    )

    ProceduralEvent.objects.create(
        proceeding=proceeding, family=fam, family_version=v1,
        event_kind=ProceduralEvent.Kind.FILED, event_date=date(2025, 1, 10),
        title="Original NOCC filed", recorded_by=user,
    )
    ProceduralEvent.objects.create(
        proceeding=proceeding, family=fam, family_version=v2,
        event_kind=ProceduralEvent.Kind.FILED, event_date=date(2025, 3, 15),
        title="Amended NOCC filed", recorded_by=user,
    )
    ProceduralEvent.objects.create(
        proceeding=proceeding, family=fam, family_version=v3,
        event_kind=ProceduralEvent.Kind.FILED, event_date=date(2025, 5, 1),
        title="Further Amended NOCC filed", recorded_by=user,
    )

    c1 = ClaimIssue.objects.create(proceeding=proceeding, local_id="C1", title="Deposit claim", order=1)
    c2 = ClaimIssue.objects.create(proceeding=proceeding, local_id="C2", title="Interest claim", order=2)
    c3 = ClaimIssue.objects.create(proceeding=proceeding, local_id="C3", title="Fee claim (split orphan)", order=3)
    c4 = ClaimIssue.objects.create(proceeding=proceeding, local_id="C4", title="Withdrawn claim", order=4)
    c5 = ClaimIssue.objects.create(proceeding=proceeding, local_id="C5", title="Continuing claim", order=5)

    # v1 paragraphs: ¶10 (C1, C2, C3), ¶11 (C4), ¶12 (C5)
    v1_p10 = ParagraphAnchor.objects.create(
        family_version=v1, part="Part 1", label="10", order=1,
        text="Deposit was paid with interest and administrative fees.", created_by=user,
    )
    v1_p11 = ParagraphAnchor.objects.create(
        family_version=v1, part="Part 1", label="11", order=2,
        text="Defendant also breached the secondary covenant.", created_by=user,
    )
    v1_p12 = ParagraphAnchor.objects.create(
        family_version=v1, part="Part 1", label="12", order=3,
        text="Plaintiff suffered general damages.", created_by=user,
    )
    for claim in (c1, c2, c3):
        ParagraphClaimLink.objects.create(paragraph=v1_p10, claim=claim, created_by=user)
    ParagraphClaimLink.objects.create(paragraph=v1_p11, claim=c4, created_by=user)
    ParagraphClaimLink.objects.create(paragraph=v1_p12, claim=c5, created_by=user)

    # v2 paragraphs: ¶10(a), ¶10(b) (split from v1 ¶10), ¶12 (unchanged from v1 ¶12); v1 ¶11 removed.
    v2_p10a = ParagraphAnchor.objects.create(
        family_version=v2, part="Part 1", label="10(a)", order=1,
        text="Deposit was paid.", created_by=user,
    )
    v2_p10b = ParagraphAnchor.objects.create(
        family_version=v2, part="Part 1", label="10(b)", order=2,
        text="Interest accrued on the deposit.", created_by=user,
    )
    v2_p12 = ParagraphAnchor.objects.create(
        family_version=v2, part="Part 1", label="12", order=3,
        text="Plaintiff suffered general damages.", created_by=user,
    )

    # Confirm v1 -> v2 comparison via API (carries C1 -> 10(a), C2 -> 10(b), orphans C3, withdraws C4, carries C5).
    confirm_v2 = client.post(
        f"/api/proceedings/{proceeding.code}/documents/{fam.id}/compare/confirm",
        {
            "from_version_id": v1.id,
            "to_version_id": v2.id,
            "mappings": [
                {"old_paragraph_id": v1_p10.id, "new_paragraph_id": v2_p10a.id, "kind": "split", "carry_claim_ids": [c1.id]},
                {"old_paragraph_id": v1_p10.id, "new_paragraph_id": v2_p10b.id, "kind": "split", "carry_claim_ids": [c2.id]},
                {
                    "old_paragraph_id": v1_p11.id,
                    "new_paragraph_id": None,
                    "kind": "removed",
                    "carry_links": False,
                    "removed_disposition": "withdraw_orphaned_claims",
                },
                {"old_paragraph_id": v1_p12.id, "new_paragraph_id": v2_p12.id, "kind": "unchanged", "carry_links": True},
            ],
        },
        format="json",
    )
    assert confirm_v2.status_code == 200, confirm_v2.data

    # v3 paragraphs: ¶10(a) unchanged, ¶10(b) unchanged, ¶12 changed, ¶13 added.
    v3_p10a = ParagraphAnchor.objects.create(
        family_version=v3, part="Part 1", label="10(a)", order=1, text="Deposit was paid.", created_by=user
    )
    v3_p10b = ParagraphAnchor.objects.create(
        family_version=v3, part="Part 1", label="10(b)", order=2, text="Interest accrued on the deposit.", created_by=user
    )
    v3_p12 = ParagraphAnchor.objects.create(
        family_version=v3, part="Part 1", label="12", order=3,
        text="Plaintiff suffered general and special damages.", created_by=user,
    )
    v3_p13 = ParagraphAnchor.objects.create(
        family_version=v3, part="Part 1", label="13", order=4,
        text="Plaintiff claims pre-judgment interest.", created_by=user,
    )
    confirm_v3 = client.post(
        f"/api/proceedings/{proceeding.code}/documents/{fam.id}/compare/confirm",
        {
            "from_version_id": v2.id,
            "to_version_id": v3.id,
            "mappings": [
                {"old_paragraph_id": v2_p10a.id, "new_paragraph_id": v3_p10a.id, "kind": "unchanged", "carry_links": True},
                {"old_paragraph_id": v2_p10b.id, "new_paragraph_id": v3_p10b.id, "kind": "unchanged", "carry_links": True},
                {"old_paragraph_id": v2_p12.id, "new_paragraph_id": v3_p12.id, "kind": "changed", "carry_links": True},
                {"old_paragraph_id": None, "new_paragraph_id": v3_p13.id, "kind": "added", "carry_links": False},
            ],
        },
        format="json",
    )
    assert confirm_v3.status_code == 200, confirm_v3.data

    # Early Response (Jan 20 <= Feb 1) by Dana Defendant answering v1 ¶10
    resp_early_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=resp_type, home_class=DocumentClass.PLEADINGS,
        display_label="Dana's Response to Civil Claim", party=pp_def1, related_family=fam, created_by=user,
    )
    resp_early_v1 = DocumentFamilyVersion.objects.create(
        family=resp_early_fam, version_number=1, meaningful_date=date(2025, 1, 20),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )
    resp_early_p1 = ParagraphAnchor.objects.create(
        family_version=resp_early_v1, part="Part 1", label="1", order=1,
        text="Dana denies paragraph 10.", created_by=user,
    )
    ResponseMatch.objects.create(
        source_paragraph=v1_p10, responding_paragraph=resp_early_p1, responding_party=pp_def1,
        stance=ResponseMatch.Stance.DENIES, reviewed_by=user,
    )

    # Post-dated Response (Mar 20 > Feb 1) by Evan Defendant also attached to v1 ¶10
    resp_late_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=resp_type, home_class=DocumentClass.PLEADINGS,
        display_label="Evan's Late Response", party=pp_def2, related_family=fam, created_by=user,
    )
    resp_late_v1 = DocumentFamilyVersion.objects.create(
        family=resp_late_fam, version_number=1, meaningful_date=date(2025, 3, 20),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )
    resp_late_p1 = ParagraphAnchor.objects.create(
        family_version=resp_late_v1, part="Part 1", label="4", order=1,
        text="Evan admits paragraph 10 in part.", created_by=user,
    )
    ResponseMatch.objects.create(
        source_paragraph=v1_p10, responding_paragraph=resp_late_p1, responding_party=pp_def2,
        stance=ResponseMatch.Stance.PARTLY, reviewed_by=user,
    )

    return {
        "fam": fam, "v1": v1, "v2": v2, "v3": v3,
        "v1_p10": v1_p10, "v1_p11": v1_p11, "v1_p12": v1_p12,
        "v2_p10a": v2_p10a, "v2_p10b": v2_p10b, "v2_p12": v2_p12,
        "v3_p12": v3_p12, "v3_p13": v3_p13,
        "c1": c1, "c2": c2, "c3": c3, "c4": c4, "c5": c5,
        "resp_early_fam": resp_early_fam, "resp_late_fam": resp_late_fam,
    }


@pytest.mark.django_db
def test_multiversion_historical_reconstruction_feb_apr_jun_and_pre_filing(user, client):
    proceeding = Proceeding.objects.create(code="HIST1", court="BCSC", court_file_number="S-251001", title="History Case")
    ctx = _build_three_version_chain(user, client, proceeding)
    fam = ctx["fam"]

    # Before Jan 10: family did not yet exist
    jan1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-01-01")
    assert jan1.status_code == 200
    assert jan1.data["families"] == []
    assert jan1.data["claims_as_of"] == []
    not_yet_by_id = {f["id"]: f for f in jan1.data["not_yet_existed_families"]}
    assert fam.id in not_yet_by_id
    assert not_yet_by_id[fam.id]["status"] == "not_yet_existed"
    assert not_yet_by_id[fam.id]["earliest_known_date"] == "2025-01-10"

    # As of Feb 1: v1 operative, v1 paragraphs, v1 claims (including C4 later withdrawn & C3 later orphaned),
    # forward lineage to v2 split/removal, excludes Mar 15/May 1 events and excludes Mar 20 post-dated response.
    feb1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-02-01")
    assert feb1.status_code == 200
    data_feb = feb1.data
    assert data_feb["as_of_date"] == "2025-02-01"
    op_by_id = {f["id"]: f for f in data_feb["families"]}
    assert fam.id in op_by_id
    assert ctx["resp_early_fam"].id in op_by_id
    assert ctx["resp_late_fam"].id not in op_by_id  # filed Mar 20 -> in not_yet_existed_families

    nocc_feb = op_by_id[fam.id]
    assert nocc_feb["operative_version"]["id"] == ctx["v1"].id
    assert nocc_feb["operative_version"]["version_number"] == 1
    assert [p["label"] for p in nocc_feb["paragraphs"]] == ["10", "11", "12"]

    p10_feb, p11_feb, p12_feb = nocc_feb["paragraphs"]
    # Backward lineage empty on v1
    assert p10_feb["origin_mappings"] == []
    assert p11_feb["origin_mappings"] == []
    # Forward lineage on v1 ¶10 shows upcoming split into ¶10(a) and ¶10(b)
    assert [(m["kind"], m["new_paragraph_label"], m["to_version_number"]) for m in p10_feb["subsequent_mappings"]] == [
        ("split", "¶ 10(a)", 2),
        ("split", "¶ 10(b)", 2),
    ]
    # Forward lineage on v1 ¶11 shows upcoming removal in v2
    assert [(m["kind"], m["new_paragraph_id"], m["to_version_number"]) for m in p11_feb["subsequent_mappings"]] == [
        ("removed", None, 2),
    ]
    # Responses on v1 ¶10: Jan 20 response is in as_of_responses; Mar 20 response is excluded and marked post-dated
    assert len(p10_feb["as_of_responses"]) == 1
    assert p10_feb["as_of_responses"][0]["responding_party"] == "Dana"
    assert p10_feb["as_of_responses"][0]["effective_as_of"] is True
    assert p10_feb["as_of_responses"][0]["post_dated"] is False
    assert len(p10_feb["post_dated_responses"]) == 1
    assert p10_feb["post_dated_responses"][0]["responding_party"] == "Evan"
    assert p10_feb["post_dated_responses"][0]["effective_as_of"] is False
    assert p10_feb["post_dated_responses"][0]["post_dated"] is True
    assert p10_feb["post_dated_responses"][0]["responding_version_date"] == "2025-03-20"

    # As-of events on NOCC: only Jan 10 (excludes Mar 15 and May 1)
    assert [ev["event_date"] for ev in nocc_feb["events"]] == ["2025-01-10"]

    # Proceeding-level claims_as_of summary as of Feb 1
    claims_feb = {c["local_id"]: c for c in data_feb["claims_as_of"]}
    assert set(claims_feb.keys()) == {"C1", "C2", "C3", "C4", "C5"}
    assert claims_feb["C1"]["later_orphaned"] is False
    assert claims_feb["C1"]["later_withdrawn"] is False
    assert claims_feb["C2"]["later_orphaned"] is False
    assert claims_feb["C3"]["later_orphaned"] is True
    assert claims_feb["C3"]["later_withdrawn"] is False
    assert claims_feb["C3"]["later_orphaned_in"][0]["mapping_kinds"] == ["split"]
    assert claims_feb["C4"]["later_withdrawn"] is True
    assert claims_feb["C4"]["later_orphaned"] is True
    assert claims_feb["C4"]["current_status"] == ClaimIssue.Status.WITHDRAWN
    assert claims_feb["C4"]["later_orphaned_in"][0]["mapping_kinds"] == ["removed"]
    assert claims_feb["C5"]["later_orphaned"] is False

    # Single-family endpoint as of Feb 1 matches
    single_feb = client.get(f"/api/proceedings/{proceeding.code}/documents/{fam.id}/as-of?date=2025-02-01")
    assert single_feb.status_code == 200
    assert single_feb.data["family_id"] == fam.id
    assert single_feb.data["family"]["operative_version"]["id"] == ctx["v1"].id
    assert [p["label"] for p in single_feb.data["family"]["paragraphs"]] == ["10", "11", "12"]

    # As of Apr 1: v2 operative split children with backward origin lineage to v1 ¶10, excluding removed v1 ¶11
    apr1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-04-01")
    assert apr1.status_code == 200
    nocc_apr = {f["id"]: f for f in apr1.data["families"]}[fam.id]
    assert nocc_apr["operative_version"]["id"] == ctx["v2"].id
    assert [p["label"] for p in nocc_apr["paragraphs"]] == ["10(a)", "10(b)", "12"]
    assert all(p["label"] != "11" for p in nocc_apr["paragraphs"])

    p10a_apr, p10b_apr, p12_apr = nocc_apr["paragraphs"]
    assert [(m["kind"], m["old_paragraph_label"], m["from_version_number"]) for m in p10a_apr["origin_mappings"]] == [
        ("split", "¶ 10", 1),
    ]
    assert [(m["kind"], m["old_paragraph_label"], m["from_version_number"]) for m in p10b_apr["origin_mappings"]] == [
        ("split", "¶ 10", 1),
    ]
    assert [(m["kind"], m["to_version_number"], m["new_paragraph_label"]) for m in p12_apr["subsequent_mappings"]] == [
        ("changed", 3, "¶ 12"),
    ]
    # Chronological events up to Apr 1: Jan 10, Mar 15 (excludes May 1)
    assert [ev["event_date"] for ev in nocc_apr["events"]] == ["2025-01-10", "2025-03-15"]
    # Claims as of Apr 1: only C1, C2, C5 (C3 & C4 no longer pleaded on v2)
    assert [c["local_id"] for c in apr1.data["claims_as_of"]] == ["C1", "C2", "C5"]

    # As of Jun 1: v3 operative with all 3 chronological events and ¶13 added origin mapping
    jun1 = client.get(f"/api/proceedings/{proceeding.code}/documents/{fam.id}/as-of?date=2025-06-01")
    assert jun1.status_code == 200
    nocc_jun = jun1.data["family"]
    assert nocc_jun["operative_version"]["id"] == ctx["v3"].id
    assert [p["label"] for p in nocc_jun["paragraphs"]] == ["10(a)", "10(b)", "12", "13"]
    assert nocc_jun["paragraphs"][3]["origin_mappings"][0]["kind"] == "added"
    assert [ev["event_date"] for ev in nocc_jun["events"]] == ["2025-01-10", "2025-03-15", "2025-05-01"]

    # Historical links were never mutated by reconstruction
    assert set(ParagraphClaimLink.objects.filter(paragraph=ctx["v1_p10"]).values_list("claim_id", flat=True)) == {
        ctx["c1"].id, ctx["c2"].id, ctx["c3"].id
    }
    assert list(ParagraphClaimLink.objects.filter(paragraph=ctx["v1_p11"]).values_list("claim_id", flat=True)) == [
        ctx["c4"].id
    ]

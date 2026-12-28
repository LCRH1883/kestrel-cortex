"""Read-only historical register: branches, undated and older records, and bad dates."""

from datetime import date

import pytest

from caseorg_core.cases.models import Party, PleadingParagraph, PleadingVersion, Proceeding, ProceedingParty
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .models import DeletedPleading, DocumentClass, DocumentFamily, DocumentFamilyVersion
from .reconstruction import reconstruct_register_as_of
from .test_historical_shared import _doc_type


@pytest.mark.django_db
def test_undated_and_history_unknown_families_reported_without_inventing_dates(user, client):
    proceeding = Proceeding.objects.create(code="HIST2", court="BCSC", court_file_number="S-251002", title="Undated Case")
    other_type = _doc_type("other_unclassified", "Other document", home_class=DocumentClass.MANAGEMENT, is_pleading=False)

    undated_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=other_type, home_class=DocumentClass.MANAGEMENT,
        display_label="Undated Paper Slip", is_paper_only=True, created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=undated_fam, version_number=1, meaningful_date=None,
        date_kind=DocumentFamilyVersion.DateKind.UNKNOWN, status=DocumentFamilyVersion.Status.ACTIVE,
        history_unknown=False, created_by=user,
    )

    legacy_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=other_type, home_class=DocumentClass.MANAGEMENT,
        display_label="Legacy Backfilled Pleading", created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=legacy_fam, version_number=1, meaningful_date=None,
        date_kind=DocumentFamilyVersion.DateKind.UNKNOWN, status=DocumentFamilyVersion.Status.ACTIVE,
        history_unknown=True, created_by=user,
    )

    unreviewed_dated_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=other_type, home_class=DocumentClass.MANAGEMENT,
        display_label="Unreviewed History With Tentative Date", created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=unreviewed_dated_fam, version_number=1, meaningful_date=date(2025, 1, 15),
        date_kind=DocumentFamilyVersion.DateKind.DATED, status=DocumentFamilyVersion.Status.ACTIVE,
        history_unknown=True, created_by=user,
    )

    res = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-02-01")
    assert res.status_code == 200
    assert res.data["families"] == []
    assert res.data["not_yet_existed_families"] == []

    undated_by_id = {f["id"]: f for f in res.data["undated_families"]}
    assert set(undated_by_id.keys()) == {undated_fam.id, legacy_fam.id, unreviewed_dated_fam.id}

    assert undated_by_id[undated_fam.id]["status"] == "undated"
    assert undated_by_id[undated_fam.id]["history_unknown"] is False
    assert undated_by_id[undated_fam.id]["operative_version"] is None
    assert undated_by_id[undated_fam.id]["versions"][0]["meaningful_date"] is None

    assert undated_by_id[legacy_fam.id]["status"] == "history_unknown"
    assert undated_by_id[legacy_fam.id]["history_unknown"] is True
    assert undated_by_id[legacy_fam.id]["versions"][0]["meaningful_date"] is None

    assert undated_by_id[unreviewed_dated_fam.id]["status"] == "history_unknown"
    assert undated_by_id[unreviewed_dated_fam.id]["history_unknown"] is True

    # Single-family endpoint also returns honest undated entry
    single = client.get(f"/api/proceedings/{proceeding.code}/documents/{undated_fam.id}/as-of?date=2025-02-01")
    assert single.status_code == 200
    assert single.data["family"]["status"] == "undated"
    assert single.data["family"]["operative_version"] is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    "query",
    [
        "",
        "?date=",
        "?date=not-a-date",
        "?date=2025-02-30",
        "?date=02/01/2025",
        "?date=2025-02-01extra",
    ],
)
def test_invalid_or_missing_date_returns_400(user, client, query):
    proceeding = Proceeding.objects.create(code="HIST400", court="BCSC", court_file_number="S-251400", title="Date Case")
    dt = _doc_type("nocc", "Notice of Civil Claim")
    fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt, home_class=DocumentClass.PLEADINGS,
        display_label="NOCC", created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=fam, version_number=1, meaningful_date=date(2025, 1, 10),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        created_by=user,
    )

    res_reg = client.get(f"/api/proceedings/{proceeding.code}/register/as-of{query}")
    assert res_reg.status_code == 400
    res_fam = client.get(f"/api/proceedings/{proceeding.code}/documents/{fam.id}/as-of{query}")
    assert res_fam.status_code == 400


@pytest.mark.django_db
def test_all_seven_branches_coverage_filter_and_invalid_branch(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTBR", court="BCSC", court_file_number="S-251500", title="All Seven Branches Case"
    )
    dt_pleading = _doc_type("nocc", "Notice of Civil Claim")
    dt_app = _doc_type("notice_of_application", "Notice of Application", home_class=DocumentClass.APPLICATIONS, is_pleading=False)
    dt_other = _doc_type("other_doc", "Other Document", home_class=DocumentClass.MANAGEMENT, is_pleading=False)

    branch_specs = [
        (DocumentFamily.Branch.MAIN, dt_pleading, DocumentClass.PLEADINGS, "Main NOCC", date(2025, 1, 10)),
        (DocumentFamily.Branch.COUNTERCLAIM, dt_pleading, DocumentClass.PLEADINGS, "Counterclaim", date(2025, 1, 15)),
        (DocumentFamily.Branch.THIRD_PARTY, dt_pleading, DocumentClass.PLEADINGS, "Third Party Notice", date(2025, 1, 20)),
        (DocumentFamily.Branch.PETITION, dt_pleading, DocumentClass.PLEADINGS, "Petition", date(2025, 1, 25)),
        (DocumentFamily.Branch.APPLICATION, dt_app, DocumentClass.APPLICATIONS, "Injunction Application", date(2025, 2, 1)),
        (DocumentFamily.Branch.APPEAL, dt_other, DocumentClass.RESOLUTION, "Notice of Appeal", date(2025, 2, 5)),
        (DocumentFamily.Branch.OTHER, dt_other, DocumentClass.MANAGEMENT, "Registry Misc Filing", date(2025, 2, 10)),
    ]
    families_by_branch = {}
    for br, dt, home_cls, label, filed in branch_specs:
        fam = DocumentFamily.objects.create(
            proceeding=proceeding, doc_type=dt, home_class=home_cls,
            display_label=label, branch=br, created_by=user,
        )
        DocumentFamilyVersion.objects.create(
            family=fam, version_number=1, meaningful_date=filed,
            date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
            is_current=True, created_by=user,
        )
        families_by_branch[br] = fam

    # Add an undated family in `other` and a future family in `appeal` (Mar 15 > Mar 1)
    undated_other = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_other, home_class=DocumentClass.MANAGEMENT,
        display_label="Undated Other Note", branch=DocumentFamily.Branch.OTHER, created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=undated_other, version_number=1, meaningful_date=None,
        date_kind=DocumentFamilyVersion.DateKind.UNKNOWN, status=DocumentFamilyVersion.Status.ACTIVE,
        created_by=user,
    )
    future_appeal = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_other, home_class=DocumentClass.RESOLUTION,
        display_label="Future Factum", branch=DocumentFamily.Branch.APPEAL, created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=future_appeal, version_number=1, meaningful_date=date(2025, 3, 15),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        created_by=user,
    )

    res = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01")
    assert res.status_code == 200
    assert res.data["branch"] is None
    assert res.data["legacy_unsupported_branches"] == ["third_party", "application", "appeal", "other"]
    assert {f["branch"] for f in res.data["families"]} == set(DocumentFamily.Branch.values)
    assert len(res.data["families"]) == 7

    summary_by_branch = {row["branch"]: row for row in res.data["branch_summary"]}
    assert list(summary_by_branch.keys()) == list(DocumentFamily.Branch.values)
    for br in DocumentFamily.Branch.values:
        assert summary_by_branch[br]["operative_count"] == 1
        assert summary_by_branch[br]["supports_legacy_pleading_model"] is (
            br in (DocumentFamily.Branch.MAIN, DocumentFamily.Branch.COUNTERCLAIM, DocumentFamily.Branch.PETITION)
        )
    assert summary_by_branch[DocumentFamily.Branch.OTHER]["undated_count"] == 1
    assert summary_by_branch[DocumentFamily.Branch.APPEAL]["not_yet_existed_count"] == 1

    # Filter by each valid branch via ?branch=<branch>
    for br, fam in families_by_branch.items():
        filtered = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01&branch={br}")
        assert filtered.status_code == 200
        assert filtered.data["branch"] == br
        assert [f["id"] for f in filtered.data["families"]] == [fam.id]
        filtered_summary = {row["branch"]: row for row in filtered.data["branch_summary"]}
        assert filtered_summary[br]["operative_count"] == 1
        for other_br in DocumentFamily.Branch.values:
            if other_br != br:
                assert filtered_summary[other_br]["operative_count"] == 0

    # Invalid branch -> 400 in API and ValueError in service
    bad = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01&branch=not_a_branch")
    assert bad.status_code == 400
    with pytest.raises(ValueError):
        reconstruct_register_as_of(proceeding, "2025-03-01", actor=user, branch="not_a_branch")


@pytest.mark.django_db
def test_legacy_unmirrored_pleadings_reconstruction_branch_filter_and_undated(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTLEG", court="BCSC", court_file_number="S-251505", title="Legacy Pleadings Case"
    )
    party = Party.objects.create(name="Dana Defendant", short_name="Dana")
    pp = ProceedingParty.objects.create(
        proceeding=proceeding, party=party, role=ProceedingParty.Role.DEFENDANT
    )

    # Unmirrored COUNTERCLAIM chain: v1 (Feb 1) -> v2 (Apr 1)
    cc_v1 = PleadingVersion.objects.create(
        proceeding=proceeding, author=pp, doc_type=PleadingVersion.DocType.COUNTERCLAIM,
        title="Counterclaim", status=PleadingVersion.Status.FILED, filed_on=date(2025, 2, 1),
    )
    PleadingParagraph.objects.create(
        version=cc_v1, part="Part 1", label="1", order=1, text="Original counterclaim fact.",
    )
    cc_v2 = PleadingVersion.objects.create(
        proceeding=proceeding, author=pp, doc_type=PleadingVersion.DocType.COUNTERCLAIM,
        title="Amended Counterclaim", status=PleadingVersion.Status.FILED, filed_on=date(2025, 4, 1),
        supersedes=cc_v1,
    )
    PleadingParagraph.objects.create(
        version=cc_v2, part="Part 1", label="1", order=1, text="Amended counterclaim fact.",
    )

    # Undated FILED PETITION -> surfaced in undated_legacy_pleadings without inventing a date
    pet_undated = PleadingVersion.objects.create(
        proceeding=proceeding, author=pp, doc_type=PleadingVersion.DocType.PETITION,
        title="Undated Legacy Petition", status=PleadingVersion.Status.FILED, filed_on=None,
    )

    # Draft legacy pleading -> excluded
    PleadingVersion.objects.create(
        proceeding=proceeding, author=pp, doc_type=PleadingVersion.DocType.COUNTERCLAIM,
        title="Draft Counterclaim", status=PleadingVersion.Status.DRAFT, filed_on=date(2025, 2, 5),
    )

    # Deleted legacy pleading -> excluded
    deleted_pv = PleadingVersion.objects.create(
        proceeding=proceeding, author=pp, doc_type=PleadingVersion.DocType.REPLY,
        title="Deleted Reply", status=PleadingVersion.Status.FILED, filed_on=date(2025, 2, 10),
    )
    DeletedPleading.objects.create(pleading_version=deleted_pv, deleted_by=user)

    # Mirrored legacy pleading -> excluded from legacy_pleadings_as_of (already in DocumentFamily)
    mirrored_pv = PleadingVersion.objects.create(
        proceeding=proceeding, author=pp, doc_type=PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM,
        title="Mirrored NOCC", status=PleadingVersion.Status.FILED, filed_on=date(2025, 1, 10),
    )
    dt_nocc = _doc_type("nocc", "Notice of Civil Claim")
    mirrored_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_nocc, home_class=DocumentClass.PLEADINGS,
        display_label="Mirrored NOCC", branch=DocumentFamily.Branch.MAIN,
        pleading_version=mirrored_pv, created_by=user,
    )
    DocumentFamilyVersion.objects.create(
        family=mirrored_fam, version_number=1, pleading_version=mirrored_pv,
        meaningful_date=date(2025, 1, 10), date_kind=DocumentFamilyVersion.DateKind.FILED,
        status=DocumentFamilyVersion.Status.ACTIVE, is_current=True, created_by=user,
    )

    # As of Mar 1: cc_v1 is operative, pet_undated is undated, mirrored/draft/deleted excluded
    mar1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01")
    assert mar1.status_code == 200
    assert mar1.data["legacy_unsupported_branches"] == ["third_party", "application", "appeal", "other"]
    assert [lp["id"] for lp in mar1.data["legacy_pleadings_as_of"]] == [cc_v1.id]
    cc_row = mar1.data["legacy_pleadings_as_of"][0]
    assert cc_row["branch"] == DocumentFamily.Branch.COUNTERCLAIM
    assert cc_row["filed_on"] == "2025-02-01"
    assert cc_row["later_version_count"] == 1
    assert [p["text"] for p in cc_row["paragraphs"]] == ["Original counterclaim fact."]
    assert [u["id"] for u in mar1.data["undated_legacy_pleadings"]] == [pet_undated.id]
    assert mar1.data["undated_legacy_pleadings"][0]["filed_on"] is None

    br_summary = {r["branch"]: r for r in mar1.data["branch_summary"]}
    assert br_summary[DocumentFamily.Branch.COUNTERCLAIM]["legacy_pleading_count"] == 1
    assert br_summary[DocumentFamily.Branch.MAIN]["legacy_pleading_count"] == 0
    assert br_summary[DocumentFamily.Branch.MAIN]["operative_count"] == 1

    # As of Apr 10: cc_v2 supersedes cc_v1
    apr10 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-04-10")
    assert apr10.status_code == 200
    assert [lp["id"] for lp in apr10.data["legacy_pleadings_as_of"]] == [cc_v2.id]
    assert [p["text"] for p in apr10.data["legacy_pleadings_as_of"][0]["paragraphs"]] == ["Amended counterclaim fact."]
    assert apr10.data["legacy_pleadings_as_of"][0]["later_version_count"] == 0

    # Branch filter honoured for legacy pleadings
    cc_only = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01&branch=counterclaim")
    assert cc_only.status_code == 200
    assert [lp["id"] for lp in cc_only.data["legacy_pleadings_as_of"]] == [cc_v1.id]
    assert cc_only.data["undated_legacy_pleadings"] == []

    app_only = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01&branch=application")
    assert app_only.status_code == 200
    assert app_only.data["legacy_pleadings_as_of"] == []
    assert app_only.data["undated_legacy_pleadings"] == []

import zoneinfo

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.sync.registry import unclassified
from caseorg_core.tasks.models import Task
from caseorg_legal.applications.models import HearingOccurrence
from caseorg_legal.register.models import (
    DocumentClass,
    DocumentFamily,
    DocumentFamilyVersion,
    DocumentType,
)


@pytest.fixture
def api_user(db):
    return get_user_model().objects.create_user(username="apptest", password="pw")


@pytest.fixture
def api_client(api_user):
    client = APIClient()
    client.force_authenticate(user=api_user)
    return client


@pytest.fixture
def proceeding_setup(db, api_user):
    p1 = Proceeding.objects.create(
        code="A1", court="BCSC", court_file_number="S-260101", title="Main Action"
    )
    p2 = Proceeding.objects.create(
        code="A2", court="BCSC", court_file_number="S-260102", title="Unrelated Action"
    )
    alice = Party.objects.create(name="Alice Applicant", kind=Party.Kind.PERSON, short_name="Alice")
    bob = Party.objects.create(name="Bob Respondent", kind=Party.Kind.PERSON, short_name="Bob")
    pp_a = ProceedingParty.objects.create(
        proceeding=p1,
        party=alice,
        role=ProceedingParty.Role.PLAINTIFF,
        side=ProceedingParty.Side.OURS,
    )
    pp_b = ProceedingParty.objects.create(
        proceeding=p1,
        party=bob,
        role=ProceedingParty.Role.DEFENDANT,
        side=ProceedingParty.Side.OPPOSING,
    )
    claim_prod = ClaimIssue.objects.create(
        proceeding=p1,
        local_id="C1",
        title="Disclosure of accounting records",
        status=ClaimIssue.Status.OPEN,
        advanced_by=pp_a,
    )
    claim_merits = ClaimIssue.objects.create(
        proceeding=p1,
        local_id="C2",
        title="Breach of fiduciary duty (merits)",
        status=ClaimIssue.Status.OPEN,
        advanced_by=pp_a,
    )

    dt_aff, _ = DocumentType.objects.get_or_create(
        code="test_affidavit",
        defaults={
            "name": "Affidavit",
            "home_class": DocumentClass.EVIDENCE,
            "form_number": "109",
        },
    )
    dt_app, _ = DocumentType.objects.get_or_create(
        code="test_noa",
        defaults={
            "name": "Notice of Application",
            "home_class": DocumentClass.APPLICATIONS,
            "form_number": "32",
            "is_application": True,
        },
    )

    fam_notice = DocumentFamily.objects.create(
        proceeding=p1,
        doc_type=dt_app,
        home_class=DocumentClass.APPLICATIONS,
        display_label="Form 32 Notice of Application (Production & Adjournment)",
        party=pp_a,
        branch=DocumentFamily.Branch.APPLICATION,
        created_by=api_user,
    )
    fam_aff_served = DocumentFamily.objects.create(
        proceeding=p1,
        doc_type=dt_aff,
        home_class=DocumentClass.EVIDENCE,
        display_label="Affidavit #2 of Alice (Served Unfiled)",
        party=pp_a,
        created_by=api_user,
    )
    ver_aff_served = DocumentFamilyVersion.objects.create(
        family=fam_aff_served,
        version_number=1,
        role=DocumentFamilyVersion.Role.PRIMARY_TEXT,
        date_kind=DocumentFamilyVersion.DateKind.SERVED,
        created_by=api_user,
    )
    fam_aff_prev = DocumentFamily.objects.create(
        proceeding=p1,
        doc_type=dt_aff,
        home_class=DocumentClass.EVIDENCE,
        display_label="Affidavit #1 of Alice (Previously Filed)",
        party=pp_a,
        created_by=api_user,
    )
    fam_compliance = DocumentFamily.objects.create(
        proceeding=p1,
        doc_type=dt_aff,
        home_class=DocumentClass.EVIDENCE,
        display_label="Supplemental List of Documents (Compliance)",
        party=pp_b,
        created_by=api_user,
    )
    fam_other_proceeding = DocumentFamily.objects.create(
        proceeding=p2,
        doc_type=dt_aff,
        home_class=DocumentClass.EVIDENCE,
        display_label="Other Proceeding Affidavit",
        created_by=api_user,
    )

    return {
        "p1": p1,
        "p2": p2,
        "pp_a": pp_a,
        "pp_b": pp_b,
        "claim_prod": claim_prod,
        "claim_merits": claim_merits,
        "fam_notice": fam_notice,
        "fam_aff_served": fam_aff_served,
        "ver_aff_served": ver_aff_served,
        "fam_aff_prev": fam_aff_prev,
        "fam_compliance": fam_compliance,
        "fam_other_proceeding": fam_other_proceeding,
    }


@pytest.mark.django_db
def test_walkthrough_steps_6_and_7_applications_hearings_determinations_and_tasks(
    api_client, proceeding_setup
):
    s = proceeding_setup
    p1 = s["p1"]

    # Step 6: Create Form 32 application
    res = api_client.post(
        f"/api/proceedings/{p1.code}/applications",
        {
            "title": "Application for document production and trial adjournment",
            "route": "rule_8_1",
            "rule_profile_date": "2026-10-01",
            "applicant_id": s["pp_a"].id,
            "respondent_ids": [s["pp_b"].id],
            "notice_family_id": s["fam_notice"].id,
            "notes": "Form 32 ordinary chambers application.",
        },
        format="json",
    )
    assert res.status_code == 201
    app_data = res.json()
    app_id = app_data["id"]
    assert app_data["route"] == "rule_8_1"
    assert app_data["status"] == "preparing"
    assert app_data["applicant_name"] == "Alice"
    assert app_data["respondent_ids"] == [s["pp_b"].id]

    # List endpoint
    list_res = api_client.get(f"/api/proceedings/{p1.code}/applications")
    assert list_res.status_code == 200
    assert len(list_res.json()["applications"]) == 1

    # Add 2 relief requests (production + adjournment)
    req1_res = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/requests",
        {
            "summary": "Production of 2024-2025 general ledgers",
            "exact_text": "An order that the defendant produce the 2024-2025 general ledgers within 14 days.",
            "claim_id": s["claim_prod"].id,
        },
        format="json",
    )
    assert req1_res.status_code == 201
    req1 = req1_res.json()
    assert req1["order_index"] == 1
    assert req1["claim_local_id"] == "C1"

    req2_res = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/requests",
        {
            "summary": "Adjournment of trial date",
            "exact_text": "An order adjourning the trial currently set for November 2026.",
        },
        format="json",
    )
    assert req2_res.status_code == 201
    req2 = req2_res.json()
    assert req2["order_index"] == 2

    # Record respondent positions (and test upsert)
    pos1 = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/requests/{req1['id']}/positions",
        {
            "respondent_id": s["pp_b"].id,
            "stance": "partly",
            "passage_ref": "Part 2, para 4",
            "notes": "Consents to 2025 ledger only.",
        },
        format="json",
    )
    assert pos1.status_code == 201
    assert pos1.json()["stance"] == "partly"

    pos1_upd = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/requests/{req1['id']}/positions",
        {
            "respondent_id": s["pp_b"].id,
            "stance": "opposes",
            "passage_ref": "Part 2, para 5",
            "notes": "Opposes full ledger production.",
        },
        format="json",
    )
    assert pos1_upd.status_code == 200
    assert pos1_upd.json()["stance"] == "opposes"

    pos2 = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/requests/{req2['id']}/positions",
        {"respondent_id": s["pp_b"].id, "stance": "opposes"},
        format="json",
    )
    assert pos2.status_code == 201

    # Attach served-unfiled & previously-filed materials
    mat1 = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/materials",
        {
            "family_id": s["fam_aff_served"].id,
            "version_id": s["ver_aff_served"].id,
            "role": "supporting_affidavit",
            "filed_or_served": "served_unfiled",
        },
        format="json",
    )
    assert mat1.status_code == 201
    assert mat1.json()["family_title"] == "Affidavit #2 of Alice (Served Unfiled)"
    assert mat1.json()["version_number"] == 1
    assert mat1.json()["filed_or_served"] == "served_unfiled"

    mat2 = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/materials",
        {
            "family_id": s["fam_aff_prev"].id,
            "role": "previously_filed_affidavit",
            "filed_or_served": "filed",
        },
        format="json",
    )
    assert mat2.status_code == 201
    assert mat2.json()["role"] == "previously_filed_affidavit"

    # Cross-proceeding scope rejection
    bad_mat = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/materials",
        {
            "family_id": s["fam_other_proceeding"].id,
            "role": "supporting_affidavit",
            "filed_or_served": "filed",
        },
        format="json",
    )
    assert bad_mat.status_code == 400

    # Add 2 hearing occurrences (auto-incrementing sequence_number)
    h1_res = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/hearings",
        {
            "status": "set",
            "scheduled_for": "2026-10-15T09:45:00Z",
            "duration_minutes": 45,
            "location": "Vancouver Law Courts, Chambers",
        },
        format="json",
    )
    assert h1_res.status_code == 201
    h1 = h1_res.json()
    assert h1["sequence_number"] == 1

    # Adjourn first hearing, set second hearing
    h1_patch = api_client.patch(
        f"/api/proceedings/{p1.code}/applications/{app_id}/hearings/{h1['id']}",
        {"status": "adjourned_date", "what_happened": "Adjourned by consent due to chambers overflow."},
        format="json",
    )
    assert h1_patch.status_code == 200
    assert h1_patch.json()["status"] == "adjourned_date"

    h2_res = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/hearings",
        {
            "status": "heard",
            "scheduled_for": "2026-10-22T09:45:00Z",
            "duration_minutes": 60,
            "location": "Vancouver Law Courts, Courtroom 55",
            "judicial_officer": "Associate Judge Smith",
        },
        format="json",
    )
    assert h2_res.status_code == 201
    h2 = h2_res.json()
    assert h2["sequence_number"] == 2

    # Step 7: Record partial determination (pronounced separately from entered order)
    det_res = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/determinations",
        {
            "hearing_id": h2["id"],
            "pronounced_on": "2026-10-22",
            "entered_on": None,
            "judicial_officer": "Associate Judge Smith",
            "source_quality": "provisional_note",
            "costs_treatment": "Costs reserved to trial judge",
            "summary": "Production granted with narrowed scope; trial adjournment refused.",
            "request_dispositions": [
                {"request_id": req1["id"], "disposition": "granted_modified"},
                {"request_id": req2["id"], "disposition": "refused"},
            ],
            "terms": [
                {
                    "request_id": req1["id"],
                    "term_number": 1,
                    "kind": "operative_term",
                    "exact_text": "The defendant shall produce the 2025 general ledger within 21 days.",
                    "party_bound_id": s["pp_b"].id,
                    "due_date": "2026-11-12",
                },
                {
                    "request_id": req2["id"],
                    "term_number": 2,
                    "kind": "direction",
                    "exact_text": "Trial date remains as scheduled; parties may apply for a case planning conference.",
                },
            ],
        },
        format="json",
    )
    assert det_res.status_code == 201
    det_payload = det_res.json()
    det = det_payload["determination"]
    app_after = det_payload["application"]

    assert det["pronounced_on"] == "2026-10-22"
    assert det["entered_on"] is None
    assert det["source_quality"] == "provisional_note"
    assert det["costs_treatment"] == "Costs reserved to trial judge"
    assert app_after["status"] == "decided"

    req_by_id = {r["id"]: r for r in app_after["requests"]}
    assert req_by_id[req1["id"]]["disposition"] == "granted_modified"
    assert req_by_id[req2["id"]]["disposition"] == "refused"

    # Unrelated merits claim remains completely untouched
    s["claim_merits"].refresh_from_db()
    assert s["claim_merits"].status == ClaimIssue.Status.OPEN

    term1 = det["terms"][0]
    term2 = det["terms"][1]
    assert term1["party_bound_name"] == "Bob"

    # Create obligation task ONLY on the granted term, idempotent on repeat click
    task_res1 = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/terms/{term1['id']}/create-task",
        {},
        format="json",
    )
    assert task_res1.status_code == 201
    t1_data = task_res1.json()
    assert t1_data["created"] is True
    assert t1_data["task"]["source_kind"] == "order_term"
    assert t1_data["task"]["source_url"] == f"/c/{p1.code}/applications/{app_id}"
    # Bob is on the other side: the task is ours to check on him, so it is nobody's until a person chooses.
    assert t1_data["task"]["assignee"] == ""
    assert t1_data["task"]["title"].startswith("Check that Bob has done this: ")
    assert t1_data["task"]["due_date"] == "2026-11-12"
    assert t1_data["task"]["claim_local_id"] == "C1"
    assert t1_data["term"]["linked_task_id"] == t1_data["task"]["id"]
    assert t1_data["term"]["linked_task_status"] == Task.Status.TODO

    task_res2 = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/terms/{term1['id']}/create-task",
        {},
        format="json",
    )
    assert task_res2.status_code == 200
    assert task_res2.json()["created"] is False
    assert task_res2.json()["task"]["id"] == t1_data["task"]["id"]
    assert Task.objects.filter(proceeding=p1, source_kind="order_term").count() == 1

    # Link follow-up compliance document to term 1 and stay term 2 independently
    t1_patch = api_client.patch(
        f"/api/proceedings/{p1.code}/applications/{app_id}/terms/{term1['id']}",
        {
            "status": "complied",
            "compliance_family_id": s["fam_compliance"].id,
            "notes": "2025 general ledger produced on time.",
        },
        format="json",
    )
    assert t1_patch.status_code == 200
    assert t1_patch.json()["status"] == "complied"
    assert t1_patch.json()["compliance_family_title"] == "Supplemental List of Documents (Compliance)"

    t2_patch = api_client.patch(
        f"/api/proceedings/{p1.code}/applications/{app_id}/terms/{term2['id']}",
        {"status": "stayed", "notes": "Stayed pending appeal."},
        format="json",
    )
    assert t2_patch.status_code == 200
    assert t2_patch.json()["status"] == "stayed"

    # Cross-proceeding compliance family rejected
    bad_t1 = api_client.patch(
        f"/api/proceedings/{p1.code}/applications/{app_id}/terms/{term1['id']}",
        {"compliance_family_id": s["fam_other_proceeding"].id},
        format="json",
    )
    assert bad_t1.status_code == 400

    # Verify detail view reflects everything cleanly
    detail_res = api_client.get(f"/api/proceedings/{p1.code}/applications/{app_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert len(detail["requests"]) == 2
    assert len(detail["materials"]) == 2
    assert len(detail["hearings"]) == 2
    assert len(detail["determinations"]) == 1
    terms_after = {t["id"]: t for t in detail["determinations"][0]["terms"]}
    assert terms_after[term1["id"]]["status"] == "complied"
    assert terms_after[term1["id"]]["linked_task_id"] == t1_data["task"]["id"]
    assert terms_after[term2["id"]]["status"] == "stayed"
    assert terms_after[term2["id"]]["linked_task_id"] is None

    # Remove material link
    del_res = api_client.delete(
        f"/api/proceedings/{p1.code}/applications/{app_id}/materials/{mat2.json()['id']}"
    )
    assert del_res.status_code == 204


@pytest.mark.django_db
def test_all_applications_models_classified_in_sync_registry():
    assert unclassified() == []


@pytest.mark.django_db
def test_scoped_search_applications_requests_and_order_terms(api_client, api_user, proceeding_setup):
    from caseorg_core.search import service as search_service

    s = proceeding_setup
    p1 = s["p1"]
    p2 = s["p2"]

    app1 = api_client.post(
        f"/api/proceedings/{p1.code}/applications",
        {
            "title": "Application for Interim Preservation of Machinery",
            "route": "rule_8_1",
            "notes": "Urgent preservation of hydraulic press equipment.",
        },
        format="json",
    ).json()
    app1_id = app1["id"]

    api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app1_id}/determinations",
        {
            "pronounced_on": "2026-10-20",
            "terms": [
                {
                    "term_number": 1,
                    "kind": "operative_term",
                    "exact_text": "The defendant shall preserve the hydraulic press in heated storage.",
                }
            ],
        },
        format="json",
    )

    # Matching application and order term in p2 must not appear in p1 search
    app2 = api_client.post(
        f"/api/proceedings/{p2.code}/applications",
        {
            "title": "Case 2 Preservation of Machinery",
            "route": "rule_8_1",
            "notes": "Case 2 hydraulic press preservation.",
        },
        format="json",
    ).json()
    api_client.post(
        f"/api/proceedings/{p2.code}/applications/{app2['id']}/determinations",
        {
            "pronounced_on": "2026-10-20",
            "terms": [
                {
                    "term_number": 1,
                    "kind": "operative_term",
                    "exact_text": "Case 2 order to preserve the hydraulic press in heated storage.",
                }
            ],
        },
        format="json",
    )

    app_hits = search_service.search(
        api_user, p1, "Interim Preservation of Machinery", kinds=["application"]
    )["results"]
    assert any(h["url"] == f"/c/{p1.code}/applications/{app1_id}" for h in app_hits)
    assert not any(f"/c/{p2.code}/" in h["url"] or "Case 2" in h["title"] for h in app_hits)

    term_hits = search_service.search(
        api_user, p1, "heated storage", kinds=["application"]
    )["results"]
    assert len(term_hits) == 1
    assert term_hits[0]["url"] == f"/c/{p1.code}/applications/{app1_id}"
    assert "heated storage" in term_hits[0]["snippet"]



@override_settings(TIME_ZONE="America/Vancouver")
def test_hearing_time_without_offset_is_court_local_and_round_trips(api_client, proceeding_setup):
    """A datetime-local value (no offset) is stored as that wall-clock time in the court's zone,
    and the create, edit and detail responses all give the same instant with an offset."""
    p1 = proceeding_setup["p1"]
    app_id = api_client.post(
        f"/api/proceedings/{p1.code}/applications", {"title": "Timing"}, format="json"
    ).json()["id"]

    created = api_client.post(
        f"/api/proceedings/{p1.code}/applications/{app_id}/hearings",
        {"status": "set", "scheduled_for": "2026-07-15T09:45"},
        format="json",
    )
    assert created.status_code == 201
    stored = HearingOccurrence.objects.get(pk=created.json()["id"]).scheduled_for
    assert timezone.is_aware(stored)
    local = timezone.localtime(stored, zoneinfo.ZoneInfo("America/Vancouver"))
    assert (local.hour, local.minute) == (9, 45)
    assert parse_datetime(created.json()["scheduled_for"]) == stored
    # Returned in court time, so the wall-clock part reads exactly as entered.
    assert created.json()["scheduled_for"].startswith("2026-07-15T09:45:00")

    edited = api_client.patch(
        f"/api/proceedings/{p1.code}/applications/{app_id}/hearings/{created.json()['id']}",
        {"scheduled_for": "2026-07-16T14:00", "location": "Courtroom 20", "directions": "Bring binder"},
        format="json",
    )
    assert edited.status_code == 200
    body = edited.json()
    assert body["location"] == "Courtroom 20"
    assert body["directions"] == "Bring binder"
    detail = api_client.get(f"/api/proceedings/{p1.code}/applications/{app_id}").json()
    assert parse_datetime(detail["hearings"][0]["scheduled_for"]) == parse_datetime(body["scheduled_for"])
    local = timezone.localtime(parse_datetime(body["scheduled_for"]), zoneinfo.ZoneInfo("America/Vancouver"))
    assert (local.day, local.hour) == (16, 14)
    assert body["scheduled_for"].startswith("2026-07-16T14:00:00")

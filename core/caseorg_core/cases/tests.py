import io

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.ai.models import AiQuestion, McpToken
from caseorg_core.cases.models import ClaimIssue, Party, PleadingParagraph, Proceeding
from caseorg_core.documents import fixtures as doc_fixtures
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import Acquisition, CaseEvidence, EvidenceItem, UseGrant
from caseorg_core.review.models import PrivilegeAssessment


@pytest.fixture
def seeded(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", "a-long-test-password")
    call_command("seed_demo")


@pytest.fixture
def client(seeded):
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


def test_seed_counts_match_acceptance_fixture(seeded):
    counts = {p.code: p.claims.count() for p in Proceeding.objects.all()}
    assert counts == {"C1": 50, "C2": 20, "C3": 40}


def test_seed_is_idempotent_and_reset_rebuilds(seeded):
    call_command("seed_demo")
    assert ClaimIssue.objects.count() == 110
    call_command("seed_demo", "--reset")
    assert ClaimIssue.objects.count() == 110


def test_counterparty_roles_differ_per_proceeding(seeded):
    c1 = Proceeding.objects.get(code="C1").parties.get(party__short_name="Lee")
    c2 = Proceeding.objects.get(code="C2").parties.get(party__short_name="Lee")
    assert (c1.role, c1.side) == ("plaintiff", "ours")
    assert (c2.role, c2.side) == ("defendant", "ours")


def test_amendment_keeps_original_paragraph_reachable(client):
    brief = client.get("/api/proceedings/C1/claims/A12/brief").json()
    nocc = [p for p in brief["pleaded"] if p["doc_type"] == "Notice of civil claim"]
    assert len(nocc) == 2
    current, original = nocc
    assert current["is_current"] and not original["is_current"]
    assert current["version_title"] == "Amended notice of civil claim"
    assert "completed to the standard required" in current["text"]
    assert "completed to the standard required" not in original["text"]
    # The original filed paragraph is unchanged in the database.
    assert PleadingParagraph.objects.get(id=original["id"]).text == original["text"]


def test_added_paragraph_is_a_second_proposition_on_same_claim(client):
    brief = client.get("/api/proceedings/C1/claims/A5/brief").json()
    labels = sorted(p["label"] for p in brief["pleaded"] if p["is_current"] and p["doc_type"] == "Notice of civil claim")
    assert labels == ["5", "5.1"]


def test_claim_brief_includes_both_sides(client):
    brief = client.get("/api/proceedings/C2/claims/A1/brief").json()
    stances = {p["party"]["short_name"]: p["stance"] for p in brief["positions"]}
    assert stances == {"Northgate": "alleges", "Lee": "denies"}


def test_claim_from_another_proceeding_is_not_reachable(client):
    # C1 has A30; C2 only has A1–A20. Asking C2 for A30 must not leak C1's claim.
    assert client.get("/api/proceedings/C1/claims/A30/brief").status_code == 200
    assert client.get("/api/proceedings/C2/claims/A30/brief").status_code == 404


def test_api_requires_sign_in(seeded):
    anon = APIClient()
    assert anon.get("/api/proceedings").status_code == 403
    assert anon.get("/api/proceedings/C1/claims").status_code == 403
    assert anon.get("/api/auth/session").json() == {"authenticated": False, "needs_setup": False}


def test_claim_list_filters_and_summarises(client):
    rows = client.get("/api/proceedings/C3/claims").json()
    assert len(rows) == 40
    assert rows[0]["local_id"] == "A1"
    assert rows[0]["pleaded_at"] == "Notice of civil claim ¶ 1"
    agreed = client.get("/api/proceedings/C3/claims?status=agreed").json()
    assert agreed and all(r["status"] == "agreed" for r in agreed)


def test_create_allegation_takes_next_a_number_and_needs_a_party_of_the_case(client):
    c3_party = client.get("/api/proceedings").json()
    c3 = next(p for p in c3_party if p["code"] == "C3")
    c1 = next(p for p in c3_party if p["code"] == "C1")
    resp = client.post(
        "/api/proceedings/C3/claims",
        {"title": "The defendant represented prior experience", "advanced_by_id": c3["parties"][0]["id"]},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    assert resp.json()["local_id"] == "A41"
    assert ClaimIssue.objects.filter(proceeding__code="C3", local_id="A41").exists()

    other_case_party = client.post(
        "/api/proceedings/C3/claims", {"title": "x", "advanced_by_id": c1["parties"][0]["id"]}, format="json"
    )
    assert other_case_party.status_code == 400
    assert client.post("/api/proceedings/C3/claims", {"advanced_by_id": c3["parties"][0]["id"]}, format="json").status_code == 400

def test_create_proceeding_with_parties_and_uniqueness(client):
    res = client.post(
        "/api/proceedings",
        {
            "code": "SC-2026-1",
            "title": "Smith v. Acme Holdings Ltd.",
            "court_file_number": "S-261234",
            "court": "Supreme Court of British Columbia",
            "registry": "Vancouver",
            "parties": [
                {
                    "name": "Alex Smith",
                    "short_name": "Smith",
                    "kind": "person",
                    "role": "plaintiff",
                    "side": "ours",
                },
                {
                    "name": "Acme Holdings Ltd.",
                    "kind": "organization",
                    "role": "defendant",
                    "side": "opposing",
                },
            ],
        },
        format="json",
    )
    assert res.status_code == 201
    body = res.json()
    assert body["code"] == "SC-2026-1"
    assert body["is_synthetic"] is False
    assert body["claim_count"] == 0
    assert body["status"] == "active"
    assert len(body["parties"]) == 2
    assert {p["name"] for p in body["parties"]} == {"Alex Smith", "Acme Holdings Ltd."}

    # Duplicate code -> 400
    dup_code = client.post(
        "/api/proceedings",
        {
            "code": "SC-2026-1",
            "title": "Other matter",
            "court_file_number": "S-999999",
            "court": "Supreme Court of British Columbia",
        },
        format="json",
    )
    assert dup_code.status_code == 400
    assert "detail" in dup_code.json()

    # Duplicate (court, court_file_number) -> 400
    dup_file = client.post(
        "/api/proceedings",
        {
            "code": "SC-2026-2",
            "title": "Duplicate file number",
            "court_file_number": "S-261234",
            "court": "Supreme Court of British Columbia",
        },
        format="json",
    )
    assert dup_file.status_code == 400
    assert "detail" in dup_file.json()


def test_patch_proceeding_updates_and_validates(client):
    res = client.post(
        "/api/proceedings",
        {
            "code": "M1",
            "title": "Initial Title",
            "court_file_number": "S-1001",
            "court": "Supreme Court of British Columbia",
        },
        format="json",
    )
    assert res.status_code == 201

    res2 = client.post(
        "/api/proceedings",
        {
            "code": "M2",
            "title": "Second Matter",
            "court_file_number": "S-1002",
            "court": "Supreme Court of British Columbia",
        },
        format="json",
    )
    assert res2.status_code == 201

    patched = client.patch(
        "/api/proceedings/M1",
        {
            "title": "Updated Title",
            "status": "stayed",
            "court_file_number": "S-1001-A",
            "registry": "Victoria",
        },
        format="json",
    )
    assert patched.status_code == 200
    data = patched.json()
    assert data["title"] == "Updated Title"
    assert data["status"] == "stayed"
    assert data["court_file_number"] == "S-1001-A"
    assert data["registry"] == "Victoria"
    assert data["is_synthetic"] is False

    # Cannot flip is_synthetic to True
    bad_synth = client.patch("/api/proceedings/M1", {"is_synthetic": True}, format="json")
    assert bad_synth.status_code == 400

    # Duplicate (court, court_file_number) -> 400
    dup = client.patch(
        "/api/proceedings/M1",
        {"court_file_number": "S-1002"},
        format="json",
    )
    assert dup.status_code == 400
    assert "detail" in dup.json()


def test_add_party_to_proceeding(client):
    client.post(
        "/api/proceedings",
        {
            "code": "M3",
            "title": "Party Test",
            "court_file_number": "S-2001",
            "court": "Supreme Court of British Columbia",
        },
        format="json",
    )
    # A name already recorded ("Jordan Lee" from seed_demo, in other cases) is never reused silently when the caller
    # asks to look across cases: the API asks. (By default each case is independent: only this case is searched.)
    before_count = Party.objects.count()
    spec = {"name": "Jordan Lee", "kind": "person", "role": "petitioner", "side": "ours", "include_other_cases": True}
    ask = client.post("/api/proceedings/M3/parties", spec, format="json")
    assert ask.status_code == 409
    existing = ask.json()["candidates"][0]
    assert existing["name"] == "Jordan Lee"
    # Choosing the existing person reuses them.
    res = client.post(
        "/api/proceedings/M3/parties",
        {"party_id": existing["party_id"], "role": "petitioner", "side": "ours"},
        format="json",
    )
    assert res.status_code == 201
    assert Party.objects.count() == before_count
    assert len(res.json()["parties"]) == 1
    assert res.json()["parties"][0]["role"] == "petitioner"

    # Adding a brand new party creates it
    res2 = client.post(
        "/api/proceedings/M3/parties",
        {
            "name": "Pacific Strata Corp.",
            "short_name": "Pacific",
            "kind": "organization",
            "role": "respondent",
            "side": "opposing",
        },
        format="json",
    )
    assert res2.status_code == 201
    assert Party.objects.count() == before_count + 1
    assert len(res2.json()["parties"]) == 2


def test_seed_demo_reset_preserves_real_proceeding_and_real_evidence_attached_to_synthetic(seeded):
    User = get_user_model()
    user = User.objects.get(username="tester")
    c1 = Proceeding.objects.get(code="C1", is_synthetic=True)

    # Create a real proceeding alongside synthetic ones.
    real_proc = Proceeding.objects.create(
        code="REAL-1",
        court_file_number="S-REAL-001",
        court="Supreme Court of British Columbia",
        title="Real Client v. Real Opponent",
        is_synthetic=False,
    )

    # Import a real (is_synthetic=False) EvidenceItem into synthetic C1.
    pdf_bytes = doc_fixtures.text_pdf([["Real confidential contract attached to C1"]])
    imported = import_file(
        user=user,
        stream=io.BytesIO(pdf_bytes),
        filename="real-contract.pdf",
        proceeding=c1,
        request_id="real-upload-into-c1",
        meta=ImportMeta(
            title="Real contract",
            method=Acquisition.Method.OWN_RECORDS,
            origin_proceeding=c1,
        ),
        synthetic=False,
    )
    real_item = imported.acquisition.evidence_item
    assert real_item.is_synthetic is False
    assert CaseEvidence.objects.filter(proceeding=c1, evidence_item=real_item).exists()
    assert UseGrant.objects.filter(proceeding=c1, acquisition=imported.acquisition).exists()

    # Add a PrivilegeAssessment scoped to synthetic C1, plus AI rows on C1.
    PrivilegeAssessment.objects.create(
        item=real_item,
        proceeding=c1,
        state=PrivilegeAssessment.State.POTENTIAL,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT],
        reviewer=user,
        reviewed_at=timezone.now(),
    )
    AiQuestion.objects.create(proceeding=c1, user=user, question="Test question on C1")
    McpToken.mint(name="C1 token", created_by=user, proceeding=c1)

    out = io.StringIO()
    call_command("seed_demo", "--reset", stdout=out)
    output = out.getvalue()

    # Real proceeding and real evidence item (+ acquisition + vault blob) survive intact.
    assert Proceeding.objects.filter(pk=real_proc.pk, is_synthetic=False).exists()
    assert EvidenceItem.objects.filter(pk=real_item.pk, is_synthetic=False).exists()
    acq = Acquisition.objects.get(pk=imported.acquisition.pk)
    assert acq.origin_proceeding is None
    assert acq.blob.path.exists()
    # Synthetic C1 was rebuilt fresh, and the real item is detached from it.
    new_c1 = Proceeding.objects.get(code="C1", is_synthetic=True)
    assert new_c1.pk != c1.pk
    assert not CaseEvidence.objects.filter(proceeding=new_c1, evidence_item=real_item).exists()
    assert real_item.label in output


def test_settings_demo_data_api_removes_synthetic_and_preserves_real(client):
    from caseorg_legal.authorities.models import Authority, AuthorityNote
    from caseorg_legal.research.models import AuthorityProposal

    user = get_user_model().objects.get(username="tester")
    c1 = Proceeding.objects.get(code="C1", is_synthetic=True)
    real_proc = Proceeding.objects.create(
        code="REAL-2",
        court_file_number="S-REAL-002",
        court="Supreme Court of British Columbia",
        title="Real Party A v. Real Party B",
        is_synthetic=False,
    )
    auth = Authority.objects.create(
        style_of_cause="Test v. Case", neutral_citation="2020 SCC 1", created_by=user
    )
    AuthorityNote.objects.create(authority=auth, proceeding=c1, body="Synthetic case note", created_by=user)
    AuthorityProposal.objects.create(
        proceeding=c1,
        citation="2020 SCC 1",
        name="Test v. Case",
        why="Synthetic proposal",
    )

    # Status shows demo data + real proceeding
    st = client.get("/api/settings/demo-data")
    assert st.status_code == 200
    body = st.json()
    assert body["has_demo_data"] is True
    assert len(body["synthetic_proceedings"]) == 3
    assert body["real_proceedings_count"] == 1

    # Missing confirm returns 400
    bad = client.post("/api/settings/demo-data/remove", {}, format="json")
    assert bad.status_code == 400
    assert Proceeding.objects.filter(is_synthetic=True).count() == 3

    # Confirmed remove deletes all synthetic proceedings/evidence and keeps real proceeding
    res = client.post("/api/settings/demo-data/remove", {"confirm": True}, format="json")
    assert res.status_code == 200
    data = res.json()
    assert data["removed_proceedings"] == 3
    assert data["status"]["has_demo_data"] is False
    assert data["status"]["synthetic_proceedings"] == []
    assert data["status"]["synthetic_evidence_count"] == 0
    assert data["status"]["real_proceedings_count"] == 1
    assert Proceeding.objects.filter(pk=real_proc.pk, is_synthetic=False).exists()
    assert not AuthorityNote.objects.filter(proceeding_id=c1.pk).exists()
    assert not AuthorityProposal.objects.filter(proceeding_id=c1.pk).exists()

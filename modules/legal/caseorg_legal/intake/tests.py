"""Path A: claims before parties, a Notice of Civil Claim draft built from the case, and recording its filing."""

import io

import docx
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.sync.registry import unclassified
from caseorg_legal.register.models import DocumentFamilyVersion
from caseorg_legal.register.tests import _make_evidence
from caseorg_legal.relief.models import ReliefSought

URL = "/api/proceedings/acme/pleading-drafts"


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("tester", password="a-long-test-password")


@pytest.fixture
def api(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def case(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    smith = ProceedingParty.objects.create(
        proceeding=proc, party=Party.objects.create(name="Jane Smith", kind="person"),
        role="plaintiff", side="ours", status="proposed",
    )
    acme = ProceedingParty.objects.create(
        proceeding=proc, party=Party.objects.create(name="Acme Holdings Ltd."),
        role="defendant", side="opposing", status="proposed",
    )
    return proc, smith, acme


def _text(draft_payload) -> str:
    doc = WorkingDocument.objects.get(pk=draft_payload["document_id"])
    return doc.head.text


def test_claim_can_be_recorded_before_its_parties(api, case):
    res = api.post("/api/proceedings/acme/claims", {"title": "Breach of contract"}, format="json")
    assert res.status_code == 201, res.json()
    assert res.json()["advanced_by"] is None


def test_draft_is_built_from_the_case_and_registered_as_draft(api, case):
    proc, smith, acme = case
    ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach of contract", advanced_by=smith)
    ReliefSought.objects.create(proceeding=proc, local_id="R1", wording="General damages.", order=1)

    res = api.post(URL, format="json")
    assert res.status_code == 201, res.json()
    body = res.json()
    assert body["register_status"] == "Draft" and body["filed"] is None
    version = DocumentFamilyVersion.objects.get(family_id=body["family_id"])
    assert version.status == "draft" and version.role == "proposed" and version.family.doc_type.code == "nocc"

    doc = WorkingDocument.objects.get(pk=body["document_id"])
    assert doc.format == "docx" and doc.kind == "draft" and doc.origin == "built"
    text = _text(body)
    for expected in ("Jane Smith", "Acme Holdings Ltd.", "Part 1: Statement of Facts", "Breach of contract",
                     "Part 2: Relief Sought", "General damages.", "Part 3: Legal Basis"):
        assert expected in text
    # Gaps: no evidence for A1, nobody chosen as against, no registry, no address for service.
    gaps = " ".join(body["gaps"])
    assert "A1: no evidence linked" in gaps and "A1: choose who the claim is against" in gaps
    assert "registry" in gaps and "address for service" in gaps
    # Each line says where in the case to fix it, in the same order as the text.
    missing = body["missing"]
    assert [m["text"] for m in missing] == body["gaps"]
    to = {m["text"]: m["to"] for m in missing}
    assert to["A1: no evidence linked yet."] == "claims/A1" and to["No registry chosen (Case page → Court details)."] == "case/details"
    assert any(t.startswith("case/parties?party=") for x, t in to.items() if "address for service" in x)
    assert {p["name"] for p in body["proposed_parties"]} == {"Jane Smith", "Acme Holdings Ltd."}

    # One open draft per case; a second start points at it.
    again = api.post(URL, format="json")
    assert again.status_code == 409 and again.json()["draft_id"] == body["id"]


def test_rebuild_adds_a_revision_with_the_latest_case(api, case):
    proc, smith, acme = case
    body = api.post(URL, format="json").json()
    ReliefSought.objects.create(proceeding=proc, local_id="R1", wording="Costs.", order=1)
    res = api.post(f"{URL}/{body['id']}/rebuild", format="json")
    assert res.status_code == 200 and res.json()["revision"] == 2
    assert "Costs." in _text(res.json())
    doc = WorkingDocument.objects.get(pk=body["document_id"])
    assert doc.revisions.count() == 2  # the first revision is kept


def test_record_filing_fills_number_supersedes_draft_and_names_parties(api, user, case):
    proc, smith, acme = case
    body = api.post(URL, format="json").json()
    item, ver = _make_evidence(user, proc, "CD-9001", "Stamped notice of civil claim", area="court_documents")
    res = api.post(
        f"{URL}/{body['id']}/file",
        {"court_file_number": "S-000002", "filed_on": "2026-12-01", "registry": "Vancouver",
         "evidence_label": "CD-9001", "named_party_ids": [smith.id]},
        format="json",
    )
    assert res.status_code == 200, res.json()
    out = res.json()
    assert out["filed"]["file_number"] == "S-000002" and out["filed"]["has_copy"] is True
    assert out["register_status"] == "Current"

    proc.refresh_from_db()
    assert proc.court_file_number == "S-000002" and proc.registry == "Vancouver"
    assert proc.court == "Supreme Court of British Columbia"
    versions = {v.role: v for v in DocumentFamilyVersion.objects.filter(family_id=body["family_id"])}
    stamped, draft = versions["stamped_copy"], versions["proposed"]
    assert stamped.is_current and stamped.document_version_id == ver.id and stamped.date_kind == "filed"
    assert draft.status == "superseded" and not draft.is_current
    # Only the ticked proposed party is named; the other stays proposed.
    smith.refresh_from_db(); acme.refresh_from_db()
    assert smith.status == "named" and acme.status == "proposed"

    # A filed draft is no longer rebuilt or filed again.
    assert api.post(f"{URL}/{body['id']}/rebuild", format="json").status_code == 409
    again = api.post(f"{URL}/{body['id']}/file", {"court_file_number": "S-000002", "filed_on": "2026-12-01"}, format="json")
    assert again.status_code == 400


def test_filing_refuses_a_different_number_a_future_date_and_other_cases_evidence(api, user, case):
    proc, smith, acme = case
    body = api.post(URL, format="json").json()
    other = Proceeding.objects.create(label="Other", code="other")
    _make_evidence(user, other, "EV-9002", "Someone else's file")
    url = f"{URL}/{body['id']}/file"
    assert api.post(url, {"court_file_number": "S-1", "filed_on": "2999-01-01"}, format="json").status_code == 400
    assert api.post(url, {"court_file_number": "", "filed_on": "2026-12-01"}, format="json").status_code == 400
    res = api.post(url, {"court_file_number": "S-1", "filed_on": "2026-12-01", "evidence_label": "EV-9002"}, format="json")
    assert res.status_code == 400
    proc.refresh_from_db()
    assert proc.court_file_number == ""  # nothing half-saved

    proc.court_file_number = "S-999"
    proc.save()
    res = api.post(url, {"court_file_number": "S-1", "filed_on": "2026-12-01"}, format="json")
    assert res.status_code == 400 and "S-999" in res.json()["detail"]


def test_draft_docx_opens_in_word(api, case):
    body = api.post(URL, format="json").json()
    doc = WorkingDocument.objects.get(pk=body["document_id"])
    parsed = docx.Document(io.BytesIO(doc.head.blob.path.read_bytes()))
    assert any("Checklist before filing" in p.text for p in parsed.paragraphs)


def test_pleading_draft_is_classified_for_sync(db):
    assert "intake.PleadingDraft" not in unclassified()

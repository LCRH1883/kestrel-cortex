"""Local Path B proposals require consent, source scope and an individual confirmation."""

import json
from io import BytesIO

import pytest

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services.providers import LocalCompatibleAdapter
from caseorg_core.cases.models import ClaimIssue, Party, PartyAddress, PartyGroup, PartyIdentifier, Proceeding, ProceedingParty
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.review.models import Restriction
from caseorg_legal.people.models import CaseRole
from caseorg_legal.register.models import ParagraphClaimLink

from .test_response import BASE, api, served, user  # pytest fixtures

HEADING = """Action No. Z-900001
Harbour Registry
In the Supreme Court of British Columbia
BETWEEN
Juniper Orchard Ltd.
PLAINTIFF
AND
Cedar Trial Ltd.
DEFENDANT
Juniper Orchard Ltd. and Cedar Trial Ltd. are referred to as the Trial Parties.
"""
FACTS = """Part 1: STATEMENT OF FACTS
1. Cedar Trial Ltd. agreed to deliver 50 orchard crates.
2. The promised crates were not delivered.
"""
ENDORSEMENT = """Address for service of the plaintiff:
125 Orchard Street
Harbour, BC V8Z 9Z9
Email: filings@juniper.example
Lawyer for the plaintiff: Cameron Quill
"""


def proposal(kind, value, page, quote, **extra):
    return {"kind": kind, "value": value, "page": page, "quote": quote, **extra}


@pytest.fixture
def model(monkeypatch):
    proposals = [
        proposal("party", "Juniper Orchard Ltd.", 1, "Juniper Orchard Ltd.", role="plaintiff"),
        proposal("party", "Cedar Trial Ltd.", 1, "Cedar Trial Ltd.", role="defendant"),
        proposal("party", "Cedar Trial Ltd.", 1, "Cedar Trial Ltd.", role={"invalid": True}),
        proposal("court_file_number", "Z-900001", 1, "Action No. Z-900001"),
        proposal("group", "Trial Parties", 1, HEADING.splitlines()[-1], members=["Juniper Orchard Ltd.", "Cedar Trial Ltd."]),
        proposal("lawyer", "Cameron Quill", 3, "Lawyer for the plaintiff: Cameron Quill"),
        proposal("address", "125 Orchard Street\nHarbour, BC V8Z 9Z9", 3, "125 Orchard Street Harbour, BC V8Z 9Z9"),
        proposal("email", "filings@juniper.example", 3, "Email: filings@juniper.example"),
        proposal("claim", "Orchard crates delivery agreement", 2, "Cedar Trial Ltd. agreed to deliver 50 orchard crates."),
        proposal("registry", "Invented registry", 1, "Harbour Registry"),
    ]
    calls = []

    def complete(_adapter, profile, system, prompt, **kwargs):
        calls.append((profile, system, prompt))
        return json.dumps({"suggestions": proposals})

    monkeypatch.setattr(LocalCompatibleAdapter, "complete", complete)
    return calls


@pytest.fixture
def intake(served):
    proc, family = served
    version = family.versions.get()
    run = ExtractionRun.objects.create(
        version=version.document_version, generation=1, profile="synthetic", status=ExtractionRun.Status.READY,
    )
    SourceBlock.objects.bulk_create([
        SourceBlock(run=run, order=page, page=page, origin="embedded", block_type="page", text=content)
        for page, content in enumerate((HEADING, FACTS, ENDORSEMENT), 1)
    ])
    profile = AiProfile.objects.create(
        name="Synthetic local model", kind=AiProfile.Kind.LOCAL_OLLAMA, model_id="synthetic:latest",
        base_url="http://localhost:11434",
    )
    url = f"{BASE}/pleadings/{family.pk}/suggestions/local"
    return proc, version, run, url, {"profile_id": profile.pk, "version_id": version.pk, "consent": True}


def test_local_generation_bounds_ollama_threads_and_honours_profile_timeout(api, intake, monkeypatch):
    _, _, _, url, inputs = intake
    profile = AiProfile.objects.get(pk=inputs["profile_id"])
    requests = []

    def capture(request, *, timeout):
        requests.append((json.loads(request.data), timeout))
        return BytesIO(json.dumps({"message": {"content": json.dumps({"suggestions": []})}}).encode())

    monkeypatch.setattr("caseorg_core.ai.services.providers._chat_open", capture)
    response = api.post(url, inputs, format="json")
    assert response.status_code == 200, response.json()
    (payload, timeout), = requests
    assert payload["options"]["num_thread"] == 2
    assert timeout == profile.timeout_s


def test_local_proposals_are_source_checked_and_saved_one_at_a_time(api, intake, model):
    proc, version, run, url, inputs = intake
    response = api.post(url, inputs, format="json")
    assert response.status_code == 200, response.json()
    result = response.json()
    assert len(result["suggestions"]) == 8
    address = next(row for row in result["suggestions"] if row["kind"] == "address")
    assert address["quote"] == "125 Orchard Street\nHarbour, BC V8Z 9Z9"
    assert result["source"] == {
        "label": version.document_version.evidence_item.label, "version": 1, "reading_id": run.pk,
    }
    assert model[0][0].destination == "local_ai"
    assert all(text in model[0][2] for text in (HEADING.strip(), FACTS.strip(), ENDORSEMENT.strip()))
    assert not Party.objects.exists()
    assert not ClaimIssue.objects.exists()
    assert not PartyGroup.objects.exists()
    assert not version.paragraphs.exists()
    proc.refresh_from_db()
    assert proc.court_file_number == ""

    for row in result["suggestions"]:
        first = api.post(f"{url}/confirm", {"token": row["token"]}, format="json")
        assert first.status_code == 200, first.json()
        retry = api.post(f"{url}/confirm", {"token": row["token"]}, format="json")
        assert retry.status_code == 200, retry.json()
    proc.refresh_from_db()
    assert proc.court_file_number == "Z-900001"
    assert proc.registry == ""
    assert set(proc.parties.values_list("role", "side")) == {("plaintiff", "opposing"), ("defendant", "ours")}
    assert PartyGroup.objects.get(kind=PartyGroup.Kind.CUSTOM).members.count() == 2
    assert CaseRole.objects.get(role=CaseRole.Role.LAWYER).acts_for.get().role == "plaintiff"
    assert PartyIdentifier.objects.get(value="filings@juniper.example").source == PartyIdentifier.Source.AI
    assert PartyAddress.objects.get(proceeding=proc).line1 == "125 Orchard Street"
    link = ParagraphClaimLink.objects.select_related("claim", "paragraph").get()
    assert link.paragraph.text == "Cedar Trial Ltd. agreed to deliver 50 orchard crates."
    assert link.claim.local_id == "A1"
    assert link.claim.title == "Orchard crates delivery agreement"
    assert link.claim.advanced_by.role == "plaintiff"
    assert version.paragraphs.count() == 1


def test_generation_needs_consent_and_a_local_model_and_rejects_chats(api, intake, model):
    _, version, _, url, inputs = intake
    no_consent = {**inputs, "consent": "true"}
    assert api.post(url, no_consent, format="json").status_code == 400
    assert api.post(url, {**inputs, "version_id": version.pk + 100}, format="json").status_code == 409
    hosted = AiProfile.objects.create(name="Hosted", kind=AiProfile.Kind.OPENAI, model_id="synthetic")
    assert api.post(url, {**inputs, "profile_id": hosted.pk}, format="json").status_code == 403
    profile = AiProfile.objects.get(pk=inputs["profile_id"])
    AiProfile.objects.filter(pk=profile.pk).update(base_url="https://outside.example")
    assert api.post(url, inputs, format="json").status_code == 403
    profile.save()
    DocumentVersion.objects.filter(pk=version.document_version_id).update(kind=DocumentVersion.Kind.CHAT)
    assert api.post(url, inputs, format="json").status_code == 400
    assert not model


def test_confirmation_cannot_replay_after_reading_change_or_grant_revocation(api, intake, model):
    proc, version, run, url, inputs = intake
    generated = api.post(url, inputs, format="json")
    token = generated.json()["suggestions"][0]["token"]
    assert api.post(f"{url}/confirm", {"token": f"{token}tampered"}, format="json").status_code == 409
    other = Proceeding.objects.create(code="other-case", label="Other case")
    assert api.post(url.replace(proc.code, other.code), inputs, format="json").status_code == 404
    ExtractionRun.objects.create(version=run.version, generation=2, profile="second", status=ExtractionRun.Status.READY)
    assert api.post(f"{url}/confirm", {"token": token}, format="json").status_code == 409
    UseGrant.objects.filter(
        proceeding=proc, acquisition__evidence_item_id=version.document_version.evidence_item_id,
    ).update(status=UseGrant.Status.REVOKED)
    assert api.post(f"{url}/confirm", {"token": token}, format="json").status_code == 404
    assert api.post(url, inputs, format="json").status_code == 404
    assert len(model) == 1
    assert not ProceedingParty.objects.exists()


def test_local_policy_checked_before_model_and_after_generation(api, user, intake, model, monkeypatch, settings):
    _, version, _, url, inputs = intake
    settings.REVIEW_POLICY_LOCAL_AI_PROTECTED = False
    item = version.document_version.evidence_item
    hold = Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, created_by=user)
    assert api.post(url, inputs, format="json").status_code == 403
    assert not model
    hold.delete()

    def complete(*args, **kwargs):
        Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, created_by=user)
        return '{"suggestions": []}'

    monkeypatch.setattr(LocalCompatibleAdapter, "complete", complete)
    assert api.post(url, inputs, format="json").status_code == 403


def test_confirmation_leaves_an_independently_edited_court_field_untouched(api, intake, model):
    proc, _, _, url, inputs = intake
    generated = api.post(url, inputs, format="json").json()
    token = next(row["token"] for row in generated["suggestions"] if row["kind"] == "court_file_number")
    Proceeding.objects.filter(pk=proc.pk).update(court_file_number="CHANGED")
    assert api.post(f"{url}/confirm", {"token": token}, format="json").status_code == 409
    proc.refresh_from_db()
    assert proc.court_file_number == "CHANGED"


@pytest.mark.parametrize("reason", ["strike", "omit", "correct"])
@pytest.mark.parametrize("offset", [None, FACTS.index("1. Cedar")])
def test_review_invalidates_an_outstanding_claim_and_hides_removed_words(api, intake, model, user, reason, offset):
    _, version, _, url, inputs = intake
    before = api.post(url, inputs, format="json").json()
    claim = next(row for row in before["suggestions"] if row["kind"] == "claim")
    line = FACTS.splitlines()[1][3:]
    start = line.index("50")
    version.paragraphs.create(
        part="Part 1: Statement of facts", label="1", page=2, text=line,
        source_offset=offset, created_by=user,
        marks={"manual": True, "struck": [[start, start + 2]]} if reason == "strike" else None,
        left_out=reason == "omit", corrected_text=line.replace("50", "60") if reason == "correct" else "",
    )
    stale = api.post(f"{url}/confirm", {"token": claim["token"]}, format="json")
    assert stale.status_code == 409 and not ClaimIssue.objects.exists()
    after = api.post(url, inputs, format="json")
    assert after.status_code == 200, after.content
    assert "The promised crates were not delivered." in model[-1][2]
    assert not any(row["kind"] == "claim" for row in after.json()["suggestions"])
    if reason != "correct":
        assert "50 orchard crates" not in model[-1][2]
        assert ("agreed to deliver" in model[-1][2]) == (reason == "strike")


def test_a_review_change_during_generation_discards_the_answer(api, intake, user, monkeypatch):
    _, version, _, url, inputs = intake

    def review(*args, **kwargs):
        version.paragraphs.create(
            part="Part 1: Statement of facts", label="1", page=2, text=FACTS.splitlines()[1][3:],
            source_offset=FACTS.index("1. Cedar"), left_out=True, created_by=user,
        )
        return json.dumps({"suggestions": []})

    monkeypatch.setattr(LocalCompatibleAdapter, "complete", review)
    assert api.post(url, inputs, format="json").status_code == 409


def test_a_claim_title_cannot_bring_back_a_number_the_pdf_struck_out():
    from . import local_suggest

    text = "Part 1: FACTS\n1. Delivery 900 50 crates."
    start = text.index("900")
    marks = {1: {"struck": [[start, start + 3]]}}
    answer = json.dumps({"suggestions": [proposal("claim", "Delivery of 900 crates", 1, "50 crates.")]})
    row, = local_suggest._parse(answer, [(1, "50 crates.")], [(1, text)], marks)
    assert row["value"] == "50 crates."


@pytest.mark.parametrize("corrected", [True, False])
def test_rerunning_with_a_more_precise_division_keeps_the_saved_response_and_review(api, intake, user, model, corrected):
    from caseorg_legal.register.paragraph_detect import detect_and_store

    proc, version, run, url, inputs = intake
    page = ("Part 1: Response to Facts\nDivision 1 – Response to Facts\n"
            "1. The seller admits receipt.\n2. The seller denies payment.\n"
            "Division 2 – Defendant’s Version of Facts\n" + FACTS.split("\n", 1)[1])
    run.blocks.filter(page=2).update(text=page)
    line = FACTS.splitlines()[1][3:]
    prior = version.paragraphs.create(
        part="Division 2 – defendant’s version of facts", label="1", source_label="1",
        page=2, page_spans=[[0, 2]], source_offset=page.index("1. Cedar"), text=line, order=1,
        corrected_text=line.replace("50", "60") if corrected else "", created_by=user,
    )
    before = api.post(url, inputs, format="json").json()
    claims = [r for r in before["suggestions"] if r["kind"] == "claim"]
    if corrected:
        assert claims == []
    else:
        claim, = claims
        saved = api.post(f"{url}/confirm", {"token": claim["token"]}, format="json")
        assert saved.status_code == 200, saved.json()
        assert ParagraphClaimLink.objects.get().paragraph_id == prior.pk
    assert version.paragraphs.count() == 1

    for expected in (3, 0):
        result = detect_and_store(proc, version.family_id, version.pk, user)
        assert result["created"] == expected
        assert version.paragraphs.count() == 4
    prior.refresh_from_db()
    assert prior.corrected_text == (line.replace("50", "60") if corrected else "")
    assert [p.label for p in version.paragraphs.order_by("order")] == ["1", "2", "1", "2"]
    if not corrected:
        assert ParagraphClaimLink.objects.get().paragraph_id == prior.pk

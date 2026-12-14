from datetime import date, datetime, timezone
from io import BytesIO
import zipfile

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from caseorg_core.cases.models import Party, PartyGroup, Proceeding, ProceedingParty
from caseorg_core.correspondence.models import Correspondence, CorrespondenceReceiptSettings, EmailMessage
from caseorg_core.correspondence.services.receipt import compute_deemed_received_date
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(username="corrtest", password="pw")


@pytest.fixture
def client_authed(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def case_setup(db):
    p = Proceeding.objects.create(code="C1", court="BCSC", court_file_number="S-000008", title="Test Action")
    alice = Party.objects.create(name="Alice Sample", short_name="Alice")
    bob = Party.objects.create(name="Bob Sample", short_name="Bob")
    carol = Party.objects.create(name="Carol Sample", short_name="Carol")
    pp_a = ProceedingParty.objects.create(proceeding=p, party=alice, role=ProceedingParty.Role.PLAINTIFF)
    pp_b = ProceedingParty.objects.create(proceeding=p, party=bob, role=ProceedingParty.Role.DEFENDANT)
    pp_c = ProceedingParty.objects.create(proceeding=p, party=carol, role=ProceedingParty.Role.DEFENDANT)
    defendants_group = PartyGroup.objects.create(
        proceeding=p,
        kind=PartyGroup.Kind.ROLE,
        role=ProceedingParty.Role.DEFENDANT,
        name="Defendants",
    )
    return p, pp_a, pp_b, pp_c, defendants_group


def _make_email(user, proceeding: Proceeding, label: str, subject: str, sent_at: datetime, in_evidence: bool = False):
    blob, _ = Blob.objects.get_or_create(
        sha256=f"{label:<64}"[:64].replace(" ", "a"),
        defaults={"size": 64, "media_type": "message/rfc822", "relative_path": f"test/{label}.eml"},
    )
    item = EvidenceItem.objects.create(label=label, title=subject, created_by=user, area="correspondence")
    ver = DocumentVersion.objects.create(
        evidence_item=item,
        number=1,
        blob=blob,
        kind="email",
        original_name=f"{label}.eml",
        created_by=user,
    )
    acq = Acquisition.objects.create(
        evidence_item=item,
        blob=blob,
        original_filename=f"{label}.eml",
        method=Acquisition.Method.OTHER,
        origin_proceeding=proceeding,
        request_id=f"req-{label}",
        created_by=user,
    )
    UseGrant.objects.create(acquisition=acq, proceeding=proceeding, status=UseGrant.Status.APPROVED, reviewed_by=user)
    corr = Correspondence.objects.create(
        evidence_item=item,
        type=Correspondence.Type.EMAIL,
        subject=subject,
        sent_at=sent_at,
        sent_at_reported=sent_at.isoformat(),
        in_evidence=in_evidence,
    )
    EmailMessage.objects.create(
        correspondence=corr,
        native_version=ver,
        parser_version="test",
    )
    return item, corr


def test_deemed_receipt_cutoff_rules():
    cfg = CorrespondenceReceiptSettings(
        enabled=True,
        cutoff_time="16:00",
        timezone="America/Vancouver",
        roll_weekends=True,
    )
    # Tuesday 2026-04-14 15:59 PDT (UTC-7 -> 22:59Z): before 16:00 -> same day
    res_before = compute_deemed_received_date(datetime(2026, 4, 14, 22, 59, tzinfo=timezone.utc), cfg)
    assert res_before is not None
    assert res_before.date == date(2026, 4, 14)
    assert res_before.rolled is False

    # Tuesday 2026-04-14 16:00 PDT (23:00Z): at/after 16:00 -> Wednesday 2026-04-15
    res_after = compute_deemed_received_date(datetime(2026, 4, 14, 23, 0, tzinfo=timezone.utc), cfg)
    assert res_after is not None
    assert res_after.date == date(2026, 4, 15)
    assert res_after.rolled is True

    # Friday 2026-04-17 16:30 PDT (23:30Z): rolls across weekend to Monday 2026-04-20
    res_friday = compute_deemed_received_date(datetime(2026, 4, 17, 23, 30, tzinfo=timezone.utc), cfg)
    assert res_friday is not None
    assert res_friday.date == date(2026, 4, 20)
    assert res_friday.rolled is True

    # Saturday 2026-04-18 10:00 PDT (17:00Z): weekend rolls to Monday 2026-04-20
    res_sat = compute_deemed_received_date(datetime(2026, 4, 18, 17, 0, tzinfo=timezone.utc), cfg)
    assert res_sat is not None
    assert res_sat.date == date(2026, 4, 20)
    assert res_sat.rolled is True

    # With roll_weekends=False, Saturday before 16:00 stays Saturday and does not say "weekday"
    cfg_no_wk = CorrespondenceReceiptSettings(
        enabled=True,
        cutoff_time="16:00",
        timezone="America/Vancouver",
        roll_weekends=False,
    )
    res_sat_no_wk = compute_deemed_received_date(datetime(2026, 4, 18, 17, 0, tzinfo=timezone.utc), cfg_no_wk)
    assert res_sat_no_wk is not None
    assert res_sat_no_wk.date == date(2026, 4, 18)
    assert res_sat_no_wk.rolled is False
    assert "weekday" not in res_sat_no_wk.reason.lower()


def test_receipt_settings_api_and_email_evidence_toggle(client_authed, user, case_setup):
    p, *_ = case_setup
    # Update receipt cutoff settings (including toggling roll_weekends off and back on)
    r = client_authed.patch(
        "/api/correspondence/receipt-settings",
        {"cutoff_time": "17:00", "timezone": "America/Vancouver", "roll_weekends": False},
        format="json",
    )
    assert r.status_code == 200
    assert r.json()["cutoff_time"] == "17:00"
    assert r.json()["roll_weekends"] is False

    # Legacy alias weekdays_only still works and round-trips through roll_weekends
    r2 = client_authed.patch(
        "/api/correspondence/receipt-settings",
        {"weekdays_only": True},
        format="json",
    )
    assert r2.status_code == 200
    assert r2.json()["roll_weekends"] is True

    # Tuesday 16:30 PDT is now BEFORE 17:00 cutoff -> same day
    item, _ = _make_email(user, p, "COR-0100", "Service of Notice",
                          datetime(2026, 4, 14, 23, 30, tzinfo=timezone.utc), in_evidence=False)
    item.area = "correspondence"
    item.save(update_fields=["area"])
    detail = client_authed.get(f"/api/proceedings/{p.code}/correspondence/{item.label}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["in_evidence"] is False
    assert data["deemed_received_date"] == "2026-04-14"
    assert data["deemed_received_rolled"] is False

    # Toggle in_evidence on -> True
    tog = client_authed.patch(
        f"/api/proceedings/{p.code}/correspondence/{item.label}/evidence-status",
        {"in_evidence": True},
        format="json",
    )
    assert tog.status_code == 200
    assert tog.json()["in_evidence"] is True
    assert tog.json()["evidence_label"].startswith("EV-")


def test_letter_templates_and_docx_download(client_authed, case_setup):
    p, _pp_a, _pp_b, _pp_c, defendants_group = case_setup
    r = client_authed.post(
        f"/api/proceedings/{p.code}/letter-templates",
        {
            "name": "Defendants Settlement Offer",
            "audience": "opposing_counsel",
            "scope": "case",
            "target_group_id": defendants_group.id,
            "default_classification": "without_prejudice",
            "default_delivery_method": "email",
            "subject_template": "Re: {{case_title}} ({{court_file_number}})",
            "body_template": "Dear {{recipient_name}},\n\nPlease review our proposal on behalf of the Plaintiff.",
        },
        format="json",
    )
    assert r.status_code == 201
    tpl = r.json()
    assert tpl["target_group"]["name"] == "Defendants"

    dl = client_authed.get(f"/api/proceedings/{p.code}/letter-templates/{tpl['id']}/download")
    assert dl.status_code == 200
    assert "wordprocessingml" in dl["Content-Type"]
    with zipfile.ZipFile(BytesIO(dl.content)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        assert "WITHOUT PREJUDICE" in xml.upper()
        assert "Defendants" in xml
        assert "S-000008" in xml


def test_letter_version_download_uses_snapshot_and_checks_entry_and_case(client_authed, case_setup):
    p, *_ = case_setup
    base = f"/api/proceedings/{p.code}/case-correspondence"
    letter = client_authed.post(base, {"subject": "Draft", "body_text": "Original body"}, format="json").json()
    earlier = letter["versions"][0]["id"]
    url = f"{base}/{letter['id']}"
    edited = client_authed.post(f"{url}/versions", {
        "stage": "draft", "body_snapshot": "Replacement body",
    }, format="json")
    assert edited.status_code == 201
    path = f"/versions/{earlier}/download"
    dl = client_authed.get(f"{url}{path}")
    assert dl.status_code == 200
    assert "draft-v1.docx" in dl["Content-Disposition"]
    with zipfile.ZipFile(BytesIO(dl.content)) as zf:
        xml = zf.read("word/document.xml").decode()
        assert "Original body" in xml
        assert "Replacement body" not in xml
    other = client_authed.post(base, {"subject": "Other letter"}, format="json").json()
    assert client_authed.get(f"{base}/{other['id']}{path}").status_code == 404
    p2 = Proceeding.objects.create(code="C2", court="BCSC", court_file_number="S-000004", title="Another case")
    assert client_authed.get(f"/api/proceedings/{p2.code}/case-correspondence/{letter['id']}{path}").status_code == 404


def test_letter_upload_retries_create_one_copy_and_never_restore_revoked_access(client_authed, case_setup):
    p, *_ = case_setup
    base = f"/api/proceedings/{p.code}/case-correspondence"
    letter = client_authed.post(base, {"subject": "Letter", "body_text": "Working copy"}, format="json").json()
    url = f"{base}/{letter['id']}"

    def upload(key, data=b"First save"):
        return client_authed.post(f"{url}/upload-version", {
            "file": SimpleUploadedFile("letter.txt", data), "stage": "draft", "idempotency_key": key,
        }, format="multipart")

    first = upload("save-1")
    assert first.status_code == 201, first.content
    assert first.json()["version_count"] == 2
    saved = next(v for v in first.json()["versions"] if v["is_current"])
    assert saved["evidence"]["label"].startswith("COR-")
    assert client_authed.get(f"{url}/versions/{saved['id']}/download").status_code == 404
    retry = upload("save-1")
    assert retry.status_code == 201
    assert retry.json()["versions"] == first.json()["versions"]
    assert upload("save-1", b"Different save").status_code == 409
    assert upload("x" * 129).status_code == 400
    assert Acquisition.objects.count() == 1
    latest = upload("save-2", b"New save")
    assert latest.status_code == 201
    assert latest.json()["version_count"] == 3
    assert upload("save-1").json()["versions"] == latest.json()["versions"]
    UseGrant.objects.filter(acquisition__evidence_item__label=saved["evidence"]["label"]).update(
        status=UseGrant.Status.REVOKED,
    )
    assert upload("save-1").status_code == 404
    assert Acquisition.objects.count() == 2
    assert client_authed.get(url).json()["version_count"] == 3


def test_case_correspondence_lifecycle_versions_and_promote_evidence(client_authed, user, case_setup):
    p, pp_a, _pp_b, _pp_c, defendants_group = case_setup

    # 1. Create outbound letter From Alice -> To Defendants (collective group), classified as Privileged
    r = client_authed.post(
        f"/api/proceedings/{p.code}/case-correspondence",
        {
            "channel": "letter",
            "direction": "outgoing",
            "subject": "Request for Document Production",
            "classification": "privileged",
            "status": "draft",
            "from_entries": [{"kind": "party", "id": pp_a.id, "name": "Alice Sample"}],
            "to_entries": [{"kind": "group", "id": defendants_group.id, "name": "Defendants"}],
            "body_text": "Draft 1 body text.",
        },
        format="json",
    )
    assert r.status_code == 201
    entry = r.json()
    assert entry["from_entries"][0]["name"] == "Alice Sample"
    assert entry["to_entries"][0]["name"] == "Defendants"
    assert entry["classification"] == "privileged"
    assert entry["version_count"] == 1
    assert entry["has_signed_version"] is False

    # 2. Add a signed version
    r2 = client_authed.post(
        f"/api/proceedings/{p.code}/case-correspondence/{entry['id']}/versions",
        {
            "stage": "signed",
            "body_snapshot": "Final signed letter body.",
            "dated_on": "2026-04-15",
            "summary": "Signed by Alice Sample",
        },
        format="json",
    )
    assert r2.status_code == 201
    assert r2.json()["has_signed_version"] is True
    assert r2.json()["version_count"] == 2

    # 3. Download .docx of letter
    dl = client_authed.get(f"/api/proceedings/{p.code}/case-correspondence/{entry['id']}/download")
    assert dl.status_code == 200
    with zipfile.ZipFile(BytesIO(dl.content)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        assert "Request for Document Production" in xml
        assert "Final signed letter body." in xml

    # 4. Upload a signed copy file (goes through vault intake)
    pdf_upload = SimpleUploadedFile("signed_letter.pdf", b"%PDF-1.4\n%test\n%%EOF\n", content_type="application/pdf")
    r_up = client_authed.post(
        f"/api/proceedings/{p.code}/case-correspondence/{entry['id']}/upload-version",
        {"file": pdf_upload, "stage": "signed", "summary": "Signed scan"},
        format="multipart",
    )
    assert r_up.status_code == 201
    assert r_up.json()["version_count"] == 3
    assert any(v["evidence"] and v["evidence"].get("label") for v in r_up.json()["versions"])
    # The uploaded letter is correspondence (COR-), never evidence.
    uploaded = [v["evidence"]["label"] for v in r_up.json()["versions"] if v["evidence"]]
    assert {EvidenceItem.objects.get(label=label).area for label in uploaded} == {"correspondence"}

    # 5. Promote to Evidence
    r_prom = client_authed.post(
        f"/api/proceedings/{p.code}/case-correspondence/{entry['id']}/promote-evidence",
        {},
        format="json",
    )
    assert r_prom.status_code == 200
    assert r_prom.json()["in_evidence"] is True
    assert r_prom.json()["promoted_evidence"]["label"].startswith("EV-")
    # Promoting makes an evidence copy; the letter itself stays correspondence.
    ev_copy = EvidenceItem.objects.get(label=r_prom.json()["promoted_evidence"]["label"])
    assert ev_copy.area == "" and ev_copy.copied_from.area == "correspondence"

    # 6. Log an email into Case Correspondence with deemed received date
    _make_email(user, p, "COR-0200", "Settlement Follow-Up", datetime(2026, 4, 14, 23, 30, tzinfo=timezone.utc))
    r_em = client_authed.post(
        f"/api/proceedings/{p.code}/case-correspondence/from-email",
        {"email_label": "COR-0200", "classification": "without_prejudice"},
        format="json",
    )
    assert r_em.status_code == 201
    assert r_em.json()["source_email"]["label"] == "COR-0200"
    assert r_em.json()["correspondence_date"] is not None


def test_register_party_group_create_and_filter(client_authed, case_setup):
    p, _pp_a, _pp_b, _pp_c, defendants_group = case_setup
    r = client_authed.post(
        f"/api/proceedings/{p.code}/documents",
        {
            "doc_type_code": "other_unclassified",
            "display_label": "Joint Response of the Defendants",
            "party_group_id": defendants_group.id,
            "is_paper_only": True,
        },
        format="json",
    )
    assert r.status_code == 201
    body = r.json()
    assert body["party_group"]["id"] == defendants_group.id
    assert body["party_group"]["name"] == "Defendants"

    listed = client_authed.get(f"/api/proceedings/{p.code}/documents?party_group={defendants_group.id}")
    assert listed.status_code == 200
    assert any(item["display_label"] == "Joint Response of the Defendants" for item in listed.json()["items"])

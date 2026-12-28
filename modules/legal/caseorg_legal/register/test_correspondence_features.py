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
    p = Proceeding.objects.create(code="C1", court="BCSC", court_file_number="S-260100", title="Test Action")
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
    item = EvidenceItem.objects.create(proceeding=proceeding, label=label, title=subject, created_by=user, area="correspondence")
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
        assert "S-260100" in xml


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
    p2 = Proceeding.objects.create(code="C2", court="BCSC", court_file_number="S-260101", title="Another case")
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


def test_letter_requests_track_responses_independently(client_authed, user, case_setup, settings, tmp_path):
    from caseorg_core.sync.export_scope import ExportScope
    from caseorg_legal.register.models import CorrespondenceRequestActivity

    settings.VAULT_DIR = tmp_path
    proceeding, *_ = case_setup
    base = f"/api/proceedings/{proceeding.code}/case-correspondence"

    def create(url, payload, expected=201):
        response = client_authed.post(url, payload, format="json")
        assert response.status_code == expected, response.content
        return response.json()

    letter = create(base, {"subject": "Request for records", "body_text": "Draft text"})
    url = f"{base}/{letter['id']}"
    assert client_authed.get(f"{url}/requests").json() == {"requests": [], "activity": []}
    draft = letter["versions"][0]
    create(f"{url}/request-activity", {"kind": "draft", "version_id": draft["id"]})

    dispatch = client_authed.post(f"{url}/upload-version", {
        "file": SimpleUploadedFile("dispatch.txt", b"Dispatched letter"), "stage": "sent_copy",
    }, format="multipart")
    assert dispatch.status_code == 201, dispatch.content
    copy = next(version for version in dispatch.json()["versions"] if version["stage"] == "sent_copy")
    create(f"{url}/request-activity", {"kind": "dispatch", "version_id": copy["id"]})

    first, second = [
        create(f"{url}/requests", {
            "subject": subject, "responsible_party": "Sample Custodian", "asked_on": "2026-02-01",
            "deadline": deadline, "deadline_source": "Request letter, paragraph 2",
        })
        for subject, deadline in (("Invoices", "2026-03-01"), ("Receipts", "2026-04-01"))
    ]
    reply = create(base, {"subject": "Invoices reply", "direction": "incoming", "body_text": "First batch"})
    reply_url = f"{base}/{reply['id']}"
    uploaded = client_authed.post(f"{reply_url}/upload-version", {
        "file": SimpleUploadedFile("reply.txt", b"First batch"), "stage": "received_copy",
    }, format="multipart")
    assert uploaded.status_code == 201, uploaded.content
    version = next(v for v in uploaded.json()["versions"] if v["stage"] == "received_copy")
    link = {"request_id": first["id"], "entry_id": reply["id"], "version_id": version["id"]}
    response_activity = create(f"{url}/request-activity", {"kind": "response", **link})
    activity_ids = {response_activity["id"]}
    assert ExportScope(user).allowed(CorrespondenceRequestActivity, activity_ids) == activity_ids
    create(f"{url}/request-activity", {"kind": "partial", "request_id": first["id"]})
    current = client_authed.get(f"{url}/requests").json()
    assert [row["status"] for row in current["requests"]] == ["partial", "open"]
    assert next(row for row in current["activity"] if row["kind"] == "response")["request_id"] == first["id"]
    assert current["activity"][-1]["actor"] == "corrtest"
    assert current["activity"][-1]["created_at"]
    assert client_authed.get(url).json()["status"] == dispatch.json()["status"]

    create(f"{url}/request-activity", {"kind": "close", "request_id": first["id"]})
    assert [row["id"] for row in client_authed.get(f"{base}/requests").json()] == [second["id"]]
    create(f"{url}/request-activity", {"kind": "reopen", "request_id": first["id"]})
    assert [row["id"] for row in client_authed.get(f"{base}/requests").json()] == [first["id"], second["id"]]

    UseGrant.objects.filter(acquisition__evidence_item__label=version["evidence"]["label"]).update(
        status=UseGrant.Status.REVOKED,
    )
    create(f"{url}/request-activity", {"kind": "response", **link}, expected=404)
    assert "Invoices reply" not in client_authed.get(f"{url}/requests").content.decode()
    assert not ExportScope(user).allowed(CorrespondenceRequestActivity, activity_ids)
    assert client_authed.get(reply_url).status_code == 200
    assert client_authed.get(url).status_code == 200


def test_request_and_activity_replay_on_another_device(user, case_setup, settings, tmp_path):
    from caseorg_core.sync import applier, serializer
    from caseorg_core.sync.models import SyncDevice
    from caseorg_core.sync.s3_testing import SPOKE, wipe_synced_rows
    from caseorg_legal.register.models import CorrespondenceEntry, CorrespondenceRequest, CorrespondenceRequestActivity

    settings.VAULT_DIR = tmp_path
    proceeding, *_ = case_setup
    origin = CorrespondenceEntry.objects.create(proceeding=proceeding, subject="Records", created_by=user)
    request = CorrespondenceRequest.objects.create(
        origin=origin, subject="Invoices", responsible_party="Sample Custodian",
        asked_on=date(2026, 2, 1), status="partial", created_by=user,
    )
    activity = CorrespondenceRequestActivity.objects.create(
        origin=origin, request=request, kind="partial", created_by=user,
    )
    recorded_at = activity.created_at
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    device, _ = SyncDevice.mint("Request replay desktop", SPOKE, user)
    changes = serializer.export_changes(device, since=0, limit=500)["changes"]
    assert {"register.CorrespondenceRequest", "register.CorrespondenceRequestActivity"} <= {
        change["model"] for change in changes
    }

    wipe_synced_rows()
    for _ in range(2):
        result = applier.apply_batch(changes, default_user=user)
        assert not result["errors"] and not result["skipped"], result
    restored = CorrespondenceRequestActivity.objects.get()
    assert restored.request.status == "partial"
    assert restored.request.origin == restored.origin
    assert restored.created_by == user
    assert restored.created_at == recorded_at


def test_the_list_gives_the_first_sentence_of_a_letter_written_here(client_authed, case_setup):
    p, *_ = case_setup
    base = f"/api/proceedings/{p.code}/case-correspondence"
    client_authed.post(base, {"subject": "Reminder", "body_text": "Dear Dana,\n\nI wrote on 21 May 2024. Please answer."},
                       format="json")
    client_authed.post(base, {"subject": "Scan"}, format="json")
    rows = {r["subject"]: r["first_line"] for r in client_authed.get(base).json()["items"]}
    assert rows == {"Reminder": "I wrote on 21 May 2024.", "Scan": ""}


def test_written_letters_follow_the_same_search_and_filters_as_the_mail_list(client_authed, case_setup):
    p, alice, *_ = case_setup
    base = f"/api/proceedings/{p.code}/case-correspondence"
    draft = {
        "subject": "In-app parcel", "body_text": "Dear Sir,\n" + "a" * 1200 + "\n서명  완료",
        "from_entries": [{"kind": "party", "id": alice.id}],
        "to_entries": [{"name": "Mr To", "email": "lee@example.invalid"}],
        "cc_entries": [{"name": "Ms Copy", "email": "sam@example.invalid"}],
        "correspondence_date": "2026-04-14", "classification": "privileged",
    }
    for letter in [draft, {"subject": "Sent", "status": "sent", "sent_on": "2026-04-15"},
                   {"subject": "Incoming", "direction": "incoming", "status": "received",
                    "correspondence_date": "2026-04-13"}]:
        assert client_authed.post(base, letter, format="json").status_code == 201

    def find(q="", **filters):
        result = client_authed.get(base, {"written": "1", "q": q, **filters})
        assert result.status_code == 200
        assert all("body_text" not in row for row in result.json()["items"])
        return {row["subject"] for row in result.json()["items"]}

    assert find('from:Alice to:lee to:"Mr To" cc:SAM subject:"app parcel"') == {"In-app parcel"}
    assert find("서명 완료", **{"from": "Alice", "to": "sam@example.invalid"}) == {"In-app parcel"}
    assert find("case:C1 type:letter to:sam") == {"In-app parcel"}
    assert find("to:sam", to="absent") == set()
    assert find("before:2026-04-15", after="2026-04-15") == {"Sent"}
    assert find(direction="received") == {"Incoming"}
    assert find(direction="sent") == {"Sent"}
    assert find("after:2026-04-14", before="2026-04-14") == set()
    assert find("before:2026-04-14", after="2026-04-15") == set()
    assert find("type:letter", type="email") == set()
    assert find("type:letter") == {"In-app parcel", "Incoming", "Sent"}
    for channel in ("fax", "memo", "email"):
        assert client_authed.post(base, {"subject": channel, "channel": channel}, format="json").status_code == 201
    assert find("type:other") == {"memo"}
    assert find("type:fax") == {"fax"}
    assert find("type:email") == {"email"}
    assert find(has_attachment="1") == set()
    assert find(privilege="claimed") == set()  # A letter classification is not an evidence assessment.
    for query in ("case:C2", "cc:lee", "bcc:sam", "type:chat", "privilege:typo", "thread:1",
                  "tag:Parcel", "has:attachment", "subject:unrelated", "not in this letter"):
        assert find(query) == set(), query


def test_restricted_email_never_reappears_as_a_letter_or_matches_a_hidden_label(client_authed, case_setup, user):
    p, *_ = case_setup
    base = f"/api/proceedings/{p.code}/case-correspondence"
    mail, _ = _make_email(user, p, "COR-0987", "West gate", datetime(2026, 4, 12, 12, tzinfo=timezone.utc))
    result = client_authed.post(f"{base}/from-email", {"email_label": mail.label}, format="json")
    assert result.status_code == 201
    assert client_authed.get(base, {"q": mail.label}).json()["items"]
    assert not client_authed.get(base, {"written": "1"}).json()["items"]
    UseGrant.objects.filter(acquisition__evidence_item=mail).update(status=UseGrant.Status.REVOKED)
    assert not client_authed.get(base, {"written": "1"}).json()["items"]
    assert not client_authed.get(base, {"q": mail.label}).json()["items"]


def test_recipient_lookups_follow_people_not_the_number_of_letters(user, case_setup):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from .correspondence_models import CorrespondenceEntry
    from .correspondence_reading import list_correspondence_entries

    p, alice, bob, _, group = case_setup

    def create(n):
        for i in range(n):
            CorrespondenceEntry.objects.create(
                proceeding=p, created_by=user, status="draft" if i % 2 else "sent",
                subject=f"Order {i}", from_entries=[{"kind": "party", "id": alice.pk}],
                to_entries=[{"kind": "group", "id": group.pk}],
                cc_entries=[{"kind": "party", "id": bob.pk, "name": f"Copy {i}"}],
            )

    def read():
        with CaptureQueriesContext(connection) as captured:
            result = list_correspondence_entries(p, q="Carol")["items"]
        for row in result:
            assert row["from_entries"][0]["id"] == alice.pk
            assert row["to_entries"][0]["member_names"] == ["Bob", "Carol"]
            assert row["cc_entries"][0]["name"] == row["subject"].replace("Order", "Copy")
        return len(captured), len(result)

    create(2)
    before, n = read()
    assert n == 2
    create(8)
    after, n = read()
    assert n == 10
    assert after <= before + 1

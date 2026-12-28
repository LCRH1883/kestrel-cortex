"""Draft privilege list (Form 22 Part 4): rows, descriptions, approval, immutability, versions, leaks, Word copy."""

import datetime
import io
import json

import docx
import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from caseorg_core.drafts import wordfile
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import services as review_services
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.sync import applier, registry, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncCasePolicy
from caseorg_core.sync.s3_testing import wipe_synced_rows

from . import schedule as svc
from .models import PrivilegeSchedule, PrivilegeScheduleRow
from .schedule_export import HEADER, build_docx

pytestmark = pytest.mark.django_db
S = PrivilegeAssessment.State
P = "/api/proceedings/PRD1"


def _claim(world, item, *, state=S.ASSERTED, description="Letter to counsel seeking advice", case=None, version=None,
           grounds=("solicitor_client",), other="", rationale=""):
    return review_services.record_assessment(
        item=item, user=world.user, state=state, grounds=list(grounds), other_ground=other,
        private_rationale=rationale, approved_public_description=description, version=version,
        proceeding=world.case if case is None else case,
    )


def _text(data: bytes) -> str:
    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs] + [s.header.paragraphs[0].text for s in d.sections]
    parts += [c.text for t in d.tables for r in t.rows for c in r.cells]
    return "\n".join(parts)


def test_new_models_are_classified():
    assert registry.REGISTRY["production.PrivilegeSchedule"] == registry.MUTABLE
    assert registry.REGISTRY["production.PrivilegeScheduleRow"] == registry.MUTABLE
    assert not [m for m in registry.unclassified() if m.startswith("production.")]


def test_only_current_asserted_claims_in_this_case_are_listed(world):
    listed, _ = world.item(title="Listed")
    potential, _ = world.item()
    reviewed, _ = world.item()
    released, _ = world.item()
    elsewhere, _ = world.item()
    _claim(world, listed, grounds=("litigation", "other"), other="Common interest")
    _claim(world, potential, state=S.POTENTIAL)
    _claim(world, reviewed, state=S.REVIEWED_NO_PRIVILEGE)
    _claim(world, released)
    _claim(world, released, state=S.RELEASED)
    _claim(world, elsewhere, case=world.other)  # another case's claim never counts here
    foreign, _ = world.item(case=world.other)
    _claim(world, foreign, case=None)  # an item this case can't see is never listed
    s = svc.start(world.case, world.user)
    (row,) = s.rows.all()
    assert (row.item, row.doc_number, row.listed_on) == (listed, 1, None)
    assert row.grounds_text == "Litigation privilege; Common interest"
    assert row.description == "Letter to counsel seeking advice"


def test_the_case_claim_wins_over_the_case_wide_one(world):
    item, _ = world.item()
    _claim(world, item, case=None)
    s = svc.start(world.case, world.user)
    assert s.rows.count() == 1
    _claim(world, item, state=S.REVIEWED_NO_PRIVILEGE)  # this case: no claim
    s = svc.refresh(s)
    assert [p["code"] for p in svc.problems(s)] == ["claim_changed"]


def test_an_empty_description_blocks_approval_and_editing_appends_an_assessment(world):
    item, _ = world.item()
    first = _claim(world, item, description="", rationale="Private reason")
    s = svc.start(world.case, world.user)
    assert [p["code"] for p in svc.problems(s)] == ["description_needed"]
    with pytest.raises(svc.ApprovalBlocked):
        svc.approve(s, world.user, checked=True)
    with pytest.raises(svc.ScheduleError, match="Tick"):
        svc.approve(s, world.user, checked=False)
    row = svc.set_description(s.rows.get(), world.user, "  Email to counsel  ")
    assert row.description == "Email to counsel"
    newest = PrivilegeAssessment.objects.get(superseded_by__isnull=True, item=item)
    assert newest.supersedes == first and newest.private_rationale == "Private reason"  # carried, not shown
    assert PrivilegeAssessment.objects.filter(item=item).count() == 2
    s = svc.approve(s, world.user, checked=True)
    assert s.is_approved and s.snapshot_sha256 == svc.snapshot_sha256(s.snapshot)
    assert s.snapshot["rows"][0]["description"] == "Email to counsel"


def test_an_approved_list_never_changes(world):
    item, _ = world.item()
    _claim(world, item)
    s = svc.approve(svc.start(world.case, world.user), world.user, checked=True)
    row = s.rows.get()
    with pytest.raises(DatabaseError), transaction.atomic():
        PrivilegeScheduleRow.objects.filter(pk=row.pk).update(description="changed")
    with pytest.raises(DatabaseError), transaction.atomic():
        PrivilegeSchedule.objects.filter(pk=s.pk).update(snapshot_sha256="0" * 64)
    with pytest.raises(DatabaseError), transaction.atomic():
        PrivilegeScheduleRow.objects.create(schedule=s, order=9, item=item, assessment=row.assessment, doc_number=9)
    with pytest.raises(svc.ScheduleError, match="never changes"):
        svc.set_row_date(row, datetime.date(2024, 1, 1))
    with pytest.raises(svc.ScheduleError, match="never changes"):
        svc.set_description(row, world.user, "new")
    _claim(world, item, description="Later wording")
    assert svc.refresh(s).rows.get().description == "Letter to counsel seeking advice"


def test_version_two_keeps_numbers_lists_new_claims_and_flags_withdrawn_ones(world):
    a, _ = world.item()
    b, _ = world.item()
    _claim(world, a)
    _claim(world, b)
    v1 = svc.approve(svc.start(world.case, world.user), world.user, checked=True)
    with pytest.raises(svc.ScheduleError, match="approved"):
        svc.set_row_date(v1.rows.first(), None)
    c, _ = world.item()
    _claim(world, c)
    _claim(world, a, state=S.RELEASED)
    v2 = svc.start(world.case, world.user)
    with pytest.raises(svc.ScheduleError, match="still a draft"):
        svc.start(world.case, world.user)
    rows = {r.item_id: r for r in v2.rows.all()}
    assert (rows[a.pk].doc_number, rows[b.pk].doc_number, rows[c.pk].doc_number) == (1, 2, 3)
    assert rows[a.pk].listed_on is None and rows[c.pk].listed_on == timezone.localdate()
    assert [p["code"] for p in svc.problems(v2)] == ["claim_changed"]
    with pytest.raises(svc.ScheduleError, match="still claimed"):
        svc.remove_row(rows[b.pk])
    svc.remove_row(rows[a.pk])
    assert sorted(v2.rows.values_list("doc_number", flat=True)) == [2, 3]  # listed numbers never move
    v2 = svc.approve(v2, world.user, checked=True)
    assert v1.rows.count() == 2 and v2.based_on == v1


def test_the_date_comes_from_the_item_or_is_entered_on_the_row(world):
    dated, _ = world.item()
    dated.document_date = datetime.date(2024, 3, 14)
    dated.save()
    undated, _ = world.item()
    _claim(world, dated)
    _claim(world, undated)
    s = svc.start(world.case, world.user)
    rows = {r.item_id: r for r in s.rows.select_related("item")}
    assert rows[dated.pk].doc_date == datetime.date(2024, 3, 14)
    with pytest.raises(svc.ScheduleError, match="already has a date"):
        svc.set_row_date(rows[dated.pk], datetime.date(2020, 1, 1))
    svc.set_row_date(rows[undated.pk], datetime.date(2023, 5, 1))
    assert svc.refresh(s).rows.get(item=undated).doc_date == datetime.date(2023, 5, 1)


def test_private_words_never_reach_the_list(world, client):
    """Planted terms in the subject (title), file name, OCR/AI-readable text, private reasons, restriction basis
    and another case's description: none reaches the API, the snapshot or the Word copy."""
    item, version = world.item(title="PLANTED-SUBJECT re settlement")
    version.original_name = "PLANTED-FILENAME.msg"
    version.save(update_fields=["original_name"])
    ExtractionRun.objects.filter(version=version).update(profile="PLANTED-AI-SUMMARY")
    Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, basis="PLANTED-RESTRICTION",
                               audience=Restriction.Audience.SHARED, created_by=world.user)
    _claim(world, item, description="", rationale="PLANTED-RATIONALE", case=world.other)
    _claim(world, item, description="", rationale="PLANTED-RATIONALE", other="", grounds=("settlement",))
    s = svc.start(world.case, world.user)
    assert s.rows.get().description == ""  # never filled from the subject, file name or AI
    other = PrivilegeAssessment.objects.filter(proceeding=world.other).get()
    assert other.approved_public_description == ""
    review_services.record_assessment(item=item, user=world.user, state=S.ASSERTED, grounds=["settlement"],
                                      approved_public_description="PLANTED-OTHERCASE description",
                                      proceeding=world.other, private_rationale="PLANTED-RATIONALE")
    detail = client.get(f"{P}/privilege-schedules/{s.id}").json()
    svc.set_description(s.rows.get(), world.user, "Settlement correspondence")
    s = svc.approve(s, world.user, checked=True)
    outputs = [json.dumps(detail), json.dumps(client.get(f"{P}/privilege-schedules/{s.id}").json()),
               json.dumps(s.snapshot), _text(build_docx(s))]
    for out in outputs:
        assert "PLANTED" not in out, out[:400]


def test_the_word_copy_is_laid_out_like_part_4(world):
    item, _ = world.item()
    item.document_date = datetime.date(2024, 2, 3)
    item.save()
    _claim(world, item, grounds=("solicitor_client", "litigation"))
    s = svc.approve(svc.start(world.case, world.user), world.user, checked=True)
    data = build_docx(s)
    wordfile.validate(data)
    d = docx.Document(io.BytesIO(data))
    assert d.sections[0].header.paragraphs[0].text == HEADER == "DRAFT — not filed or served"
    (table,) = d.tables
    assert [c.text for c in table.rows[0].cells] == ["Item", "Date", "Description of document",
                                                     "Grounds for claiming privilege", "Date listed"]
    assert [c.text for c in table.rows[1].cells] == ["1", "2024-02-03", "Letter to counsel seeking advice",
                                                     "Litigation privilege; Solicitor-client privilege", ""]
    text = _text(data)
    assert "Part 4" in text and "S-1" in text and item.label not in text
    with pytest.raises(svc.ScheduleError, match="Approve"):
        build_docx(svc.start(world.case, world.user))


def test_the_api_starts_checks_approves_and_exports(world, client):
    item, _ = world.item()
    _claim(world, item, description="")
    res = client.post(f"{P}/privilege-schedules", {}, format="json")
    assert res.status_code == 201, res.json()
    sid, row = res.json()["id"], res.json()["rows"][0]
    assert row["state"] == "description_needed" and row["doc_number"] == 1 and "private_rationale" not in json.dumps(row)
    assert client.post(f"{P}/privilege-schedules/{sid}/export/docx").status_code == 400
    res = client.post(f"{P}/privilege-schedules/{sid}/approve", {"checked": True}, format="json")
    assert res.status_code == 400 and res.json()["problems"][0]["code"] == "description_needed"
    res = client.post(f"{P}/privilege-schedules/{sid}/rows/{row['id']}/description",
                      {"description": "Advice from counsel"}, format="json")
    assert res.status_code == 201 and res.json()["state"] == "ready"
    res = client.patch(f"{P}/privilege-schedules/{sid}/rows/{row['id']}", {"doc_date": "2024-01-09"}, format="json")
    assert res.status_code == 200 and res.json()["doc_date"] == "2024-01-09"
    assert client.post(f"{P}/privilege-schedules/{sid}/approve", {"checked": True}, format="json").status_code == 200
    res = client.post(f"{P}/privilege-schedules/{sid}/export/docx")
    assert res.status_code == 200 and res["Content-Disposition"].endswith('-v1.docx"')
    assert "Advice from counsel" in _text(res.content)
    other = svc.start(world.other, world.user)
    assert client.get(f"{P}/privilege-schedules/{other.id}").status_code == 404
    assert [s["number"] for s in client.get(f"{P}/privilege-schedules").json()] == [1]


def test_an_approved_list_travels_as_one_snapshot(world):
    a, _ = world.item()
    _claim(world, a)
    approved = svc.approve(svc.start(world.case, world.user), world.user, checked=True)
    user = world.user
    # Privileged items stay on this copy unless the case allows privileged sync; the list goes with them.
    changes = serializer.export_local_changes(user, limit=500)["changes"]
    assert not any(c["model"].startswith("production.PrivilegeSchedule") for c in changes)
    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(world.case), allow_privileged_sync=True)
    changes = serializer.export_local_changes(user, limit=500)["changes"]
    (snapshot,) = [c for c in changes if c["model"] == "production.PrivilegeSchedule"]
    assert not any(c["model"] == "production.PrivilegeScheduleRow" for c in changes)
    assert len(snapshot["snapshot"]["rows"]) == 1
    wipe_synced_rows()
    rest = [c for c in changes if c != snapshot]
    applier.apply_batch(rest, default_user=user)
    result = applier.apply_batch([snapshot], default_user=user)
    assert result["applied"] == 1 and not result["errors"], result
    received = PrivilegeSchedule.objects.get()
    assert received.is_approved and received.snapshot_sha256 == approved.snapshot_sha256
    with pytest.raises(DatabaseError), transaction.atomic():
        received.rows.update(description="changed")


@pytest.mark.skipif(not __import__("shutil").which("soffice"), reason="LibreOffice is not installed here")
def test_the_pdf_copy_is_the_word_copy_rendered(world, client):
    item, _ = world.item()
    _claim(world, item, description="Memo to counsel")
    s = svc.approve(svc.start(world.case, world.user), world.user, checked=True)
    res = client.post(f"{P}/privilege-schedules/{s.id}/export/pdf")
    assert res.status_code == 200, res.content[:300]
    assert res.content.startswith(b"%PDF-") and res["Content-Disposition"].endswith('-v1.pdf"')
    import pdfplumber

    with pdfplumber.open(io.BytesIO(res.content)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    assert "DRAFT" in text and "Memo to counsel" in text and item.label not in text
    assert res["X-Pdf-Verified"] == "true"


def test_without_libreoffice_the_pdf_is_marked_unverified(world, client, monkeypatch):
    item, _ = world.item()
    _claim(world, item, description="Memo to counsel")
    s = svc.approve(svc.start(world.case, world.user), world.user, checked=True)

    def missing(data, *args, **kwargs):
        raise wordfile.ConversionFailed("soffice is not installed")

    monkeypatch.setattr(wordfile, "freeze_pdf", missing)
    res = client.post(f"{P}/privilege-schedules/{s.id}/export/pdf")
    assert res.status_code == 200, res.content[:300]
    assert res["X-Pdf-Verified"] == "false" and res["Content-Disposition"].endswith('-v1-UNVERIFIED.pdf"')
    import pdfplumber

    with pdfplumber.open(io.BytesIO(res.content)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    assert "UNVERIFIED" in text and "DRAFT" in text and "Memo to counsel" in text and item.label not in text

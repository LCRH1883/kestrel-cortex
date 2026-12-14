"""Reviewed visibility is generation-specific, locally authorised and off by default."""

from io import BytesIO
from types import SimpleNamespace

import openpyxl
import pytest
from rest_framework.test import APIClient

from caseorg_core.audit.models import AuditEvent
from caseorg_core.documents.models import UseGrant
from caseorg_core.documents.vault import sha256_of
from caseorg_core.search.service import search

from . import fixtures, jobs, sheets, workbook_review
from .models import WorkbookReview
from .tests import anchor, base, client, ingest, process, user  # noqa: F401 (fixtures)


@pytest.fixture
def version(user):
    version = ingest(user, fixtures.statement_xlsx(), "review.xlsx")
    assert process(version).status == "ready"
    return version


def post(client, version, include, **extra):
    return client.post(f"{base(version)}/workbook", {"include": include, **extra}, format="json")


def preview(client, version, groups):
    response = post(client, version, groups)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    sample = response.json()
    assert sample["counts"] == {"rows": 1, "columns": 1, "sheets": 1, "very_hidden": 0}
    assert sample["include"] == sorted(groups)
    assert "Excluded" not in str(sample) and "Other" not in str(sample)
    return sample["preview"]


def apply(client, version, groups):
    token = preview(client, version, groups)
    response = post(client, version, groups, preview=token, confirmed=True)
    assert response.status_code == 202, response.content
    assert WorkbookReview.objects.filter(run__version=version).count() == 1
    return response.json()["generation"]


def test_select_only_rows_and_revert_without_rewriting_earlier_citations(client, user, version):
    url = f"{base(version)}/reader"
    before = client.get(url).json()
    grant = UseGrant.objects.get(acquisition__evidence_item=version.evidence_item)

    def results():
        return search(user, grant.proceeding, "Excluded", kinds=["evidence_passage"])["results"]

    assert "Excluded" not in str(before) and not results()
    assert apply(client, version, ["rows"]) == 2
    assert post(client, version, ["rows"]).status_code == 409
    assert process(version).status == "ready"
    assert not WorkbookReview.objects.exists()
    shown = client.get(url).json()
    assert shown["run"]["details"]["included_hidden"] == ["rows"]
    assert "Excluded sheet" not in str(shown) and "Excluded column" not in str(shown)
    extra = shown["blocks"][-1]
    assert extra["key"] == "s1:r4" and extra["cell_notes"]["B"] == {"hidden": True}
    assert [hit["locator"]["block_id"] for hit in results()] == [extra["id"]]
    start, end = extra["cells"][1]
    pin = anchor(client, version, run_id=shown["run"]["id"], block=extra["key"], start=start, end=end).json()
    assert pin["quote"] == "Excluded row"
    assert apply(client, version, []) == 3
    assert process(version).status == "ready" and not results()
    assert "Excluded" not in str(client.get(url).json())
    earlier = client.get(url, {"anchor": pin["id"]}).json()
    assert earlier["historical"] and earlier["run"]["generation"] == 2
    assert earlier["blocks"][-1] == extra
    assert sha256_of(version.blob.path) == before["sha256"]
    events = AuditEvent.objects.filter(action="extraction.workbook_reviewed").order_by("pk")
    assert [event.detail for event in events] == [
        {"generation": 2, "include": ["rows"]}, {"generation": 3, "include": []},
    ]
    assert not any("Excluded" in str(event.detail) for event in events)


def test_excluding_last_populated_row_replaces_hidden_text_in_reader_and_search(client, user):
    book = openpyxl.Workbook()
    book.active["A1"] = "HiddenOnly"
    book.active.row_dimensions[1].hidden = True
    data = BytesIO()
    book.save(data)
    version = ingest(user, data.getvalue(), "hidden-only.xlsx")
    process(version)
    case = UseGrant.objects.get(acquisition__evidence_item=version.evidence_item).proceeding

    def reread(groups):
        token = post(client, version, groups).json()["preview"]
        assert post(client, version, groups, preview=token, confirmed=True).status_code == 202
        return process(version)

    shown = reread(["rows"])
    assert search(user, case, "HiddenOnly", kinds=["evidence_passage"])["results"]
    pin = anchor(client, version, run_id=shown.pk, block="s1:r1", start=0, end=10).json()
    empty = reread([])
    url = f"{base(version)}/reader"
    current = client.get(url).json()
    assert current["run"]["id"] == empty.pk and current["blocks"] == []
    assert not search(user, case, "HiddenOnly", kinds=["evidence_passage"])["results"]
    pinned = client.get(url, {"anchor": pin["id"]}).json()
    assert pinned["historical"] and pinned["blocks"][0]["text"] == "HiddenOnly"


def test_earlier_combined_counts_require_a_visible_only_refresh(client, user, monkeypatch):
    book = openpyxl.Workbook()
    book.active["A1"] = "Visible"
    other = book.create_sheet("Unlisted")
    other.sheet_state = "veryHidden"
    other["A1"], other["A2"] = "Omitted sheet", "Omitted row"
    other.row_dimensions[2].hidden = True
    data = BytesIO()
    book.save(data)
    version = ingest(user, data.getvalue(), "earlier.xlsx")
    original = sheets.extract

    def earlier(*args, **kwargs):
        result = original(*args, **kwargs)
        result.pipeline = "sheets-v2"
        result.details = {"hidden_sheets": 1, "hidden_rows": 0, "hidden_columns": 0}
        return result

    with monkeypatch.context() as old:
        old.setattr(sheets, "extract", earlier)
        prior = process(version)
    url = f"{base(version)}/reader"
    assert client.get(url).json()["run"]["workbook_counts"] is None
    for group in ("sheets", "very_hidden", "rows"):
        assert post(client, version, [group]).status_code == 409
    refresh = post(client, version, []).json()
    assert refresh["counts"] is None and "Omitted" not in str(refresh)
    assert post(client, version, [], preview=refresh["preview"]).status_code == 400
    assert post(client, version, [], preview=refresh["preview"], confirmed=True).status_code == 202
    visible = process(version)
    shown = client.get(url).json()
    counts = {"rows": 1, "columns": 0, "sheets": 0, "very_hidden": 1}
    assert shown["run"]["workbook_counts"] == counts and "Omitted" not in str(shown)
    assert visible.details["included_hidden"] == [] and not WorkbookReview.objects.exists()
    assert post(client, version, ["sheets"]).status_code == 409
    choice = ["very_hidden"]
    sample = post(client, version, choice).json()
    assert sample["counts"] == counts and "Omitted" not in str(sample)
    assert post(client, version, choice, preview=sample["preview"], confirmed=True).status_code == 202
    reviewed = process(version)
    assert reviewed.blocks.get(block_key="s2:r1").text == "Omitted sheet"
    assert not reviewed.blocks.filter(block_key="s2:r2").exists()
    assert prior.blocks.count() == 1 and sha256_of(version.blob.path) == shown["sha256"]


@pytest.mark.parametrize("incorrect", [
    {"hidden_rows": -1}, {"hidden_columns": True}, {"hidden_sheets": "1"}, {"very_hidden_sheets": 2},
])
def test_inconsistent_counts_cannot_authorise_hidden_cells(incorrect):
    details = {"hidden_rows": 0, "hidden_columns": 0, "hidden_sheets": 1, "very_hidden_sheets": 0}
    assert workbook_review.counts(SimpleNamespace(details=details | incorrect)) is None


def test_scopes_do_not_carry_to_unreviewed_retries(client, version):
    apply(client, version, ["sheets", "columns"])
    run = process(version)
    assert run.status == "ready"
    assert run.blocks.get(block_key="s2:r1").text == "Excluded sheet"
    assert run.blocks.get(block_key="s1:r2").text.endswith("Excluded column")
    assert not run.blocks.filter(block_key="s1:r4").exists()
    jobs.retry(run)
    fresh = process(version)
    assert fresh.details["included_hidden"] == []
    assert not fresh.blocks.filter(text__contains="Excluded").exists()


def test_confirmation_and_signed_review_are_mandatory_and_cannot_be_replayed(client, version):
    token = preview(client, version, ["rows"])
    assert post(client, version, ["rows"], preview=token).status_code == 400
    assert post(client, version, ["rows"], preview=token, confirmed="true").status_code == 400
    assert post(client, version, ["columns"], preview=token, confirmed=True).status_code == 409
    assert post(client, version, ["rows"], preview=token + "bad", confirmed=True).status_code == 409
    assert post(client, version, ["very_hidden"]).status_code == 409
    for group in ("rows", {}, [None], ["rows", "rows"], ["all"]):
        assert post(client, version, group).status_code == 400
    assert version.extraction_runs.count() == 1 and not WorkbookReview.objects.exists()
    apply(client, version, ["rows"])
    assert process(version).status == "ready"
    assert post(client, version, ["rows"], preview=token, confirmed=True).status_code == 409


def test_preview_and_commit_require_current_scope_and_audit(user, client, version, monkeypatch):
    token = preview(client, version, ["rows"])
    assert post(APIClient(), version, []).status_code == 403
    wrong_case = base(version).replace("/C1/", "/C2/")
    assert client.post(wrong_case + "/workbook", {"include": []}, format="json").status_code == 404
    with monkeypatch.context() as denied:
        denied.setattr(workbook_review.policy, "decide", lambda *args, **kw: SimpleNamespace(allowed=False))
        assert post(client, version, ["rows"]).status_code == 404
        assert post(client, version, ["rows"], preview=token, confirmed=True).status_code == 404
    with monkeypatch.context() as failed:
        failed.setattr(workbook_review.audit, "record", lambda *args, **kwargs: None)
        assert post(client, version, ["rows"], preview=token, confirmed=True).status_code == 400
    assert version.extraction_runs.count() == 1 and not WorkbookReview.objects.exists()


@pytest.mark.parametrize("when", ["before", "after", "unpaired"])
def test_worker_rechecks_local_approval_and_permission_before_read_and_publish(
    client, version, monkeypatch, when,
):
    apply(client, version, ["rows"])
    grants = UseGrant.objects.filter(acquisition__evidence_item=version.evidence_item)
    original = sheets.extract
    called = []

    def extract(*args, **kwargs):
        called.append(True)
        result = original(*args, **kwargs)
        grants.update(status="revoked")
        return result

    if when == "before":
        grants.update(status="revoked")
    if when == "unpaired":
        WorkbookReview.objects.all().delete()
    monkeypatch.setattr(sheets, "extract", extract)
    run = process(version)
    assert bool(called) == (when == "after")
    assert run.status == "failed" and run.failed_step == "workbook_review"
    assert not run.blocks.exists() and not WorkbookReview.objects.exists()
    assert "Excluded" not in run.error

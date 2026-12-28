import io

import pikepdf
from fpdf import FPDF

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import UseGrant

from . import document_comparison
from .models import ExtractionRun, Rendition
from .tests import base, client, ingest, process, user  # noqa: F401

ENDPOINT = "/api/proceedings/C1/evidence-comparison"
SHARED = "This statement was prepared for the review of the original agreement."
REPEATED = "The originally agreed conditions remain in effect."


def _pdf(lines):
    pdf = FPDF()
    for first in range(0, len(lines), 3):
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        for index, text in enumerate(lines[first:first + 3]):
            pdf.text(20, 30 + index * 10, text)
    return bytes(pdf.output())


def _pair(client, left, right, endpoint=ENDPOINT):
    return client.get(endpoint, {
        "left": left.evidence_item.label, "left_version": left.number,
        "right": right.evidence_item.label, "right_version": right.number,
    })


def test_amended_document_comparison_has_two_navigable_pinned_sources(client, user, settings):
    original = _pdf([SHARED, "Payment was due on 2026-10-21 for CAD 125.00.", "This paragraph was later removed.", REPEATED])
    revised = _pdf([SHARED, "Payment was due on 2026-10-22 for CAD 150.00.", REPEATED, REPEATED])
    left = ingest(user, original, "original-statement.pdf")
    right = ingest(user, revised, "revised-statement.pdf")
    left_run, right_run = process(left), process(right)
    assert left_run.status == right_run.status == ExtractionRun.Status.READY
    right_run.blocks.filter(page=1).update(origin="ocr")
    initial = _pair(client, left, right)
    assert initial.status_code == 200, initial.content
    assert "no-store" in initial["Cache-Control"]
    result = initial.json()
    assert {"changed", "removed", "added"} == {row["kind"] for row in result["changes"]}
    assert result["change_count"] == 3 and result["compared"] and not result["limited"]
    changed = next(row for row in result["changes"] if row["kind"] == "changed")
    assert changed["numbers_changed"] and not changed["before"]["ocr"] and changed["after"]["ocr"]
    assert changed["before"]["text"] == "Payment was due on 2026-10-21 for CAD 125.00."
    assert changed["after"]["text"] == "Payment was due on 2026-10-22 for CAD 150.00."
    added = next(row for row in result["changes"] if row["kind"] == "added")
    removed = next(row for row in result["changes"] if row["kind"] == "removed")
    assert added["repeated"] and added["after"]["text"] == REPEATED and added["before_context"]["page"]
    assert removed["before"]["text"] == "This paragraph was later removed." and removed["after_context"]["page"]
    assert _pair(client, right, left).json()["pair"] == result["pair"]

    new_run = right.extraction_runs.create(generation=right_run.generation + 1, status="ready")
    new_run.blocks.create(order=1, page=1, block_type="page", text="Different later reading.")
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"comparison"}
    assert _pair(client, left, right).status_code == 503
    assert client.get(f"{ENDPOINT}/choices").status_code == 503
    assert client.get(f"{ENDPOINT}/matches", {"label": left.evidence_item.label, "version": left.number}).status_code == 503
    for side, version in (("left", left), ("right", right)):
        pinned = result[side]["reading"]
        for change in result["changes"]:
            position = (change["before"] or change["before_context"]) if side == "left" else (change["after"] or change["after_context"])
            text = client.get(f"{base(version)}/text", {"reading": pinned, "page": position["page"]})
            assert text.status_code == 200 and text.json()["run"]["id"] == pinned
            assert text.json()["blocks"][0]["id"] == position["block"]
    assert not left.anchors.exists() and not right.anchors.exists()
    assert left.blob.path.read_bytes() == original and right.blob.path.read_bytes() == revised


def test_compare_hides_revoked_side_even_if_revoked_mid_comparison(client, user, monkeypatch):
    left = ingest(user, _pdf([SHARED]), "visible-statement.pdf")
    right = ingest(user, _pdf([SHARED, "A different version was filed on 2026-10-22."]), "revoked-statement.pdf")
    process(left)
    process(right)
    compare = document_comparison.compare

    def revoke(a, b):
        result = compare(a, b)
        UseGrant.objects.filter(proceeding__code="C1", acquisition__evidence_item=right.evidence_item).update(status="revoked")
        return result

    monkeypatch.setattr(document_comparison, "compare", revoke)
    missing = _pair(client, left, right)
    assert missing.status_code == 404 and "revoked-statement" not in missing.content.decode()
    visible = {row["label"] for row in client.get(f"{ENDPOINT}/choices").json()["versions"]}
    assert left.evidence_item.label in visible and right.evidence_item.label not in visible
    assert _pair(client, left, right, ENDPOINT.replace("C1", "C2")).status_code == 404


def test_pinned_file_resolves_older_copy_and_never_accepts_other_version_run(client, user):
    document = ingest(user, _pdf([SHARED]), "pinned.pdf")
    run = process(document)
    old_copy = _pdf([SHARED, "Original reading copy with another line."])
    alternate = ingest(user, old_copy, "reading-copy.pdf")
    run.rendition = Rendition.objects.create(source_version=document, blob=alternate.blob,
                                             kind=Rendition.Kind.OCR_PDF, pipeline_version="fixture")
    run.save(update_fields=["rendition"])
    document.extraction_runs.create(generation=run.generation + 1, status="ready")
    path = f"{base(document)}/file"
    response = client.get(path, {"reading": run.pk, "copy": "reading"})
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    with pikepdf.open(io.BytesIO(b"".join(response.streaming_content))) as pdf:
        assert len(pdf.pages) == 1
    assert client.get(f"{base(alternate)}/text", {"reading": run.pk, "page": 1}).status_code == 404
    assert client.get(f"{base(alternate)}/file", {"reading": run.pk, "copy": "reading"}).status_code == 404
    UseGrant.objects.filter(proceeding=Proceeding.objects.get(code="C1"), acquisition__evidence_item=document.evidence_item
                            ).update(status="revoked")
    assert client.get(path, {"reading": run.pk, "copy": "reading"}).status_code == 404


def test_matches_rank_scoped_overlap_and_keep_unread_exact_copies_separate(client, user):
    original = _pdf([SHARED, REPEATED, "A distinctive third paragraph."])
    left = ingest(user, original, "original.pdf")
    copy = ingest(user, original, "independent-copy.pdf")
    match = ingest(user, _pdf([SHARED, REPEATED]), "similar.pdf")
    weak = ingest(user, _pdf([SHARED, REPEATED, "Unrelated schedule.", "Separate meeting."]), "lower.pdf")
    hidden = ingest(user, _pdf([SHARED, REPEATED, "A distinctive third paragraph.", "Appendix."]), "hidden.pdf")
    for version in (left, match, weak, hidden):
        process(version)
    UseGrant.objects.filter(proceeding__code="C1", acquisition__evidence_item=hidden.evidence_item).update(status="revoked")
    result = client.get(f"{ENDPOINT}/matches", {"label": left.evidence_item.label, "version": left.number})
    assert result.status_code == 200
    assert [v["label"] for v in result.json()["exact"]] == [copy.evidence_item.label]
    assert [v["label"] for v in result.json()["similar"]] == [match.evidence_item.label, weak.evidence_item.label]
    assert _pair(client, left, copy).json()["identical_bytes"]


def test_partial_readings_report_bounded_differences(client, user, monkeypatch):
    left = ingest(user, _pdf([SHARED, "First earlier account.", REPEATED]), "limited-left.pdf")
    right = ingest(user, _pdf([SHARED, "A different clause.", REPEATED]), "limited-right.pdf")
    process(left)
    process(right)
    monkeypatch.setattr(document_comparison, "MAX_CHANGES", 1)
    result = _pair(client, left, right).json()
    assert result["limited"] and result["change_count"] == 2 and len(result["changes"]) == 1


def test_short_passage_containment_is_directional_and_ignores_repetition(client, user):
    clause = "The supplier must record every transfer with its original currency and local posting time"
    left = ingest(user, _pdf([clause]), "clause.pdf")
    right = ingest(user, _pdf([
        "First agreement", "Cover letter", "Schedule 7",
        f"Earlier terms. {clause}. Later terms.", "Another clause", "Final page",
    ]), "appendix.pdf")
    for version in (left, right):
        process(version)
    def results(version):
        return client.get(f"{ENDPOINT}/matches", {
            "label": version.evidence_item.label, "version": version.number,
        }).json()["similar"]
    match, = results(left)
    assert match["label"] == right.evidence_item.label
    assert match["containment"] == 1 and match["overlap"] == 0
    assert not results(right)
    assert not document_comparison.shingles(["a b c d", "e f g h"])
    assert len(document_comparison.shingles([clause, clause])) == len(document_comparison.shingles([clause]))

"""An amended pleading from file to worksheet: a word processor's PDF, read, numbered and marked."""

import pytest

from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.extraction import pdf_marks
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.test_pdf_marks import word_pdf
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

pytestmark = pytest.mark.django_db

AMENDED = [
    [("Part 1: STATEMENT OF FACTS", "")],
    [("1. The Plaintiff supplies roofing tiles from a yard in Burnaby, British Columbia.", "")],
    [("2. The Defendant ordered 400 pallets of slate tiles on March 3, 2024.", "")],
    [("3. On October 27, 2025 the Defendant started a second action against the Plaintiff.", "U")],
    [("3.", "S"), ("4.", "U"), (" The transfer application was ", ""), ("opposed", "S"), (" ", ""), ("brought", "U"),
     (" by the Defendant.", "")],
    [("4. The Defendant gave the Plaintiff no notice of the application at all.", "S")],
    [("5. The Defendant relied on a report it had not disclosed.", "")],
    [("6. The Plaintiff asked for the report in November 2025.", "")],
]


def test_an_amended_word_pdf_is_numbered_and_marked_from_the_file(user, client, tmp_path):  # noqa: F811
    version = ingest(user, word_pdf(tmp_path, AMENDED).read_bytes(), "amended-claim.pdf")
    run = process(version)
    assert run.status == ExtractionRun.Status.READY, run.error

    case = Proceeding.objects.get(code="C1")
    party = ProceedingParty.objects.filter(proceeding=case).first()
    family = client.post(
        "/api/proceedings/C1/documents",
        {"doc_type_code": "nocc", "display_label": "Amended claim", "party_id": party.id,
         "evidence_label": version.evidence_item.label, "meaningful_date": "2025-12-01", "date_kind": "filed",
         "status": "active"},
        format="json",
    )
    assert family.status_code == 201, family.content
    family = family.json()
    url = f"/api/proceedings/C1/documents/{family['id']}/versions/{family['versions'][0]['id']}/paragraphs"

    found = client.post(f"{url}/detect")
    assert found.status_code == 201, found.content
    rows = {p["label"]: p for p in found.json()["paragraphs"]}
    assert list(rows) == ["1", "2", "3", "4", "5", "6"], "the struck-out 3 and the removed old 4 are not counted"

    def marked(label, kind):
        row = rows[label]
        return [" ".join(row["text"][a:b].split()) for a, b in (row["marks"] or {}).get(kind, [])]

    assert rows["1"]["marks"] is None
    assert marked("3", "underlined") == [AMENDED[3][0][0][3:]] and rows["3"]["marks"]["label_added"] is True
    four = rows["4"]["marks"]
    assert (four["old_label"], four["label_added"]) == ("3", True)
    assert marked("4", "struck") == ["opposed", AMENDED[5][0][0]], "the removed paragraph stays, struck out"
    assert marked("4", "underlined") == ["brought"]

    # A reading made before marks were recorded gets the same ones from its file, once.
    blocks = SourceBlock.objects.filter(run=run, page__isnull=False)
    recorded = {b.page: b.geometry["marks"] for b in blocks}
    assert any(recorded[1].values())
    for block in blocks:
        block.geometry = {k: v for k, v in block.geometry.items() if k != "marks"}
        block.save(update_fields=["geometry"])
    assert pdf_marks.for_run(run) == recorded
    assert all("marks" in b.geometry for b in SourceBlock.objects.filter(run=run, page__isnull=False))

    # Upgrade a previously merged strike on identical page text. Never replace the stored text.
    first = SourceBlock.objects.get(run=run, page=1)
    text = first.text
    first.geometry = {**first.geometry, "marks_version": 1, "marks": {"struck": [[0, 4]]}}
    first.save(update_fields=["geometry"])
    assert pdf_marks.for_run(run) == recorded
    first.refresh_from_db()
    assert first.text == text and first.geometry["marks_version"] == pdf_marks.MARKS_VERSION

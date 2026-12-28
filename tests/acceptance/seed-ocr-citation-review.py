"""Prepare an OCR publication with two affected citations in a disposable demo database."""

import json
import os
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import SourceComment
from caseorg_core.citations.services import Segment, create_text_anchor
from caseorg_core.extraction import fixtures, pdf_review, pdf_review_runtime
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.tests import ingest


def seed():
    if Proceeding.objects.exists() or get_user_model().objects.exists():
        raise RuntimeError("Start with an empty disposable database.")
    username, password = os.environ["DEMO_USERNAME"], os.environ["DEMO_PASSWORD"]
    call_command("seed_demo", "--no-files")
    actor = get_user_model().objects.get(username=username)
    proceeding = Proceeding.objects.get(code="C1", is_synthetic=True)
    client = APIClient(HTTP_HOST="localhost")
    assert client.login(username=username, password=password)

    version = ingest(actor, fixtures.statement_pdf(pages=1), "ocr-citation-review.pdf")
    old_run = version.extraction_runs.get()
    old_run.status, old_run.page_count = ExtractionRun.Status.READY, 1
    old_run.save(update_fields=["status", "page_count"])
    old_quotes = ("Delivery on 5 May", "Receipt 0042")
    new_quotes = ("Delivery on 6 May", "Receipt 0049")
    old_text = "\n".join(old_quotes)
    words = [
        [old_text.index(quote), old_text.index(quote) + len(quote), 0.1, top, 0.5, top + 0.03]
        for quote, top in zip(old_quotes, (0.10, 0.18), strict=True)
    ]
    SourceBlock.objects.create(
        run=old_run, order=1, page=1, block_type="page", origin=SourceBlock.Origin.OCR,
        text=old_text, search_text=old_text.casefold(), words=words,
        page_width=595.28, page_height=841.89,
    )
    citations = []
    for index, (quote, (start, end, *_)) in enumerate(zip(old_quotes, words, strict=True), 1):
        anchor = create_text_anchor(
            version=version, segments=[Segment(page=1, start=start, end=end)], user=actor, run=old_run,
        )
        comment = SourceComment.objects.create(
            proceeding=proceeding, anchor=anchor, body=f"Synthetic citation {index}", created_by=actor,
        )
        citations.append({"id": anchor.pk, "quote": quote, "comment": comment.pk})

    # The corrected receipt starts at a different character offset and has moved on the page.
    new_lines = ("Synthetic OCR heading", *new_quotes)
    recognized = {
        "width": 595.28,
        "height": 841.89,
        "lines": [
            {"text": line, "polygon": [[0.25, top], [0.75, top], [0.75, top + 0.03], [0.25, top + 0.03]],
             "confidence": 0.95}
            for line, top in zip(new_lines, (0.35, 0.48, 0.61), strict=True)
        ],
    }
    label = version.evidence_item.label
    endpoint = f"/api/proceedings/C1/evidence/{label}/versions/{version.number}/pdf-reviews"
    with (
        patch.object(pdf_review, "async_task"),
        patch.object(pdf_review_runtime, "pack_for", return_value=Path(os.environ["OCR_CITATION_FIXTURE"]).parent),
        patch.object(pdf_review_runtime, "infer", return_value=recognized),
    ):
        preview = client.post(endpoint, {"engine": "ocr", "page": 1, "parent": old_run.pk}, format="json")
        assert preview.status_code == 202, preview.content
        review_id = preview.json()["id"]
        assert pdf_review.run_preview(review_id) == "ready"

    return {
        "label": label, "version": version.number, "oldRun": old_run.pk,
        "review": review_id, "keep": citations[0], "replace": citations[1],
        "replacementQuote": new_quotes[1],
    }


Path(os.environ["OCR_CITATION_FIXTURE"]).write_text(json.dumps(seed()), encoding="utf-8")

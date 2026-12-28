"""Reports: Places and things (each with its events) and Transcript excerpts (by witness), in Word and Excel.

Uses the synthetic world of ``test_snapshots`` (C1: E1 on EV-0042, EH on the privileged EV-0901; A12 links both).
"""

import io
import json

from django.utils import timezone
from openpyxl import load_workbook

from caseorg_core.cases.models import EventThing, Party, ProceedingThing, Thing
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_core.transcripts.models import Transcript, TranscriptLine
from caseorg_legal.testimony.models import Excerpt, ExcerptIssue

from .services import reports
from .test_reports import docx_text, make
from .test_snapshots import M_HIDDEN_EVENT, _source, w  # noqa: F401  (fixture)


def sheet_text(content: bytes) -> str:
    ws = load_workbook(io.BytesIO(content)).active
    return "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)


def test_new_kinds_are_word_and_excel():
    assert reports.REPORT_KINDS["places_and_things"] == ("docx", "xlsx")
    assert reports.REPORT_KINDS["transcript_excerpts"] == ("docx", "xlsx")


# ------------------------------------------------------------------ places and things


def test_places_and_things_each_with_its_events_and_audience(w):
    pier = Thing.objects.create(name="Pier 7 warehouse", kind="place", aliases=["the pier"], notes="Gate code 4471")
    ProceedingThing.objects.create(proceeding=w["c1"], thing=pier)
    EventThing.objects.create(event=w["e1"], thing=pier, involvement="where_it_happened")
    EventThing.objects.create(event=w["eh"], thing=pier, involvement="mentioned")
    unused = Thing.objects.create(name="Spare crane", kind="object")
    ProceedingThing.objects.create(proceeding=w["c1"], thing=unused)

    data, _, files = make(w, "places_and_things", options={"include_notes": True})
    (entry,) = data["things"]  # only things in the chosen events
    assert (entry["name"], entry["kind_label"], entry["aliases"]) == ("Pier 7 warehouse", "Place", ["the pier"])
    assert [e["involvement"] for e in entry["events"]] == [["Where it happened"], ["Mentioned"]]
    assert entry["notes"] == "Gate code 4471"
    text = docx_text(files["places_and_things.docx"])
    assert "Pier 7 warehouse" in text and "Where it happened" in text and "Stop-work instruction" in text
    assert "Pier 7 warehouse" in sheet_text(files["places_and_things.xlsx"])

    data, omitted, files = make(w, "places_and_things", audience="shareable", options={"include_notes": True})
    (entry,) = data["things"]
    assert [e["involvement"] for e in entry["events"]] == [["Where it happened"]]
    text = json.dumps(data) + docx_text(files["places_and_things.docx"]) + sheet_text(files["places_and_things.xlsx"])
    assert M_HIDDEN_EVENT not in text and "Gate code" not in text and omitted >= 1


# ------------------------------------------------------------------ transcript excerpts


def transcript(w, label, witness=None, privileged=False):
    item, _acq, version, _anchor = _source(w["user"], label, [(w["c1"], UseGrant.Audience.SHAREABLE)], quote="x")
    if privileged:
        PrivilegeAssessment.objects.create(item=item, state="asserted", reviewer=w["user"], reviewed_at=timezone.now())
    run = ExtractionRun.objects.create(version=version, generation=9, profile="transcript-text", status="ready")
    text = "Q.  Where were the boxes?\nA.  Still at the pier.\nQ.  Who said so?"
    block = SourceBlock.objects.create(run=run, order=1, page=12, origin="embedded", text=text, search_text=text,
                                       block_type="page")
    t = Transcript.objects.create(label=f"TR-{label[-4:]}", evidence_item=item, version=version, run=run,
                                  title=f"Discovery {label}", witness=witness, created_by=w["user"],
                                  line_count=3, first_page=12, last_page=12)
    start = 0
    for n, line in enumerate(text.split("\n"), 1):
        TranscriptLine.objects.create(transcript=t, seq=n, page=12, line=n, speaker=line[0], text=line[4:],
                                      block=block, start=start, end=start + len(line))
        start += len(line) + 1
    return t


def excerpt(w, t, side="ours", note="", claim=None, imported=False):
    e = Excerpt.objects.create(proceeding=w["c1"], transcript=t, from_page=12, from_line=1, to_page=12, to_line=2,
                               side=side, note=note, imported=imported, created_by=w["user"])
    if claim is not None:
        ExcerptIssue.objects.create(excerpt=e, claim=claim)
    return e


def test_transcript_excerpts_by_witness_with_page_line_side_and_issues(w):
    lee = Party.objects.get(name="Pat Lee")
    t1 = transcript(w, "EV-0771", witness=lee)
    t2 = transcript(w, "EV-0772", privileged=True)
    excerpt(w, t1, note="Our key admission", claim=w["a12"])
    excerpt(w, t1, side="theirs", imported=True)
    excerpt(w, t2, note="Privileged one")

    data, _, files = make(w, "transcript_excerpts", options={"include_notes": True})
    assert [g["witness"] for g in data["witnesses"]] == ["Pat Lee", "Witness not named"]
    first = data["witnesses"][0]["excerpts"]
    assert [(x["cite"], x["side"], x["issues"]) for x in first] == [
        ("TR-0771 12:1–12:2", "Ours", ["A12"]), ("TR-0771 12:1–12:2", "Theirs (imported)", [])]
    assert first[0]["text"] == "Where were the boxes?\nStill at the pier."
    assert first[0]["note"] == "Our key admission"
    text = docx_text(files["transcript_excerpts.docx"])
    assert "Pat Lee" in text and "12:1–12:2" in text and "Still at the pier." in text and "A12" in text
    assert "TR-0771" in sheet_text(files["transcript_excerpts.xlsx"])

    # Only excerpts on one issue when the report is for that issue.
    data, _, _ = make(w, "transcript_excerpts", filters={"claim": "A12"})
    assert [len(g["excerpts"]) for g in data["witnesses"]] == [1]

    # Shareable: the privileged transcript's excerpt is left out (and counted); notes never go.
    data, omitted, files = make(w, "transcript_excerpts", audience="shareable", options={"include_notes": True})
    assert [g["witness"] for g in data["witnesses"]] == ["Pat Lee"] and omitted >= 1
    text = json.dumps(data) + docx_text(files["transcript_excerpts.docx"]) + sheet_text(files["transcript_excerpts.xlsx"])
    assert "Privileged one" not in text and "Our key admission" not in text and "EV-0772" not in text

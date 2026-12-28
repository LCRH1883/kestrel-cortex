"""Transcripts end to end: upload a .txt, check its layout, read it, look up page:line, cite a range."""

import io

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.citations.models import Anchor
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun

from . import samples as S
from .models import Transcript, TranscriptLine

pytestmark = pytest.mark.django_db
PASSWORD = "a-long-test-password"
T = "/api/proceedings/C1/transcripts"


@pytest.fixture
def user(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


def upload(client, text: str, name="Patel discovery.txt", code="C1") -> str:
    data = {"file": SimpleUploadedFile(name, text.encode(), content_type="text/plain"), "request_id": name}
    resp = client.post(f"/api/proceedings/{code}/transcripts/upload", data, format="multipart")
    assert resp.status_code == 201, resp.content
    return resp.json()["label"]


def read(client, label: str, **extra) -> dict:
    resp = client.post(T, {"label": label, **extra}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


@pytest.fixture
def three(client) -> dict:
    return read(client, upload(client, S.THREE_PAGES), taken_on="2026-06-12")


def test_layout_check_saves_nothing_and_reports_the_layout(client):
    label = upload(client, S.STRAY)
    resp = client.get(f"{T}/check", {"label": label})
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert (body["source"], body["page_count"], body["first_page"], body["last_page"]) == ("text", 3, 44, 46)
    assert body["unexplained"] == 1 and body["unexplained_lines"][0]["text"] == "CERTIFIED COPY"
    assert body["wrapped"] == 1 and body["sample"][0] == {"page": 44, "line": 1, "speaker": "",
                                                          "text": "EXAMINATION FOR DISCOVERY OF DEV PATEL"}
    assert Transcript.objects.count() == 0


def test_read_as_transcript_keeps_lines_and_a_working_copy(client, three):
    t = Transcript.objects.get(id=three["id"])
    assert three["label"].startswith("TR-") and three["taken_on"] == "2026-06-12"
    assert (t.page_count, t.first_page, t.last_page, t.line_count) == (3, 44, 46, 18)
    assert t.run.profile == "transcript-text" and t.run.status == ExtractionRun.Status.READY
    detail = client.get(f"{T}/{t.id}").json()
    assert [45, 5, "", "week. That was my understanding at the time, and I had no reason to doubt it."] in detail["lines"]
    # Each line's offsets point into its page block of the working copy.
    for ln in TranscriptLine.objects.filter(transcript=t).select_related("block"):
        assert ln.block.run_id == t.run_id
        assert ln.block.text[ln.start:ln.end].split()[:2] == ln.text.split()[:2]


def test_range_anchor_and_cite(client, three):
    resp = client.post(f"{T}/{three['id']}/anchor", {"range": "45:4–45:5"}, format="json")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["cite"] == f"{three['label']} 45:4–45:5"
    anchor = Anchor.objects.get(id=body["anchor_id"])
    assert anchor.quote.startswith("A.  I said they would be delivered") and anchor.quote.endswith("doubt it.")
    assert anchor.page_start == anchor.page_end == 2  # the physical page of the working copy
    again = client.post(f"{T}/{three['id']}/anchor", {"range": "45:4-5"}, format="json").json()
    assert again["anchor_id"] == body["anchor_id"]
    across = client.post(f"{T}/{three['id']}/anchor", {"range": "45:9–46:2"}, format="json").json()
    assert len(Anchor.objects.get(id=across["anchor_id"]).segments) == 2
    missing = client.post(f"{T}/{three['id']}/anchor", {"range": "45:30"}, format="json")
    assert missing.status_code == 404 and "45:30" in missing.json()["detail"]


def test_event_from_lines_shows_in_cites(client, three):
    made = client.post(f"{T}/{three['id']}/anchor", {"range": "45:4–45:5"}, format="json").json()
    resp = client.post("/api/proceedings/C1/events", {
        "description": "Patel promised delivery within the week", "precision": "unknown",
        "source": {"anchor_id": made["anchor_id"], "source_text": made["cite"], "wording": made["wording"]},
    }, format="json")
    assert resp.status_code == 201, resp.content
    cites = client.get(f"{T}/{three['id']}/cites").json()
    assert [(c["cite"], c["from"], c["to"]) for c in cites] == [(made["cite"], [45, 4], [45, 5])]


def test_exhibits_named_in_testimony(client, three):
    names = {e["name"]: e["at"] for e in client.get(f"{T}/{three['id']}/exhibits").json()}
    assert names == {"Exhibit 4": [[45, 9]], "Exhibit 2": [[46, 1]]}


def test_300_page_transcript_opens_a_range(client):
    t = read(client, upload(client, S.long_transcript(300), name="Long.txt"))
    assert t["page_count"] == 300 and t["line_count"] == 7500
    body = client.post(f"{T}/{t['id']}/anchor", {"range": "45:12–46:3"}, format="json").json()
    quote = Anchor.objects.get(id=body["anchor_id"]).quote
    assert "Answer 12 on page 45" in quote and "Question 3 on page 46" in quote and "on page 47" not in quote


def test_other_case_cannot_see_it(client, three):
    assert client.get("/api/proceedings/C2/transcripts").json() == []
    assert client.get(f"/api/proceedings/C2/transcripts/{three['id']}").status_code == 404


def test_pdf_transcript_with_printed_line_numbers(client, user):
    from fpdf import FPDF

    from caseorg_core.cases.models import Proceeding
    from caseorg_core.documents.intake import import_file

    doc = FPDF()
    doc.set_font("Courier", size=11)
    for page, rows in ((7, ["Q. Where were you?", "A. At the pier.", "Q. Which pier?"]),
                       (8, ["A. Pier 7, see Exhibit 4.", "Q. Thank you."])):
        doc.add_page()
        doc.cell(0, 8, text=f"Page {page}", align="R", new_x="LMARGIN", new_y="NEXT")
        for n, row in enumerate(rows, 1):
            doc.cell(0, 8, text=f"{n:>2}  {row}", new_x="LMARGIN", new_y="NEXT")
    result = import_file(user=user, stream=io.BytesIO(bytes(doc.output())), filename="pdf transcript.pdf",
                         proceeding=Proceeding.objects.get(code="C1"), request_id="tr-pdf-1", synthetic=True)
    run = result.version.extraction_runs.order_by("-generation").first()
    jobs.run_extraction(run.id)
    label = result.acquisition.evidence_item.label
    check = client.get(f"{T}/check", {"label": label}).json()
    assert check["source"] == "pdf" and (check["first_page"], check["last_page"]) == (7, 8), check
    t = read(client, label)
    lines = client.get(f"{T}/{t['id']}").json()["lines"]
    assert [ln[:2] for ln in lines] == [[7, 1], [7, 2], [7, 3], [8, 1], [8, 2]]
    assert lines[3][2] == "A" and "Pier 7" in lines[3][3]
    body = client.post(f"{T}/{t['id']}/anchor", {"range": "7:2–8:1"}, format="json").json()
    assert "At the pier" in Anchor.objects.get(id=body["anchor_id"]).quote


@pytest.mark.parametrize("codec", ["utf-16", "cp949"])
def test_korean_transcript_import_layout_and_citation_use_the_same_reading(client, codec):
    text = "Page 15\r\n  1  문: 날짜가 언제입니까?\r\n  2  답: 지난 수요일입니다."
    data = {"file": SimpleUploadedFile("reading.txt", text.encode(codec), content_type="text/plain"), "request_id": codec}
    label = client.post(f"{T}/upload", data, format="multipart").json()["label"]
    layout = client.get(f"{T}/check", {"label": label}).json()
    assert [line["speaker"] for line in layout["sample"]] == ["문", "답"]
    t = read(client, label)
    result = client.post(f"{T}/{t['id']}/anchor", {"range": "15:2"}, format="json")
    assert result.status_code == 200, result.content
    assert Anchor.objects.get(pk=result.json()["anchor_id"]).quote == "답: 지난 수요일입니다."
    row = TranscriptLine.objects.get(transcript_id=t["id"], line=2)
    assert row.block.text[row.start:row.end] == "답: 지난 수요일입니다."

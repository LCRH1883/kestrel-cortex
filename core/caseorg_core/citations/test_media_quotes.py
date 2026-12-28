"""What a citation of a recording says: the corrected words, where they came from, and the time."""

import io

import docx
import pytest

from caseorg_core.documents.media_transcribe import edit_word
from caseorg_core.drafts.models import DocumentSourceLink, WorkingDocument

from .models import Anchor
from .test_media_anchor import recording, transcript  # noqa: F401 (fixture)
from .testing import make_source
from .tests import c1, client, post, user  # noqa: F401 (fixtures)

TIME = "0:06.0–0:14.5"
FROM = "From the recording's transcript"


def cite(client, start=6.0, end=14.5, **extra):
    resp = post(client, label="EV-7100", version=1, time=[start, end], **extra)
    assert resp.status_code == 201, resp.content
    return resp.json()


def read(client, anchor_id):
    return client.get(f"/api/proceedings/C1/anchors/{anchor_id}").json()


def note(client, anchor_id, code="C1", **extra):
    return client.post(f"/api/proceedings/{code}/drafts/from-source", {"anchor_ids": [anchor_id], **extra},
                       format="json")


def test_a_citation_quotes_the_corrected_words(client, recording):
    t = transcript(recording)
    edit_word(t, 1, 1, "Heron's")
    edit_word(t, 2, 1, "WORD")  # a segment without word timings
    assert cite(client)["quote"] == "the Heron's landed"
    assert cite(client, 19, 23)["quote"] == "no WORD timings"
    edit_word(t, 1, 1, "")
    assert cite(client)["quote"] == "the heron landed"


def test_words_are_labelled_as_the_recordings_transcript(client, recording):
    assert cite(client, description="Door")["origin_label"] == "The recording (no words quoted)"
    transcript(recording)
    assert cite(client)["origin_label"] == "The recording's transcript"


def test_a_note_and_a_word_draft_carry_the_time_and_the_label(client, recording):
    transcript(recording)
    anchor = cite(client)["id"]
    body = note(client, anchor).json()
    assert body["title"] == f"Note from EV-7100 {TIME}"
    assert f"## EV-7100 · Interview · {TIME} · {FROM}" in body["content"]
    assert f"— EV-7100 v1, {TIME} ({FROM})" in body["content"]
    assert "Manual transcription" not in body["content"]
    assert body["links"][0]["page_label"] == TIME

    word = note(client, anchor, format="docx").json()
    data = WorkingDocument.objects.get(id=word["id"]).head.blob.path.read_bytes()
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    assert f"— EV-7100 v1, {TIME} ({FROM})" in text and "Manual transcription" not in text


def test_a_note_from_a_recording_without_a_transcript_says_no_words_are_quoted(client, recording):
    anchor = cite(client)["id"]
    body = note(client, anchor).json()
    assert "> (no words quoted)" in body["content"] and "no text on this page" not in body["content"]
    word = note(client, anchor, format="docx").json()
    data = WorkingDocument.objects.get(id=word["id"]).head.blob.path.read_bytes()
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    assert "(no words quoted)" in text and "no text on this page" not in text


def test_a_comment_on_a_moment_becomes_a_note_with_the_time(client, recording):
    transcript(recording)
    made = client.post("/api/proceedings/C1/evidence/EV-7100/versions/1/comments",
                       {"anchor_id": cite(client)["id"], "body": "Check this"}, format="json")
    assert made.status_code == 201, made.content
    saved = client.post(f"/api/proceedings/C1/comments/{made.json()['id']}/save-as-note", {}, format="json")
    assert saved.status_code in (200, 201), saved.content
    text = WorkingDocument.objects.latest("id").head.text
    assert f"— EV-7100 v1, {TIME} ({FROM})" in text


def test_a_real_manual_transcription_keeps_its_label(client, user, c1):
    _, version, _ = make_source(user, c1, "EV-7102", [("Typed by hand", "embedded")])
    anchor = Anchor.objects.create(version=version, run=version.extraction_runs.get(), kind=Anchor.Kind.TEXT,
                                   segments=[], page_start=1, page_end=1, quote="Typed by hand",
                                   origin=Anchor.Origin.TRANSCRIPTION, created_by=user)
    assert read(client, anchor.id)["origin_label"] == "Manual transcription"
    assert "· PDF p. 1 · Manual transcription" in note(client, anchor.id).json()["content"]


def test_a_saved_quote_is_kept_and_marked_when_the_transcript_is_corrected_later(client, recording):
    t = transcript(recording)
    made = cite(client)
    assert made["transcript_change"] is None
    before = Anchor.objects.filter(id=made["id"]).values().get()
    edit_word(t, 0, 1, "hearing")  # outside the cited moment
    assert read(client, made["id"])["transcript_change"] is None
    edit_word(t, 1, 1, "Heron's")
    after = read(client, made["id"])
    assert after["transcript_change"] == {"now": "the Heron's landed"}
    assert after["quote"] == "the heron landed"
    assert Anchor.objects.filter(id=made["id"]).values().get() == before
    # The same moment cited again is a new passage: the old one is never reused for other words.
    again = cite(client, reuse=True)
    assert again["id"] != made["id"] and again["transcript_change"] is None
    # A note made from the old passage quotes the words that were saved.
    link = DocumentSourceLink.objects.get(revision__document_id=note(client, made["id"]).json()["id"])
    assert link.original_quote == "the heron landed"


def test_no_mark_without_words_or_without_a_transcript_to_compare(client, recording):
    silent = cite(client)
    t = transcript(recording)
    assert read(client, silent["id"])["transcript_change"] is None
    quoted = cite(client)
    t.delete()  # as on a second computer that does not hold the transcript
    assert read(client, quoted["id"])["transcript_change"] is None


def test_another_case_gets_nothing(client, recording):
    t = transcript(recording)
    made = cite(client)
    edit_word(t, 1, 1, "Heron's")
    assert client.get(f"/api/proceedings/C2/anchors/{made['id']}").status_code == 404
    assert note(client, made["id"], code="C2").status_code == 404

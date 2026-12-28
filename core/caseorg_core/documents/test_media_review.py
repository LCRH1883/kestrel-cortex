"""Checking an audio or video transcript and correcting its words: an overlay, never a change to what was heard."""

import pytest

from caseorg_core.documents.models import DocumentVersion, MediaTranscript

from .test_media import SEGMENTS, WORDS, base, recording, speech  # noqa: F401 (fixtures)
from .tests import client  # noqa: F401 (fixture)


@pytest.fixture
def transcript(recording):
    label, _ = recording
    version = DocumentVersion.objects.get(evidence_item__label=label)
    segments = [[a, b, text, [list(w) for w in words]] for (a, b, text), words in zip(SEGMENTS, WORDS)]
    segments[0][3] = []  # a segment the engine gave no word timings for
    text = " ".join(s[2] for s in segments)
    MediaTranscript.objects.create(version=version, audio_sha256="0" * 64, text=text, machine_text=text,
                                   segments=segments, engine="fake", model_name="small", model_sha256="1" * 64)
    return label


@pytest.mark.django_db(transaction=True)
def test_mark_checked_and_back(client, transcript):
    url = f"{base(transcript)}/transcript"
    resp = client.patch(url, {"status": "checked"}, format="json")
    assert resp.status_code == 200, resp.content
    t = resp.json()["transcript"]
    assert (t["status"], t["checked_by"]) == ("checked", "tester") and t["checked_at"]
    t = client.patch(url, {"status": "candidate"}, format="json").json()["transcript"]
    assert (t["status"], t["checked_by"], t["checked_at"]) == ("candidate", "", None)
    assert client.patch(url, {"status": "rejected"}, format="json").status_code == 400


@pytest.mark.django_db(transaction=True)
def test_word_edits_are_an_overlay_on_what_was_heard(client, transcript):
    url = f"{base(transcript)}/transcript"
    row = MediaTranscript.objects.get()
    heard = (row.machine_text, row.segments)
    resp = client.patch(url, {"edit": {"segment": 1, "word": 1, "text": "Heron's"}}, format="json")
    assert resp.status_code == 200, resp.content
    # A segment without word timings is edited by its words as split on spaces.
    t = client.patch(url, {"edit": {"segment": 0, "word": 2, "text": "started"}}, format="json").json()["transcript"]
    assert t["word_edits"] == {"1:1": "Heron's", "0:2": "started"}
    assert t["text"] == "The meeting started the Heron's landed on the dock"
    row.refresh_from_db()
    assert (row.machine_text, row.segments) == heard and row.text == t["text"]
    # A blank edit puts back the word that was heard.
    t = client.patch(url, {"edit": {"segment": 1, "word": 1, "text": " "}}, format="json").json()["transcript"]
    assert t["word_edits"] == {"0:2": "started"} and "heron landed" in t["text"]
    for bad in ({"segment": 5, "word": 0, "text": "x"}, {"segment": 1, "word": 9, "text": "x"},
                {"segment": 1, "word": 0, "text": "x" * 101}):
        assert client.patch(url, {"edit": bad}, format="json").status_code == 400
    assert client.patch(f"/api/proceedings/C2/evidence/{transcript}/versions/1/transcript", {"status": "checked"},
                        format="json").status_code == 404

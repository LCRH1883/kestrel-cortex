"""Time-range anchors on audio and video evidence (plan CF8)."""

import hashlib

import pytest

from caseorg_core.documents.models import Blob, DocumentVersion, EvidenceItem, MediaTranscript

from . import media
from .models import Anchor
from .testing import grant, make_source
from .tests import c1, client, post, user  # noqa: F401 (fixtures)

SEGMENTS = [[0.0, 2.0, "The meeting starts", [[0.0, 0.6, "The"], [0.6, 1.3, "meeting"], [1.3, 2.0, "starts"]]],
            [6.0, 14.5, "the heron landed", [[6.0, 8.0, "the"], [8.0, 11.0, "heron"], [11.0, 14.5, "landed"]]],
            [20.0, 22.0, "no word timings", []]]


@pytest.fixture
def recording(user, c1):
    digest = hashlib.sha256(b"rec").hexdigest()
    blob = Blob.objects.create(sha256=digest, size=3, media_type="video/mp4", relative_path=f"t/{digest}")
    item = EvidenceItem.objects.create(label="EV-7100", title="Interview", created_by=user, is_synthetic=True)
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name="interview.mp4",
                                             kind=DocumentVersion.Kind.VIDEO, created_by=user)
    grant(user, c1, item, blob)
    return version


def transcript(version, status=MediaTranscript.Status.CANDIDATE):
    return MediaTranscript.objects.create(
        version=version, audio_sha256=version.blob.sha256, text="x", machine_text="x", segments=SEGMENTS,
        duration_s=30.0, engine="fake", model_name="small", model_sha256="m" * 64, status=status)


def test_time_labels():
    assert media.format_time(6) == "0:06.0"
    assert media.format_time(14.46) == "0:14.5"
    assert media.format_time(754.3) == "12:34.3"
    assert media.format_time(3723.0) == "1:02:03.0"
    assert media.range_label(6.0, 14.5) == "0:06.0–0:14.5"


def test_media_anchor_round_trip(client, recording):
    transcript(recording)
    resp = post(client, label="EV-7100", version=1, time=[6.04, 14.5], description="The heron")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["kind"] == "media" and body["version_kind"] == "video"
    assert body["segments"] == [{"start_s": 6.0, "end_s": 14.5}]
    assert body["locator"] == {"kind": "media", "start_s": 6.0, "end_s": 14.5}
    assert body["locator_label"] == "0:06.0–0:14.5"
    assert body["quote"] == "the heron landed" and body["description"] == "The heron"
    assert body["alignment"]["status"] == "not_text"
    again = client.get(f"/api/proceedings/C1/anchors/{body['id']}").json()
    assert again["locator"] == body["locator"] and again["quote"] == body["quote"]
    reused = post(client, label="EV-7100", version=1, time=[6.0, 14.5], description="The heron", reuse=True).json()
    assert reused["id"] == body["id"]
    assert Anchor.objects.get(id=body["id"]).page_start is None


def test_quote_uses_whole_segments_without_word_timings_and_skips_rejected(client, recording):
    transcript(recording)
    body = post(client, label="EV-7100", version=1, time=[1.0, 21.0]).json()
    assert body["quote"] == "meeting starts the heron landed no word timings"
    MediaTranscript.objects.update(status=MediaTranscript.Status.REJECTED)
    assert post(client, label="EV-7100", version=1, time=[1.0, 21.0]).json()["quote"] == ""


def test_media_anchor_without_transcript_has_no_quote(client, recording):
    resp = post(client, label="EV-7100", version=1, time=[0, 3])
    assert resp.status_code == 201, resp.content
    assert resp.json()["quote"] == "" and resp.json()["locator_label"] == "0:00.0–0:03.0"


@pytest.mark.parametrize("body,message", [
    ({"time": [5, 5]}, "after its start"),
    ({"time": [9, 3]}, "after its start"),
    ({"time": [31, 40]}, "after the end of the recording"),
    ({"time": [0, 30000]}, "6 hours"),
])
def test_bad_ranges_are_refused(client, recording, body, message):
    transcript(recording)
    resp = post(client, label="EV-7100", version=1, **body)
    assert resp.status_code == 400 and message in resp.json()["detail"]


def test_time_ranges_only_on_recordings_and_not_mixed(client, user, c1, recording):
    make_source(user, c1, "EV-7101", [("Page text", "embedded")])
    resp = post(client, label="EV-7101", version=1, time=[0, 3])
    assert resp.status_code == 400 and "audio or video" in resp.json()["detail"]
    assert post(client, label="EV-7100", version=1, time=[0, 3], page=1).status_code == 400
    assert post(client, label="EV-7100", version=1, time=[0, 3], start=0, end=2, page=1).status_code == 400


def test_media_anchor_is_scoped(client, recording):
    assert post(client, code="C2", label="EV-7100", version=1, time=[0, 3]).status_code == 404

"""The strip of loudness under a recording: what it measures, when it is made, and that it goes with its item.

Every sound here is made up."""

import base64
import hashlib
import io
import math
import struct
import wave

import pytest

from caseorg_core.documents import fixtures, media_peaks, volumes
from caseorg_core.documents.models import Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review import policy

from .tests import client, upload  # noqa: F401 (fixture)

pytestmark = pytest.mark.django_db(transaction=True)


def sound(parts, rate: int = 8000, channels: int = 1) -> bytes:
    """A tone for each (seconds, loudness 0 to 1)."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        for seconds, loud in parts:
            w.writeframes(b"".join(struct.pack("<h", int(32000 * loud * math.sin(2 * math.pi * 400 * i / rate))) * channels
                                   for i in range(int(seconds * rate))))
    return out.getvalue()


def silent_video() -> bytes:
    import av
    import numpy as np

    out = io.BytesIO()
    with av.open(out, "w", format="mp4") as f:
        stream = f.add_stream("mpeg4", rate=5)
        stream.width, stream.height, stream.pix_fmt = 64, 64, "yuv420p"
        for _ in range(10):
            f.mux(stream.encode(av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), dtype=np.uint8), format="rgb24")))
        f.mux(stream.encode(None))
    return out.getvalue()


@pytest.fixture
def queued(monkeypatch):
    """The tasks started, instead of a queue."""
    tasks = []
    monkeypatch.setattr(media_peaks, "async_task", lambda name, *args, **kw: tasks.append(args))
    return tasks


def add(client, data, name="interview.wav") -> str:  # noqa: F811
    resp = upload(client, data, name=name)
    assert resp.status_code == 201, resp.content
    return resp.json()["label"]


def url(label, code="C1"):
    return f"/api/proceedings/{code}/evidence/{label}/versions/1/peaks"


def values(body) -> list[int]:
    return list(base64.b64decode(body["peaks"]))


# --------------------------------------------------------------------------- measuring


def test_loud_and_quiet_parts_are_where_they_are_in_the_sound():
    per_second, length, points = media_peaks.measure(io.BytesIO(sound([(1, 0.9), (1, 0.0), (0.55, 0.3)], rate=44100, channels=2)))
    assert per_second == 10 and length == pytest.approx(2.55, abs=0.03) and len(points) == 26
    assert min(points[1:9]) > 200 and max(points[11:19]) <= 3 and all(55 < p < 95 for p in points[21:25])


def test_a_very_long_recording_gets_fewer_points_and_keeps_the_loudest(monkeypatch):
    monkeypatch.setattr(media_peaks, "MAX_POINTS", 12)
    per_second, length, points = media_peaks.measure(io.BytesIO(sound([(1.5, 0.01), (0.1, 0.9), (1.4, 0.01)])))
    assert length == 3.0 and per_second == pytest.approx(10 / 3) and len(points) == 10
    assert points[5] > 200 and max(points[:5] + points[6:]) < 10


@pytest.mark.parametrize("data,reason", [(silent_video, "no_sound"), (lambda: b"RIFF not a sound at all" * 40, "unreadable")])
def test_a_file_without_sound_or_that_cannot_be_read_says_why(data, reason):
    with pytest.raises(media_peaks.PeaksError) as failed:
        media_peaks.measure(io.BytesIO(data()))
    assert failed.value.reason == reason


def test_it_stops_itself_when_it_takes_too_long():
    with pytest.raises(media_peaks.PeaksError) as failed:
        media_peaks.measure(io.BytesIO(sound([(1, 0.5)])), stop_after=-1)
    assert failed.value.reason == "too_long"


# --------------------------------------------------------------------------- drawing one item


def test_drawn_once_for_two_starts_and_the_recording_is_unchanged(client, isolated_vault, queued):  # noqa: F811
    data = sound([(1, 0.8), (1, 0.1)])
    label = add(client, data)
    assert client.get(url(label)).json()["state"] == "none"
    assert client.post(url(label)).json()["state"] == "working"
    assert client.post(url(label)).status_code == 202 and len(queued) == 1
    media_peaks.run(*queued[0])
    body = client.get(url(label)).json()
    assert body["state"] == "ready" and body["per_second"] == 10 and body["duration_s"] == 2.0 and len(values(body)) == 20
    assert set(body) == {"state", "reason", "per_second", "duration_s", "peaks"}  # no place in the store
    client.post(url(label))
    assert len(queued) == 1  # drawn already
    blob = DocumentVersion.objects.get(evidence_item__label=label).blob
    assert hashlib.sha256(blob.path.read_bytes()).hexdigest() == blob.sha256 and not blob.path.stat().st_mode & 0o222
    assert Blob.objects.count() == 1


def test_a_failure_is_told_and_can_be_tried_again(client, isolated_vault, queued, monkeypatch):  # noqa: F811
    label = add(client, sound([(1, 0.5)]))
    client.post(url(label))

    def broken(*a, **k):
        raise media_peaks.PeaksError("unreadable")
    with monkeypatch.context() as m:
        m.setattr(media_peaks, "measure", broken)
        media_peaks.run(*queued[0])
    body = client.get(url(label)).json()
    assert (body["state"], body["reason"], body["peaks"]) == ("failed", "unreadable", "")
    assert client.post(url(label)).json()["state"] == "working" and len(queued) == 2
    media_peaks.run(*queued[0])  # the first start, seen again by the queue, does nothing
    assert client.get(url(label)).json()["state"] == "working"
    media_peaks.run(*queued[1])
    assert client.get(url(label)).json()["state"] == "ready"


def test_work_that_was_given_up_can_be_started_again(client, isolated_vault, queued, monkeypatch):  # noqa: F811
    label = add(client, sound([(1, 0.5)]))
    client.post(url(label))
    now = media_peaks.time.time()
    monkeypatch.setattr(media_peaks.time, "time", lambda: now + media_peaks.ABANDONED_S + 1)
    assert client.get(url(label)).json()["state"] == "none"
    assert client.post(url(label)).json()["state"] == "working" and len(queued) == 2


def test_nothing_starts_when_the_drive_is_not_connected(client, isolated_vault, queued, monkeypatch):  # noqa: F811
    label = add(client, sound([(1, 0.5)]))

    def offline(self):
        raise volumes.VolumeOffline("Made-up drive")
    monkeypatch.setattr(Blob, "path", property(offline))
    resp = client.post(url(label))
    assert resp.status_code == 409 and resp.json()["code"] == "volume_offline" and "Made-up drive" in resp.json()["detail"]
    assert not queued and client.get(url(label)).json()["state"] == "none"


# --------------------------------------------------------------------------- who may see it


def test_only_a_recording_the_case_may_read_has_a_strip(client, isolated_vault, queued, monkeypatch):  # noqa: F811
    label = add(client, sound([(1, 0.5)]))
    letter = upload(client, fixtures.text_pdf([["Made-up letter"]]), name="a.pdf").json()["label"]
    assert client.get(url(letter)).status_code == 404 and client.post(url(letter)).status_code == 404
    assert client.get(url(label, "C2")).status_code == 404 and client.post(url(label, "C2")).status_code == 404
    with monkeypatch.context() as m:
        m.setattr(policy, "decide", lambda *a, **k: policy.Decision(False, "withheld"))
        assert client.get(url(label)).status_code == 404 and client.post(url(label)).status_code == 404
    assert not queued


@pytest.mark.parametrize("how", ["policy", "grant"])
def test_the_task_asks_again_before_it_reads(client, isolated_vault, queued, monkeypatch, how):  # noqa: F811
    label = add(client, sound([(1, 0.5)]))
    client.post(url(label))
    monkeypatch.setattr(media_peaks, "measure", lambda *a, **k: pytest.fail("the recording was read"))
    with monkeypatch.context() as m:
        if how == "policy":
            m.setattr(policy, "decide", lambda *a, **k: policy.Decision(False, "withheld"))
        else:
            UseGrant.objects.filter(acquisition__evidence_item__label=label).update(status="revoked")
        media_peaks.run(*queued[0])
    assert not [p for p in isolated_files() if p.suffix == ".bin"]


def isolated_files():
    from pathlib import Path

    from django.conf import settings
    return [p for p in Path(settings.VAULT_DIR).rglob("*") if p.is_file() and "media-peaks" in p.parts]


def test_erasing_the_item_erases_the_strip(client, isolated_vault, queued):  # noqa: F811
    label = add(client, sound([(1, 0.5)]))
    client.post(url(label))
    media_peaks.run(*queued[0])
    assert len(isolated_files()) == 1
    client.post(f"/api/proceedings/C1/evidence/{label}/trash", {"reason": "Wrong file"}, format="json")
    assert client.get(url(label)).status_code == 404 and len(isolated_files()) == 1  # it may be restored
    resp = client.post(f"/api/proceedings/C1/trash/{label}/erase", {"confirm": label}, format="json")
    assert resp.status_code == 200, resp.content
    assert not EvidenceItem.objects.filter(label=label).exists() and not isolated_files()

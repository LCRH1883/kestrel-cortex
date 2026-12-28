"""A long recording is transcribed in parts: each task does what fits, saves it, and the next one goes on from there.

The engine is a fake that knows what is said when. Second n of the made-up sound has the value n * 500, so the fake can
tell from the sound itself which part of the recording it was given."""

import io
import struct
import wave

import pytest
from django.utils import timezone

from caseorg_core.chats.services import speech_engine
from caseorg_core.documents import media_transcribe as mt
from caseorg_core.documents.models import DocumentVersion, MediaTranscript, MediaTranscriptJob, UseGrant

from .test_media import base, speech  # noqa: F401 (fixtures)
from .tests import client, upload  # noqa: F401 (fixture)

pytestmark = pytest.mark.django_db(transaction=True)

SAID = [(1.0, 4.0, "good morning"), (8.0, 12.0, "the crane was late"), (15.0, 19.5, "who told you"), (24.0, 28.0, "the site office")]


def staircase(seconds: int = 30) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        for n in range(seconds):
            w.writeframes(struct.pack("<h", n * 500) * 8000)
    return out.getvalue()


class Listener:
    """Hears what is said in the part it is given, cut off where the part ends."""

    name = "fake-engine"

    def __init__(self, stop_after: int | None = None):
        self.parts, self.languages, self.stop_after, self.least = [], [], stop_after, 0.2

    def available(self) -> bool:
        return True

    def transcribe(self, audio, *, model_dir, language, should_stop, words=False):
        with wave.open(audio) as w:
            rate, count = w.getframerate(), w.getnframes()
            samples = struct.unpack(f"<{count}h", w.readframes(count))
        assert rate == 16000
        step = next(i for i, v in enumerate(samples) if abs(v - samples[0]) > 250)  # where the next second begins
        begins = round(samples[0] / 500) + 1 - step / rate
        length = count / rate
        self.parts.append((round(begins, 1), round(length, 1)))
        self.languages.append(language)
        out = speech_engine.Result(language=language or "en", language_probability=0.9, duration=length)
        for a, b, text in SAID:
            a, b = max(a - begins, 0.0), min(b - begins, length)
            if b - a > self.least:
                if should_stop() or (self.stop_after is not None and len(out.segments) >= self.stop_after):
                    raise speech_engine.Stopped(out)
                out.segments.append((round(a, 2), round(b, 2), text))
                out.words.append([(round(a, 2), round(b, 2), text)])
        return out


@pytest.fixture
def queued(monkeypatch):
    tasks = []
    monkeypatch.setattr(mt, "async_task", lambda name, *args, **kw: tasks.append((name, args)))
    return tasks


@pytest.fixture
def long(client, isolated_vault, speech, queued, monkeypatch):  # noqa: F811
    """A thirty-second recording, with parts of ten seconds and one part to a task."""
    monkeypatch.setattr(mt, "PART_S", 10)
    monkeypatch.setattr(mt, "BUDGET_S", -1)
    ear = Listener()
    monkeypatch.setattr(speech_engine, "engine", ear)
    label = upload(client, staircase(), name="hearing.wav").json()["label"]
    return f"{base(label)}/transcript", ear


def begin(client, url, **body):  # noqa: F811
    resp = client.post(url, body, format="json")
    assert resp.status_code == 202, resp.content
    return MediaTranscriptJob.objects.order_by("-id").first()


def work(queued, most=20) -> int:
    """Run the queue until it is empty; how many tasks that took."""
    done = 0
    while queued and done < most:
        name, args = queued.pop(0)
        assert name == mt.TASK
        mt.run(*args)
        done += 1
    return done


def test_a_long_recording_gets_one_transcript_from_several_tasks(client, long, queued):
    url, ear = long
    begin(client, url)
    name, args = queued.pop(0)
    mt.run(*args)
    job = client.get(url).json()["job"]
    assert (job["status"], job["done_s"], job["total_s"]) == ("running", 7.0, 30.0)  # "the crane…" was cut: heard again
    assert client.get(url).json()["transcript"] is None and len(queued) == 1
    assert work(queued) > 1
    body = client.get(url).json()
    t = body["transcript"]
    assert body["job"]["status"] == "done" and t["duration_s"] == 30.0 and t["language"] == "en"
    assert [(a, b, text) for a, b, text, _ in t["segments"]] == SAID
    assert t["segments"][1][3] == [[8.0, 12.0, "the crane was late"]]  # word times too, in the recording's own time
    assert t["text"] == "good morning the crane was late who told you the site office"
    assert ear.parts[0] == (0.0, 10.0) and ear.parts[1][0] == 7.0
    assert ear.languages[0] is None and set(ear.languages[1:]) == {"en"}  # detected once, then kept
    assert MediaTranscriptJob.objects.get().partial is None  # kept only while it is needed


def test_parts_go_on_in_one_task_while_there_is_time(client, long, queued, monkeypatch):
    monkeypatch.setattr(mt, "BUDGET_S", 1000)
    url, _ = long
    begin(client, url)
    assert work(queued) == 1 and client.get(url).json()["job"]["status"] == "done"


def test_a_part_that_takes_too_long_keeps_what_was_heard(client, long, queued):
    url, ear = long
    ear.stop_after = 1
    begin(client, url)
    work(queued)
    assert [s[2] for s in client.get(url).json()["transcript"]["segments"]] == [text for *_, text in SAID]


def test_a_computer_that_is_too_slow_says_so_and_does_not_go_round_for_ever(client, long, queued):
    url, ear = long
    ear.stop_after = 0
    begin(client, url)
    assert work(queued) == 1
    job = client.get(url).json()["job"]
    assert job["status"] == "failed" and "smaller speech model" in job["error"]


def test_the_same_task_twice_does_nothing(client, long, queued):
    url, ear = long
    begin(client, url)
    first = queued[0][1]
    mt.run(*first)
    heard, waiting = len(ear.parts), len(queued)
    mt.run(*first)
    second = queued[1][1]
    mt.run(*second)
    mt.run(*second)
    assert len(ear.parts) == heard + 1 and len(queued) == waiting + 1


def test_stopping_and_going_on_later(client, long, queued):
    url, ear = long
    begin(client, url)
    mt.run(*queued.pop(0)[1])
    resp = client.delete(url)
    assert resp.status_code == 200 and resp.json()["job"]["status"] == "failed" and resp.json()["job"]["error"] == "Stopped."
    assert client.delete(url).status_code == 409
    heard = len(ear.parts)
    work(queued)
    assert len(ear.parts) == heard  # the waiting task finds it stopped
    job = begin(client, url)
    assert job.done_s == 7.0  # goes on from what was heard
    work(queued)
    assert [s[2] for s in client.get(url).json()["transcript"]["segments"]] == [text for *_, text in SAID]
    assert [b for b, _ in ear.parts].count(0.0) == 1
    other = begin(client, url, language="fr")
    assert other.done_s == 0  # another language starts at the beginning


def test_stopped_while_a_part_is_being_heard(client, long, queued):
    url, ear = long
    begin(client, url)
    heard = ear.transcribe

    def stopped_meanwhile(*a, **k):
        out = heard(*a, **k)
        client.delete(url)
        return out
    ear.transcribe = stopped_meanwhile
    mt.run(*queued.pop(0)[1])
    job = MediaTranscriptJob.objects.get()
    assert job.status == "failed" and job.done_s == 0 and not queued


def test_permission_is_asked_again_for_every_part(client, long, queued, monkeypatch):
    url, ear = long
    begin(client, url)
    mt.run(*queued.pop(0)[1])
    heard = len(ear.parts)
    monkeypatch.setattr(mt, "_allowed", lambda *a: (False, "privileged"))
    work(queued)
    job = MediaTranscriptJob.objects.get()
    assert job.status == "failed" and "privileged" in job.error and len(ear.parts) == heard
    assert job.partial is None and not MediaTranscript.objects.exists()


def test_a_withdrawn_recording_is_not_heard_further(client, long, queued):
    url, ear = long
    begin(client, url)
    mt.run(*queued.pop(0)[1])
    heard = len(ear.parts)
    UseGrant.objects.update(status="revoked")
    work(queued)
    assert MediaTranscriptJob.objects.get().status == "failed" and len(ear.parts) == heard


def test_a_run_whose_worker_died_does_not_block_the_next(client, long, queued):
    url, _ = long
    job = begin(client, url)
    mt.run(*queued.pop(0)[1])
    assert client.post(url, {}, format="json").status_code == 409
    MediaTranscriptJob.objects.filter(id=job.id).update(heartbeat_at=timezone.now() - 2 * mt.STALE)
    again = begin(client, url)
    job.refresh_from_db()
    assert job.status == "failed" and "stopped responding" in job.error and again.done_s == 7.0


def test_the_page_does_not_load_what_was_heard_so_far(client, long, queued, django_assert_max_num_queries):
    url, _ = long
    begin(client, url)
    mt.run(*queued.pop(0)[1])
    version = DocumentVersion.objects.get()
    assert "partial" in mt.current_job(version, version.evidence_item.proceeding).get_deferred_fields()
    assert "partial" not in client.get(url).json()["job"]


def test_words_begun_at_the_end_of_a_part_are_not_lost(client, long, queued, monkeypatch):
    """A line that begins just before a part ends, after a pause: too little of it to be heard there."""
    said = [(1.0, 4.0, "good morning"), (5.0, 8.6, "the crane was late"), (9.5, 13.0, "number one hundred and eleven")]
    monkeypatch.setattr("caseorg_core.documents.test_media_parts.SAID", said)
    url, ear = long
    ear.least = 0.6
    begin(client, url)
    work(queued)
    assert [(a, b, text) for a, b, text, _ in client.get(url).json()["transcript"]["segments"]] == said


def line(a, b, text):
    return [a, b, text, []]


def test_where_the_next_part_begins():
    said = [line(100, 104, "The plumber measured the floor."), line(590, 593.5, "The engineer opened the gate."),
            line(594, 597, "The roofer counted the ladder.")]
    lines = list(said)
    assert mt.next_start(lines, 600) == 593.7 and lines == said[:2]  # the last line near the end is heard again
    lines = [*said, line(597.5, 597.7, "The engineer checked the old boiler late in the evening.")]
    assert mt.next_start(lines, 600) == 597.2 and lines == said  # a sentence in a fifth of a second: nobody said it
    lines = [*said[:2], line(594, 594.2, "The engineer checked the old boiler late in the evening."), line(598, 600, "Number")]
    assert mt.next_start(lines, 600) == 593.7 and lines == said[:2]
    lines = said[:1]
    assert mt.next_start(lines, 600) == 598 and lines == said[:1]  # then silence: only the last moments again
    assert mt.next_start([], 600) == 598
    lines = [line(570, 600, "One line without an end")]
    assert mt.next_start(lines, 600) == 600 and len(lines) == 1  # never back to where it was


def test_the_next_part_begins_in_a_pause():
    """A line's end is often given a little early: begun there, the next part hears the last word once more."""
    lines = [line(580, 584, "The painter moved the ladder."), line(584.5, 589, "The roofer counted the tiles."),
             line(589, 593.1, "The engineer opened the gate."), line(593.1, 597, "The gardener closed it.")]
    assert mt.next_start(lines, 600) == 584.2 and len(lines) == 1


def test_the_next_part_begins_a_little_before_its_first_line():
    """The start of a line is sometimes given up to a second late."""
    lines = [line(560, 565, "The painter moved the ladder."), line(590, 595, "The roofer counted the tiles.")]
    assert mt.next_start(lines, 600) == 589


def test_many_hurried_lines_do_not_take_a_part_back_to_its_beginning():
    lines = [line(i, i + 0.1, "The engineer checked the old boiler.") for i in range(600)]
    assert mt.next_start(lines, 600) >= 600 - mt.NEAR_S - 1

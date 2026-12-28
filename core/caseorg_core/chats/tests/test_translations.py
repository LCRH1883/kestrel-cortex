"""Chat translations (C5): layers, the batch job, typing and review. The AI is the fake adapter of test_assist:
nothing leaves the test."""

import hashlib
import json

import pytest
from django.utils import timezone

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import providers
from caseorg_core.chats.models import ChatMessage, ChatTranslation, TranslationJob, TranslationLayer, TranslationReview
from caseorg_core.chats.services import imports, translate_job
from caseorg_core.review.models import PrivilegeAssessment

from . import samples as S
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_assist import answers, local_ai  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db

# 12 text messages, alternating senders, one of them Korean.
LINES = [f"2024-10-{13 + i // 6:02d}, {1 + i % 6}:0{i % 6}{S.NB}p.m. - {'Alex Doe' if i % 2 else 'Sam Lee'}: "
         f"{'오늘 늦어요' if i == 5 else f'line {i + 1}'}" for i in range(12)]
CHAT = "\n".join(LINES) + "\n"


@pytest.fixture
def chat(client):
    result = upload(client, CHAT, timezone=VAN, self_name="Sam Lee")
    process(source_for(result["label"]))
    return result["label"]


@pytest.fixture
def small_chunks(monkeypatch):
    monkeypatch.setattr(translate_job, "CHUNK", 5)
    monkeypatch.setattr(translate_job, "CONTEXT", 2)


def make_layer(client, label, **body):
    resp = client.post(f"{chat_base(label)}/translations", {"target_language": "en", "method": "local_ai", **body},
                       format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


def reply(numbers, **extra):
    return json.dumps({"translations": {**{str(n): f"EN {n}" for n in numbers}, **extra}})


def start(client, label, layer, capture):
    with capture(execute=False) as queued:
        resp = client.post(f"{chat_base(label)}/translations/{layer['id']}/start")
    assert resp.status_code == 202, resp.content
    assert len(queued) == 1
    return resp.json()["job_id"]


def progress(client, label, layer):
    return client.get(f"{chat_base(label)}/translations/{layer['id']}").json()


def rows(client, label, layer, lo=1, hi=50, **params):
    got = client.get(f"{chat_base(label)}/translations/{layer['id']}/messages", {"from": lo, "to": hi, **params})
    assert got.status_code == 200, got.content
    return {r["seq"]: r for r in got.json()["translations"]}


def test_chunks_come_back_as_candidates(client, chat, local_ai, answers, small_chunks,
                                        django_capture_on_commit_callbacks):
    layer = make_layer(client, chat)
    assert layer["total"] == 12 and layer["ai_profile"]["name"] == "Fake local" and layer["job"] is None
    answers.extend(["Here you go:\n```json\n" + reply(range(1, 6)) + "\n```", reply(range(6, 11)), reply([11, 12])])
    job_id = start(client, chat, layer, django_capture_on_commit_callbacks)
    translate_job.run(job_id)
    state = progress(client, chat, layer)
    assert state["job"]["status"] == "done" and (state["job"]["done"], state["job"]["total"]) == (12, 12)
    assert state["counts"]["candidate"] == 12 and state["job"]["problems"] == []
    # Each chunk: its own messages to translate, the neighbours only as context, and the untrusted-data warning.
    (system, first), (_, second), _ = answers.prompts
    assert "untrusted" in system and '"en"' in system
    sent = json.loads(second)
    assert [m["n"] for m in sent["translate"]] == [6, 7, 8, 9, 10]
    assert [m["n"] for m in sent["context_before_do_not_translate"]] == [4, 5]
    assert [m["n"] for m in sent["context_after_do_not_translate"]] == [11, 12]
    assert sent["translate"][0]["text"] == "오늘 늦어요"
    # The log on every candidate: who wrote it and the sha256 of the exact request.
    t = ChatTranslation.objects.get(layer_id=layer["id"], seq=3)
    assert (t.status, t.text, t.provider, t.model_id, t.job_id) == ("candidate", "EN 3", "Fake local", "fake-model", job_id)
    assert t.input_sha256 == hashlib.sha256(f"{system}\n\n{first}".encode()).hexdigest()
    assert t.raw_sha256 == ChatMessage.objects.get(run=source_for(chat).current_run, seq=3).raw_sha256
    shown = rows(client, chat, layer, 1, 4)
    assert list(shown) == [1, 2, 3, 4] and shown[3]["status_label"] == "To review"
    # The messages themselves are untouched.
    assert client.get(f"{chat_base(chat)}/messages").json()["messages"][2]["body"] == "line 3"
    # Nothing is left to ask for.
    assert client.post(f"{chat_base(chat)}/translations/{layer['id']}/start").status_code == 400


def test_missing_extra_and_doubled_numbers_are_reported_not_guessed(client, chat, local_ai, answers, small_chunks,
                                                                    django_capture_on_commit_callbacks):
    layer = make_layer(client, chat)
    answers.extend([
        reply([1, 2, 3, 4], **{"99": "not asked", "x": "nor this"}),  # 5 missing, 99 and "x" extra
        '{"translations": {"6": "EN 6", "7": "one", "7": "two", "8": "", "9": "EN 9", "10": "EN 10", "5": "context"}}',
        reply([11, 12]),
    ])
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    job = progress(client, chat, layer)["job"]
    assert job["status"] == "done" and (job["done"], job["total"]) == (9, 12)
    assert {"code": "missing", "messages": [5]} in job["problems"]
    assert {"code": "extra", "messages": [99, "x"]} in job["problems"]
    assert {"code": "repeated", "messages": [7]} in job["problems"]
    assert {"code": "empty", "messages": [8]} in job["problems"]
    assert {"code": "extra", "messages": [5]} in job["problems"]  # a context message is not translated
    assert sorted(rows(client, chat, layer)) == [1, 2, 3, 4, 6, 9, 10, 11, 12]

    # Starting again asks only for what is missing.
    answers.append(reply([5, 7, 8]))
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    assert [m["n"] for m in json.loads(answers.prompts[-1][1])["translate"]] == [5, 7, 8]
    assert progress(client, chat, layer)["counts"]["candidate"] == 12

    # An answer that is not JSON fails the run and saves nothing.
    other = make_layer(client, chat, target_language="ko")
    answers.append("I can't do that.")
    translate_job.run(start(client, chat, other, django_capture_on_commit_callbacks))
    failed = progress(client, chat, other)
    assert failed["job"]["status"] == "failed" and failed["job"]["error"] and failed["counts"]["candidate"] == 0


def test_cancel_stops_between_chunks_and_resume_skips_done(client, chat, local_ai, answers, small_chunks, monkeypatch,
                                                            django_capture_on_commit_callbacks):
    layer = make_layer(client, chat)
    base = f"{chat_base(chat)}/translations/{layer['id']}"
    answers.extend([reply(range(1, 6)), reply(range(6, 11)), reply([11, 12])])
    job_id = start(client, chat, layer, django_capture_on_commit_callbacks)
    assert client.post(f"{base}/start").status_code == 409  # one run at a time
    adapter = type(providers.adapter_for(local_ai))
    fake = adapter.complete

    def complete_then_cancel(self, profile, system, prompt, *, max_tokens, timeout=None):
        out = fake(self, profile, system, prompt, max_tokens=max_tokens, timeout=timeout)
        assert client.post(f"{base}/cancel").json()["cancel_requested"] is True  # while the first chunk is out
        return out

    monkeypatch.setattr(adapter, "complete", complete_then_cancel)
    translate_job.run(job_id)
    monkeypatch.setattr(adapter, "complete", fake)
    state = progress(client, chat, layer)
    assert state["job"]["status"] == "cancelled" and state["job"]["done"] == 5 and len(answers) == 2
    assert sorted(rows(client, chat, layer)) == [1, 2, 3, 4, 5]
    translate_job.run(job_id)  # a repeated task does nothing
    assert len(answers) == 2

    again = start(client, chat, layer, django_capture_on_commit_callbacks)
    translate_job.run(again)
    assert [m["n"] for m in json.loads(answers.prompts[-2][1])["translate"]] == [6, 7, 8, 9, 10]
    state = progress(client, chat, layer)
    assert state["job"]["status"] == "done" and state["job"]["done"] == 12 and state["counts"]["candidate"] == 12

    # A queued run stops at once, and its task then does nothing.
    ko = make_layer(client, chat, target_language="ko")
    queued = start(client, chat, ko, django_capture_on_commit_callbacks)
    assert client.post(f"{chat_base(chat)}/translations/{ko['id']}/cancel").json()["status"] == "cancelled"
    translate_job.run(queued)
    assert TranslationJob.objects.get(job_id=queued).status == "cancelled" and not answers
    assert client.post(f"{chat_base(chat)}/translations/{ko['id']}/cancel").status_code == 409


def test_hosted_ai_follows_the_policy_and_local_ai_is_allowed(client, chat, local_ai, answers, user,
                                                               django_capture_on_commit_callbacks):
    hosted = AiProfile.objects.create(name="Fake hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                      model_id="fake", api_key_env="TEST_KEY")
    open_layer = make_layer(client, chat, method="hosted_ai", target_language="fr-CA")  # allowed while not flagged
    assert open_layer["ai_profile"]["id"] == hosted.id
    queued = start(client, chat, open_layer, django_capture_on_commit_callbacks)

    item = source_for(chat).version.evidence_item
    PrivilegeAssessment.objects.create(item=item, state="asserted", reviewer=user, reviewed_at=timezone.now())
    base = f"{chat_base(chat)}/translations"
    refused = client.post(base, {"target_language": "en", "method": "hosted_ai"}, format="json")
    assert refused.status_code == 403, refused.content
    # A run queued before the review changed sends nothing either.
    translate_job.run(queued)
    assert TranslationJob.objects.get(job_id=queued).status == "failed" and not answers.prompts
    assert client.post(f"{base}/{open_layer['id']}/start").status_code == 403
    assert not ChatTranslation.objects.exists()

    local = make_layer(client, chat)
    answers.append(reply(range(1, 13)))
    translate_job.run(start(client, chat, local, django_capture_on_commit_callbacks))
    assert progress(client, chat, local)["counts"]["candidate"] == 12

    # A profile must be of the layer's kind, and a typed layer has nothing to send.
    assert client.post(base, {"target_language": "en", "method": "local_ai", "ai_profile": hosted.id},
                       format="json").status_code == 400
    assert client.post(base, {"target_language": "English!", "method": "manual"}, format="json").status_code == 400
    manual = make_layer(client, chat, method="manual")
    assert manual["ai_profile"] is None
    assert client.post(f"{base}/{manual['id']}/start").status_code == 400


def test_accept_range_edit_and_reject_are_logged(client, chat, local_ai, answers, user,
                                                 django_capture_on_commit_callbacks):
    layer = make_layer(client, chat)
    base = f"{chat_base(chat)}/translations/{layer['id']}"
    answers.append(reply(range(1, 13)))
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))

    ranged = client.post(f"{base}/decide", {"status": "approved", "from_seq": 2, "to_seq": 4}, format="json")
    assert ranged.status_code == 200 and ranged.json() == {"decided": 3, "messages": 3, "transcripts": 0}
    assert client.post(f"{base}/decide", {"status": "rejected", "from_seq": 5, "to_seq": 5}, format="json").json() == {
        "decided": 1, "messages": 1, "transcripts": 0}
    edited = client.post(f"{base}/text", {"seq": 6, "text": "  I'm running late today  "}, format="json")
    assert edited.status_code == 200 and edited.json()["status"] == "edited"
    shown = rows(client, chat, layer)
    assert [shown[n]["status"] for n in (1, 2, 4, 5, 6)] == ["candidate", "approved", "approved", "rejected", "edited"]
    assert shown[6]["text"] == "I'm running late today" and shown[6]["provider"] == "Fake local"

    everything = client.post(f"{base}/decide", {"status": "approved"}, format="json")
    # The candidates only: 5 stays rejected, 6 stays edited.
    assert everything.json() == {"decided": 7, "messages": 7, "transcripts": 0}
    shown = rows(client, chat, layer)
    assert shown[5]["status"] == "rejected" and shown[6]["status"] == "edited" and shown[12]["status"] == "approved"
    # A range leaves a rejection alone; naming the one message approves it again.
    assert client.post(f"{base}/decide", {"status": "approved", "from_seq": 4, "to_seq": 6}, format="json").json() == {
        "decided": 0, "messages": 0, "transcripts": 0}
    assert client.post(f"{base}/decide", {"status": "approved", "from_seq": 5}, format="json").json() == {
        "decided": 1, "messages": 1, "transcripts": 0}
    assert client.post(f"{base}/decide", {"status": "rejected"}, format="json").status_code == 400

    log = list(TranslationReview.objects.filter(translation__seq=6).values_list("old_status", "status", "old_text",
                                                                                  "new_text", "decided_by__username"))
    assert log == [("candidate", "edited", "EN 6", "I'm running late today", "tester")]
    assert list(TranslationReview.objects.filter(translation__seq=5).values_list("old_status", "status")) == [
        ("candidate", "rejected"), ("rejected", "approved")]
    assert TranslationReview.objects.count() == 3 + 1 + 1 + 7 + 1
    entry = TranslationReview.objects.first()
    entry.new_text = "changed"
    with pytest.raises(ValueError):
        entry.save()
    with pytest.raises(ValueError):
        entry.delete()


def test_manual_translation(client, chat):
    layer = make_layer(client, chat, method="manual", target_language="ko")
    base = f"{chat_base(chat)}/translations/{layer['id']}"
    first = client.post(f"{base}/text", {"seq": 2, "text": "두 번째 줄"}, format="json")
    assert first.status_code == 200 and first.json()["status"] == "approved" and first.json()["provider"] == ""
    again = client.post(f"{base}/text", {"seq": 2, "text": "둘째 줄"}, format="json")
    assert again.json()["status"] == "edited" and again.json()["id"] == first.json()["id"]
    assert client.post(f"{base}/text", {"seq": 2, "text": "   "}, format="json").status_code == 400
    assert client.post(f"{base}/text", {"seq": 99, "text": "x"}, format="json").status_code == 404
    assert list(TranslationReview.objects.values_list("old_status", "status", "old_text", "new_text")) == [
        ("", "approved", "", "두 번째 줄"), ("approved", "edited", "두 번째 줄", "둘째 줄")]
    listed = client.get(f"{chat_base(chat)}/translations").json()["layers"]
    assert [(x["target_language"], x["method_label"], x["counts"]["edited"]) for x in listed] == [("ko", "Typed by hand", 1)]
    assert ChatMessage.objects.get(run=source_for(chat).current_run, seq=2).body_text == "line 2"


def test_translations_survive_a_re_read(client, chat, local_ai, answers, django_capture_on_commit_callbacks):
    layer = make_layer(client, chat)
    answers.append(reply(range(1, 13)))
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    source = source_for(chat)
    before = source.current_run_id
    # Read again: a new parse of the same bytes, with new message rows.
    imports.reparse(source)
    process(source)
    source.refresh_from_db()
    assert source.current_run_id != before
    shown = rows(client, chat, layer)
    assert sorted(shown) == list(range(1, 13)) and shown[6]["text"] == "EN 6"
    # A message whose number moved is still found by its bytes; nothing is asked for again.
    t = ChatTranslation.objects.get(layer_id=layer["id"], seq=6)
    ChatTranslation.objects.filter(id=t.id).update(seq=60)
    assert rows(client, chat, layer)[6]["id"] == t.id
    assert client.post(f"{chat_base(chat)}/translations/{layer['id']}/start").status_code == 400
    assert client.post(f"{chat_base(chat)}/translations/{layer['id']}/text", {"seq": 6, "text": "Late today"},
                       format="json").json()["id"] == t.id
    # The older parse shows them too.
    old_gen = source.version.extraction_runs.get(id=before).generation
    assert sorted(rows(client, chat, layer, gen=old_gen)) == list(range(1, 13))


def test_a_proceeding_that_cannot_see_the_chat_gets_nothing(client, chat, local_ai, answers,
                                                           django_capture_on_commit_callbacks):
    layer = make_layer(client, chat)
    answers.append(reply(range(1, 13)))
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    other = f"{chat_base(chat, 'C2')}/translations"
    assert client.get(other).status_code == 404
    assert client.post(other, {"target_language": "en", "method": "manual"}, format="json").status_code == 404
    for path in ("", "/messages?from=1&to=5"):
        assert client.get(f"{other}/{layer['id']}{path}").status_code == 404
    for path, body in (("start", {}), ("cancel", {}), ("text", {"seq": 1, "text": "x"}),
                       ("decide", {"status": "approved"})):
        assert client.post(f"{other}/{layer['id']}/{path}", body, format="json").status_code == 404
    assert TranslationLayer.objects.count() == 1 and not TranslationReview.objects.exists()
    assert not ChatTranslation.objects.exclude(status="candidate").exists()
    assert client.get(f"{chat_base(chat)}/translations/{layer['id'] + 99}").status_code == 404


def test_local_numbered_translation_preserves_fragments(client, local_ai, monkeypatch, django_capture_on_commit_callbacks):
    sample = "2024-10-13, 1:00 p.m. - Sam Lee: Filed line 1\n2024-10-13, 1:02 p.m. - Sam Lee: Signed page 2\n"
    label = upload(client, sample, timezone=VAN)["label"]
    process(source_for(label))
    local_ai.model_id = "qwen3.5:4b-q4_K_M"
    local_ai.save()
    layer = make_layer(client, label, target_language="fr")

    def complete(self, profile, system, prompt, **options):
        assert "French" in system and "leading verb" in system
        assert json.loads(prompt) == {"1": "Filed line 1", "2": "Signed page 2"}
        assert options["json_schema"]["properties"]["translations"]["required"] == ["1", "2"]
        return json.dumps({"translations": {"1": "Ligne 1 déposée", "2": "Page 2 signée"}})

    monkeypatch.setattr(providers.LocalCompatibleAdapter, "complete", complete)
    translate_job.run(start(client, label, layer, django_capture_on_commit_callbacks))
    assert list(ChatTranslation.objects.filter(layer_id=layer["id"], status="candidate").order_by("seq")
                .values_list("text", flat=True)) == ["Ligne 1 déposée", "Page 2 signée"]

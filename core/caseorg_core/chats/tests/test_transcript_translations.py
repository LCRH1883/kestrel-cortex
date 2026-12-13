"""Words found in voice-note transcripts by the chat searches, and translations of checked transcripts. The speech
engine and the AI are the fakes of test_transcripts and test_assist: no sound is decoded and nothing leaves the
test."""

import json

import pytest
from django.utils import timezone

from caseorg_core.ai.models import AiProfile
from caseorg_core.chats.models import (ChatTranscript, ChatTranslation, TranscriptTranslation,
                                       TranscriptTranslationReview, TranslationJob)
from caseorg_core.chats.services import transcript_translations, transcripts, translate_job, translations
from caseorg_core.review.models import PrivilegeAssessment

from . import media_samples as M
from .test_api import chat_base, client, source_for, user  # noqa: F401  (fixtures)
from .test_assist import answers, local_ai  # noqa: F401  (fixtures)
from .test_transcripts import CHAT, TEXT, V1, V2, chat, media, models_root, speech, transcribed  # noqa: F401
from .test_translations import make_layer, progress, start

pytestmark = pytest.mark.django_db


def by_name(client, label) -> dict[str, dict]:
    """The chat's transcripts by file name, after a run."""
    out = transcribed(client, label)
    names = {m.id: m.name for m in source_for(label).media_files.all()}
    return {names[t["media"]]: t for t in out["transcripts"]}


def check(client, label, transcript_id, status="checked"):
    resp = client.post(f"{chat_base(label)}/transcripts/{transcript_id}/decide", {"status": status}, format="json")
    assert resp.status_code == 200, resp.content


def message_seqs(label) -> list[int]:
    run_id = source_for(label).current_run_id
    return list(translations.translatable(run_id).order_by("seq").values_list("seq", flat=True))


def reply(numbers, word="EN"):
    return json.dumps({"translations": {str(n): f"{word} {n}" for n in numbers}})


# ------------------------------------------------------------------ search


def test_find_in_this_chat_finds_words_in_transcripts_as_transcript_hits(client, chat, speech):
    found = by_name(client, chat)
    got = client.get(f"{chat_base(chat)}/transcripts/search", {"q": "Blue Heron"})
    assert got.status_code == 200, got.content
    hits = got.json()["hits"]
    assert got.json()["total"] == 2 and [(h["name"], h["seq"]) for h in hits] == [(V1, 3), (V2, 4)]
    assert hits[0]["transcript"] == found[V1]["id"] and "blue heron" in hits[0]["snippet"]
    assert (hits[0]["status_label"], hits[0]["model"]) == ("Not checked", "small")
    # The message search is what it was: a transcript is never message text.
    messages = client.get(f"{chat_base(chat)}/messages", {"q": "heron"}).json()
    assert messages["messages"] == [] and messages["total"] == 0
    assert client.get(f"{chat_base(chat)}/transcripts/search", {"q": "h"}).status_code == 400
    assert client.get(f"{chat_base(chat)}/transcripts/search", {"q": "no such words"}).json()["hits"] == []
    # A rejected transcript is not searched; a checked one is.
    check(client, chat, found[V1]["id"], "rejected")
    check(client, chat, found[V2]["id"])
    hits = client.get(f"{chat_base(chat)}/transcripts/search", {"q": "heron"}).json()["hits"]
    assert [(h["name"], h["status"]) for h in hits] == [(V2, "checked")]
    assert client.get(f"{chat_base(chat, 'C2')}/transcripts/search", {"q": "heron"}).status_code == 404


def test_side_by_side_search_lists_transcript_hits_apart_from_messages(client, chat, speech):
    found = by_name(client, chat)
    url = "/api/proceedings/C1/chats/timeline/search"
    got = client.get(url, {"sources": chat, "q": "heron"})
    assert got.status_code == 200, got.content
    body = got.json()
    assert body["hits"] == [] and body["total"] == 0  # no message says it
    hits = body["transcript_hits"]
    assert [(h["id"], h["col"], h["seq"], h["name"]) for h in hits] == [("0:3", 0, 3, V1), ("0:4", 0, 4, V2)]
    assert hits[0]["at"] < hits[1]["at"] and "heron" in hits[0]["snippet"]
    late = client.get(url, {"sources": chat, "q": "Running late"}).json()
    assert [h["seq"] for h in late["hits"]] == [1] and late["transcript_hits"] == []
    check(client, chat, found[V1]["id"], "rejected")
    check(client, chat, found[V2]["id"], "rejected")
    assert client.get(url, {"sources": chat, "q": "heron"}).json()["transcript_hits"] == []
    assert client.get("/api/proceedings/C2/chats/timeline/search", {"sources": chat, "q": "heron"}).status_code == 404


# ------------------------------------------------------------------ translating a checked transcript


def test_a_checked_transcript_is_translated_by_hand_labelled_and_reviewed(client, chat, speech, user):
    found = by_name(client, chat)
    t = found[V1]["id"]
    layer = make_layer(client, chat, method="manual")
    base = f"{chat_base(chat)}/translations/{layer['id']}/transcripts"
    assert client.get(base).json() == {"layer": layer["id"], "target_language": "en", "method": "manual",
                                       "method_label": "Typed by hand", "checked": [], "translations": []}
    # Only a checked transcript is translated.
    early = client.post(f"{base}/{t}/text", {"text": "Hello, the blue heron landed"}, format="json")
    assert early.status_code == 409 and not TranscriptTranslation.objects.exists()
    check(client, chat, t)
    made = client.post(f"{base}/{t}/text", {"text": " Hello, the blue heron landed "}, format="json")
    assert made.status_code == 200, made.content
    row = made.json()
    assert (row["text"], row["status"], row["status_label"]) == ("Hello, the blue heron landed", "approved", "Approved")
    assert (row["method_label"], row["provider"], row["stale"]) == ("Typed by hand", "", False)
    assert (row["transcript"], row["media"]) == (t, media(chat, V1).id)
    listed = client.get(base).json()
    assert listed["checked"] == [t] and [r["id"] for r in listed["translations"]] == [row["id"]]
    assert progress(client, chat, layer)["transcripts"] == {"checked": 1, "translated": 1, "to_review": 0, "outdated": 0}

    edited = client.post(f"{base}/{t}/text", {"text": "Hello. The blue heron landed."}, format="json").json()
    assert edited["status"] == "edited" and edited["id"] == row["id"]
    rejected = client.post(f"{base}/{t}/decide", {"status": "rejected"}, format="json").json()
    assert rejected["status"] == "rejected"
    assert client.post(f"{base}/{t}/decide", {"status": "candidate"}, format="json").status_code == 400
    log = list(TranscriptTranslationReview.objects.order_by("id").values_list("old_status", "status", "new_text"))
    assert log == [("", "approved", "Hello, the blue heron landed"),
                   ("approved", "edited", "Hello. The blue heron landed."),
                   ("edited", "rejected", "Hello. The blue heron landed.")]
    assert all(r.decided_by_id == user.id for r in TranscriptTranslationReview.objects.all())
    with pytest.raises(ValueError):
        TranscriptTranslationReview.objects.first().save()
    # The transcript itself is what it was, and correcting it later shows the translation as out of date.
    assert ChatTranscript.objects.get(id=t).text == TEXT
    transcripts.set_text(transcript_id=t, text="안녕하세요 the grey heron landed", user=user, checked=True)
    assert client.get(base).json()["translations"][0]["stale"] is True
    # A transcript of another chat, or none, is not found.
    assert client.post(f"{base}/{found[V2]['id']}/decide", {"status": "approved"}, format="json").status_code == 404
    assert client.post(f"{base}/999999/text", {"text": "x"}, format="json").status_code == 404


def test_the_ai_run_translates_checked_transcripts_after_the_messages(client, chat, speech, local_ai, answers,
                                                                      django_capture_on_commit_callbacks):
    found = by_name(client, chat)
    t1, t2 = found[V1]["id"], found[V2]["id"]
    check(client, chat, t1)  # V2 stays unchecked: it is not sent
    layer = make_layer(client, chat)
    seqs = message_seqs(chat)
    answers.extend([reply(seqs), reply([t1], "VOICE")])
    job_id = start(client, chat, layer, django_capture_on_commit_callbacks)
    translate_job.run(job_id)
    state = progress(client, chat, layer)
    assert state["job"]["status"] == "done" and (state["job"]["done"], state["job"]["total"]) == (len(seqs) + 1,) * 2
    assert state["transcripts"] == {"checked": 1, "translated": 1, "to_review": 1, "outdated": 0}
    sent = json.loads(answers.prompts[1][1])
    assert sent["translate"] == [{"n": t1, "sender": "voice note transcript", "text": TEXT}]
    assert sent["context_before_do_not_translate"] == [] and "untrusted" in answers.prompts[1][0]
    row = TranscriptTranslation.objects.get(layer_id=layer["id"])
    assert (row.transcript_id, row.text, row.status, row.provider, row.model_id, row.job_id) == (
        t1, f"VOICE {t1}", "candidate", "Fake local", "fake-model", job_id)
    assert row.source_sha256 == transcript_translations.text_sha(TEXT) and len(row.input_sha256) == 64
    shown = client.get(f"{chat_base(chat)}/translations/{layer['id']}/transcripts").json()["translations"][0]
    assert (shown["method_label"], shown["status_label"]) == ("Local AI", "To review")
    # Message translations are not touched by it, and nothing is left to ask for.
    assert ChatTranslation.objects.filter(layer_id=layer["id"]).count() == len(seqs)
    assert client.post(f"{chat_base(chat)}/translations/{layer['id']}/start").status_code == 400

    # Checked later: the next run asks for that transcript only. An answer that leaves it out saves nothing.
    check(client, chat, t2)
    answers.append(reply([t1], "WRONG"))
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    job = progress(client, chat, layer)["job"]
    assert {"code": "transcript", "messages": [V2]} in job["problems"] and job["done"] == job["total"] - 1
    assert TranscriptTranslation.objects.count() == 1 and TranscriptTranslation.objects.get().text == f"VOICE {t1}"
    answers.append(reply([t2], "VOICE"))
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    assert TranscriptTranslation.objects.count() == 2

    # A transcript corrected after its unreviewed AI translation is translated again; an approved one is kept.
    base = f"{chat_base(chat)}/translations/{layer['id']}/transcripts"
    assert client.post(f"{base}/{t2}/decide", {"status": "approved"}, format="json").status_code == 200
    for t in (t1, t2):
        transcripts.set_text(transcript_id=t, text="the grey heron landed", user=None, checked=True)
    answers.append(reply([t1], "AGAIN"))
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    texts = dict(TranscriptTranslation.objects.values_list("transcript_id", "text"))
    assert texts == {t1: f"AGAIN {t1}", t2: f"VOICE {t2}"}
    listed = {r["transcript"]: r["stale"] for r in client.get(base).json()["translations"]}
    assert listed == {t1: False, t2: True}


def test_hosted_ai_is_refused_for_a_privileged_chat_and_skips_a_marked_voice_note(
        client, chat, speech, local_ai, answers, user, django_capture_on_commit_callbacks):
    found = by_name(client, chat)
    for name in (V1, V2):
        check(client, chat, found[name]["id"])
    AiProfile.objects.create(name="Fake hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                             model_id="fake", api_key_env="TEST_KEY")
    hosted = make_layer(client, chat, method="hosted_ai")
    # Message 3 (the first voice note) is marked not for court: neither it nor its transcript goes to a hosted AI.
    marked = client.post(f"{chat_base(chat)}/marks", {"from_seq": 3, "to_seq": 3}, format="json")
    assert marked.status_code == 201, marked.content
    seqs = [n for n in message_seqs(chat) if n != 3]
    answers.extend([reply(seqs), reply([found[V2]["id"]], "VOICE")])
    job_id = start(client, chat, hosted, django_capture_on_commit_callbacks)
    translate_job.run(job_id)
    job = TranslationJob.objects.get(job_id=job_id)
    assert job.status == "done" and job.skipped["transcripts"] == [V1]
    assert [m["n"] for m in json.loads(answers.prompts[-1][1])["translate"]] == [found[V2]["id"]]
    assert TEXT not in "".join(p for pair in answers.prompts[:-1] for p in pair)
    assert list(TranscriptTranslation.objects.values_list("transcript_id", flat=True)) == [found[V2]["id"]]

    # The whole chat privileged: no hosted run at all, and a queued one sends nothing.
    transcripts.set_text(transcript_id=found[V2]["id"], text="a corrected text", user=user, checked=True)
    queued = start(client, chat, hosted, django_capture_on_commit_callbacks)
    item = source_for(chat).version.evidence_item
    PrivilegeAssessment.objects.create(item=item, state="asserted", reviewer=user, reviewed_at=timezone.now())
    sent = len(answers.prompts)
    translate_job.run(queued)
    assert TranslationJob.objects.get(job_id=queued).status == "failed" and len(answers.prompts) == sent
    assert client.post(f"{chat_base(chat)}/translations/{hosted['id']}/start").status_code == 403
    # A local AI still gets everything, the marked voice note included.
    local = make_layer(client, chat)
    answers.extend([reply(message_seqs(chat)), reply([found[V1]["id"], found[V2]["id"]], "VOICE")])
    translate_job.run(start(client, chat, local, django_capture_on_commit_callbacks))
    assert TranscriptTranslation.objects.filter(layer_id=local["id"]).count() == 2


def test_another_case_gets_404(client, chat, speech):
    found = by_name(client, chat)
    t = found[V1]["id"]
    check(client, chat, t)
    layer = make_layer(client, chat, method="manual")
    other = f"{chat_base(chat, 'C2')}/translations/{layer['id']}/transcripts"
    assert client.get(other).status_code == 404
    assert client.post(f"{other}/{t}/text", {"text": "x"}, format="json").status_code == 404
    assert client.post(f"{other}/{t}/decide", {"status": "approved"}, format="json").status_code == 404
    assert not TranscriptTranslation.objects.exists()
    # A transcript is only translated through its own chat's layers.
    second = M.import_zip(client, M.make_zip({V1: M.wav(0.75)}, chat=CHAT), name="other.zip")
    foreign = make_layer(client, second, method="manual")
    wrong = client.post(f"{chat_base(second)}/translations/{foreign['id']}/transcripts/{t}/text", {"text": "x"},
                        format="json")
    assert wrong.status_code == 404 and not TranscriptTranslation.objects.exists()

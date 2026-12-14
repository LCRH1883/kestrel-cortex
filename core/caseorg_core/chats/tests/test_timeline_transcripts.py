"""Checked voice-note transcripts and their translations in the side-by-side timeline, and "Approve all" covering
a layer's transcript translations. The speech engine and the AI are the fakes of test_transcripts and test_assist:
no sound is decoded and nothing leaves the test."""

import pytest

from caseorg_core.chats.models import (ChatMessage, ChatTranscript, ChatTranslation, TranscriptTranslation,
                                       TranscriptTranslationReview, TranslationReview)
from caseorg_core.chats.services import transcript_translations, transcripts, translate_job

from .test_api import chat_base, client, source_for, user  # noqa: F401  (fixtures)
from .test_assist import answers, local_ai  # noqa: F401  (fixtures)
from .test_transcript_translations import by_name, check, message_seqs, reply
from .test_transcripts import CHAT, TEXT, V1, V2, chat, models_root, speech  # noqa: F401
from .test_translations import make_layer, progress, start

pytestmark = pytest.mark.django_db

TIMELINE = "/api/proceedings/C1/chats/timeline"


def timeline(client, label, layer=None, url=TIMELINE):
    params = {"sources": label, **({"layers": str(layer)} if layer else {})}
    got = client.get(url, params)
    assert got.status_code == 200, got.content
    return {m["id"]: m for m in got.json()["messages"]}


def typed(client, label, layer, transcript_id, text):
    resp = client.post(f"{chat_base(label)}/translations/{layer}/transcripts/{transcript_id}/text", {"text": text},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()


def decided(client, label, layer, transcript_id, status):
    resp = client.post(f"{chat_base(label)}/translations/{layer}/transcripts/{transcript_id}/decide",
                       {"status": status}, format="json")
    assert resp.status_code == 200, resp.content


# ------------------------------------------------------------------ the timeline


def test_timeline_shows_a_checked_transcript_and_its_translation_under_the_voice_note(client, chat, speech):
    found = by_name(client, chat)
    t1, t2 = found[V1]["id"], found[V2]["id"]
    layer = make_layer(client, chat, method="manual")["id"]
    # Nothing is checked yet: a machine transcript nobody checked is not in the timeline.
    assert all(m["transcripts"] == [] for m in timeline(client, chat, layer).values())
    check(client, chat, t1)
    check(client, chat, t2)
    row = typed(client, chat, layer, t1, "Hello, the blue heron landed")

    # Without a translation shown in the column, the timeline is what it was.
    plain = timeline(client, chat)
    assert all(m["transcripts"] == [] and m["translation"] is None for m in plain.values())

    shown = timeline(client, chat, layer)
    (one,) = shown["0:3"]["transcripts"]
    assert (one["id"], one["name"], one["text"], one["model"]) == (t1, V1, TEXT, "small")
    assert (one["status"], one["status_label"], one["corrected"], one["decided_by"]) == (
        "checked", "Checked", False, "tester")
    assert one["translation"] == {
        "id": row["id"], "layer": layer, "target_language": "en", "text": "Hello, the blue heron landed",
        "status": "approved", "status_label": "Approved", "method_label": "Typed by hand", "note": "", "stale": False}
    # A checked transcript with no translation in the layer is still shown, as a transcript.
    (two,) = shown["0:4"]["transcripts"]
    assert (two["id"], two["name"], two["translation"]) == (t2, V2, None)
    # Messages that sent no voice note carry none, and a transcript is never the message's text or translation.
    assert [k for k, m in shown.items() if m["transcripts"]] == ["0:3", "0:4"]
    assert TEXT not in shown["0:3"]["body"] and shown["0:3"]["translation"] is None
    assert [m["body"] for m in shown.values()] == [m["body"] for m in plain.values()]

    # Corrected afterwards: the transcript shows the correction and its translation as made from an earlier text.
    transcripts.set_text(transcript_id=t1, text="안녕하세요 the grey heron landed", user=None, checked=True)
    (one,) = timeline(client, chat, layer)["0:3"]["transcripts"]
    assert (one["text"], one["corrected"], one["translation"]["stale"]) == (
        "안녕하세요 the grey heron landed", True, True)

    # A rejected translation is not shown; the transcript stays. A rejected transcript is not shown at all.
    decided(client, chat, layer, t1, "rejected")
    (one,) = timeline(client, chat, layer)["0:3"]["transcripts"]
    assert one["id"] == t1 and one["translation"] is None
    check(client, chat, t2, "rejected")
    check(client, chat, t1, "candidate")
    assert all(m["transcripts"] == [] for m in timeline(client, chat, layer).values())
    # Nothing was written by looking.
    assert ChatTranscript.objects.count() == 2 and TranscriptTranslation.objects.count() == 1


def test_timeline_transcripts_follow_the_layer_and_the_case(client, chat, speech):
    found = by_name(client, chat)
    t1 = found[V1]["id"]
    check(client, chat, t1)
    english = make_layer(client, chat, method="manual")["id"]
    french = make_layer(client, chat, method="manual", target_language="fr")["id"]
    typed(client, chat, english, t1, "Hello, the blue heron landed")
    typed(client, chat, french, t1, "Bonjour, le héron bleu s'est posé")
    texts = {layer: timeline(client, chat, layer)["0:3"]["transcripts"][0]["translation"]["text"]
             for layer in (english, french)}
    assert texts == {english: "Hello, the blue heron landed", french: "Bonjour, le héron bleu s'est posé"}
    # A layer that is not this chat's is not found: the column comes back without a translation or transcripts.
    assert all(m["transcripts"] == [] for m in timeline(client, chat, 999999).values())
    # Another case cannot see the chat at all.
    other = client.get("/api/proceedings/C2/chats/timeline", {"sources": chat, "layers": str(english)})
    assert other.status_code == 404


# ------------------------------------------------------------------ Approve all


def test_approve_all_covers_the_layers_transcript_translations_and_logs_them(
        client, chat, speech, local_ai, answers, user, django_capture_on_commit_callbacks):  # noqa: F811
    found = by_name(client, chat)
    t1, t2 = found[V1]["id"], found[V2]["id"]
    check(client, chat, t1)
    check(client, chat, t2)
    layer = make_layer(client, chat)
    seqs = message_seqs(chat)
    answers.extend([reply(seqs), reply([t1, t2], "VOICE")])
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    state = progress(client, chat, layer)
    assert state["counts"]["candidate"] == len(seqs)
    assert state["transcripts"] == {"checked": 2, "translated": 2, "to_review": 2, "outdated": 0}
    before = list(ChatMessage.objects.filter(run_id=source_for(chat).current_run_id).order_by("seq").values())

    # One transcript is corrected after the AI translated it: its translation is of an earlier text.
    transcripts.set_text(transcript_id=t2, text="the grey heron landed", user=user, checked=True)
    assert progress(client, chat, layer)["transcripts"]["outdated"] == 1
    # Another layer of the same chat is not touched by this layer's "Approve all".
    spare = make_layer(client, chat, method="manual", target_language="fr")
    TranscriptTranslation.objects.create(layer_id=spare["id"], transcript_id=t1, source_sha256="0" * 64,
                                         text="proposition", provider="Fake local")

    url = f"{chat_base(chat)}/translations/{layer['id']}/decide"
    # A range is of messages only, as before.
    ranged = client.post(url, {"status": "approved", "from_seq": seqs[0], "to_seq": seqs[0]}, format="json")
    assert ranged.json() == {"decided": 1, "messages": 1, "transcripts": 0}
    assert not TranscriptTranslationReview.objects.exists()

    out = client.post(url, {"status": "approved"}, format="json")
    assert out.status_code == 200, out.content
    assert out.json() == {"decided": len(seqs), "messages": len(seqs) - 1, "transcripts": 1}
    statuses = dict(TranscriptTranslation.objects.filter(layer_id=layer["id"]).values_list("transcript_id", "status"))
    assert statuses == {t1: "approved", t2: "candidate"}  # the one made from an earlier text is left to look at
    assert TranscriptTranslation.objects.get(layer_id=spare["id"]).status == "candidate"
    (log,) = TranscriptTranslationReview.objects.all()
    assert (log.translation.transcript_id, log.old_status, log.status, log.old_text, log.new_text) == (
        t1, "candidate", "approved", f"VOICE {t1}", f"VOICE {t1}")
    assert log.decided_by_id == user.id
    assert TranslationReview.objects.filter(status="approved").count() == len(seqs)
    assert not ChatTranslation.objects.filter(layer_id=layer["id"], status="candidate").exists()
    state = progress(client, chat, layer)
    assert state["transcripts"] == {"checked": 2, "translated": 2, "to_review": 1, "outdated": 1}

    # Again: nothing is left that it covers, nothing more is logged.
    assert client.post(url, {"status": "approved"}, format="json").json() == {
        "decided": 0, "messages": 0, "transcripts": 0}
    assert TranscriptTranslationReview.objects.count() == 1
    # One at a time is what it was: the outdated one can still be approved on its own.
    decided(client, chat, layer["id"], t2, "approved")
    assert TranscriptTranslationReview.objects.count() == 2
    # No message, transcript text or sound was changed.
    assert list(ChatMessage.objects.filter(run_id=source_for(chat).current_run_id).order_by("seq").values()) == before
    assert ChatTranscript.objects.get(id=t1).text == TEXT

    # Rejecting needs a range, and another case gets 404 and changes nothing.
    assert client.post(url, {"status": "rejected"}, format="json").status_code == 400
    other = f"{chat_base(chat, 'C2')}/translations/{layer['id']}/decide"
    assert client.post(other, {"status": "approved"}, format="json").status_code == 404


def test_approve_all_leaves_a_translation_whose_transcript_is_no_longer_checked(client, chat, speech, user):
    found = by_name(client, chat)
    t1 = found[V1]["id"]
    check(client, chat, t1)
    layer = make_layer(client, chat, method="manual")["id"]
    row = TranscriptTranslation.objects.create(
        layer_id=layer, transcript_id=t1, text="Hello", provider="Fake local",
        source_sha256=transcript_translations.text_sha(TEXT))
    check(client, chat, t1, "candidate")  # put back to not checked
    url = f"{chat_base(chat)}/translations/{layer}/decide"
    assert client.post(url, {"status": "approved"}, format="json").json()["transcripts"] == 0
    check(client, chat, t1)
    assert client.post(url, {"status": "approved"}, format="json").json() == {
        "decided": 1, "messages": 0, "transcripts": 1}
    row.refresh_from_db()
    assert row.status == "approved"

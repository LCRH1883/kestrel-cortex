"""Translations of voice-note transcripts in the exhibit copy (C7f): printed only when asked, with a layer and the
transcripts; only an approved one of the transcript's current text; the others left out and counted in the notes.
The speech engine is the fake of test_transcripts: no sound is decoded. Synthetic chats only."""

import pytest

from caseorg_core.chats.models import ChatTranscript, TranscriptTranslation
from caseorg_core.chats.services import transcripts
from caseorg_core.chats.services.transcript_translations import text_sha
from caseorg_core.chats.tests.test_api import chat_base, client, source_for, user  # noqa: F401  (fixtures)
from caseorg_core.chats.tests.test_transcripts import V1, V2, chat, media, models_root, speech, transcribed  # noqa: F401
from caseorg_core.chats.tests.test_translations import make_layer

from .models import ChatExhibit
from .test_chat_exhibit import make, pages, stored

pytestmark = pytest.mark.django_db
LABEL = "Translation of the transcript · into en (Typed by hand layer) · Typed by hand · reviewed by"


def ready(client, label):
    """V1 and V2 transcribed and checked; a hand layer with V1's transcript translated (approved) and an AI's
    proposal for V2 still to review."""
    found = {t["media"]: t for t in transcribed(client, label)["transcripts"]}
    ids = [found[media(label, name).id]["id"] for name in (V1, V2)]
    for t in ids:
        resp = client.post(f"{chat_base(label)}/transcripts/{t}/decide", {"status": "checked"}, format="json")
        assert resp.status_code == 200, resp.content
    layer = make_layer(client, label, method="manual")
    base = f"{chat_base(label)}/translations/{layer['id']}/transcripts"
    made = client.post(f"{base}/{ids[0]}/text", {"text": "Hello, the grey goose flew"}, format="json")
    assert made.status_code == 200, made.content
    v2 = ChatTranscript.objects.get(id=ids[1])
    TranscriptTranslation.objects.create(layer_id=layer["id"], transcript=v2, source_sha256=text_sha(v2.text),
                                         text="Hello, the white swan swam", provider="fake-ai", model_id="tiny")
    return layer, base, ids


def copy(client, label, layer, **flags):
    resp = make(client, label=label, from_seq=3, to_seq=4, translations=True, layers={label: layer["id"]}, **flags)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    return body, " ".join(pages(stored(body["label"]))), ChatExhibit.objects.get(evidence_item__label=body["label"])


def test_printed_only_when_asked_with_both_translations_and_transcripts(client, chat, speech, user):  # noqa: F811
    layer, _, _ = ready(client, chat)
    for flags in ({"transcripts": True}, {"transcript_translations": True},
                  {"transcripts": False, "transcript_translations": True}):
        body, text, record = copy(client, chat, layer, **flags)
        assert "Translation of the transcript" not in text and "grey goose" not in text
        assert record.facts["transcript_translations"] == 0 and body["transcript_translations"] == 0
    # Without a layer chosen nothing is printed either, even when asked.
    resp = make(client, label=chat, from_seq=3, to_seq=4, transcripts=True, transcript_translations=True)
    assert "grey goose" not in " ".join(pages(stored(resp.json()["label"])))


def test_only_an_approved_translation_of_the_current_text_is_printed(client, chat, speech, user):  # noqa: F811
    layer, base, ids = ready(client, chat)
    body, text, record = copy(client, chat, layer, transcripts=True, transcript_translations=True)
    assert text.count(LABEL) == 1 and f"reviewed by {user.get_username()} on" in text
    assert "not a certified translation" in text and "Hello, the grey goose flew" in text
    assert "white swan" not in text  # the AI's proposal is still to review
    assert "1 translation of transcripts left out: 1 still to review." in text
    assert record.facts["transcript_translations"] == 1 and body["transcript_translations"] == 1
    assert record.facts["transcript_translations_left"] == {"outdated": 0, "rejected": 0, "to_review": 1}

    # Once approved, the proposal is printed too.
    assert client.post(f"{base}/{ids[1]}/decide", {"status": "approved"}, format="json").status_code == 200
    _, text, record = copy(client, chat, layer, transcripts=True, transcript_translations=True)
    assert text.count("Translation of the transcript · into en") == 2
    assert "white swan" in text and record.facts["transcript_translations"] == 2

    # Rejected: left out. The V1 transcript corrected after its translation: that one is out of date, left out.
    assert client.post(f"{base}/{ids[1]}/decide", {"status": "rejected"}, format="json").status_code == 200
    transcripts.set_text(transcript_id=ids[0], text="Hallo the grey goose flew away", user=user, checked=True)
    _, text, record = copy(client, chat, layer, transcripts=True, transcript_translations=True)
    assert "Translation of the transcript ·" not in text and "grey goose flew away" in text
    assert "No translation of a transcript is printed. 2 translations of transcripts left out: 1 made from an " \
           "earlier text of the transcript, 1 rejected." in text
    assert record.facts["transcript_translations"] == 0
    assert record.facts["transcript_translations_left"] == {"outdated": 1, "rejected": 1, "to_review": 0}


def test_a_marked_message_keeps_the_whole_copy_out(client, chat, speech, user):  # noqa: F811
    layer, _, _ = ready(client, chat)
    assert client.post(f"{chat_base(chat)}/marks", {"from_seq": 3, "to_seq": 3}, format="json").status_code == 201
    resp = make(client, label=chat, from_seq=3, to_seq=4, translations=True, layers={chat: layer["id"]},
                transcripts=True, transcript_translations=True)
    assert resp.status_code == 400 and resp.json()["refused"][0]["code"] == "message_marked"
    assert not ChatExhibit.objects.exists()

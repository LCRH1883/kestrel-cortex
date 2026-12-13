"""A chat stays in the case when access to a separately stored input changes."""

import pytest

from caseorg_core.documents.models import UseGrant
from caseorg_core.review import grants
from caseorg_core.review.models import Restriction

from ..models import TranslationJob, TranslationLayer
from ..services import imports, transcribe_job
from . import media_samples as M
from .test_api import chat_base, client, process, source_for, user  # noqa: F401
from .test_media_api import add, listed as files, media
from .test_timeline import P, tl
from .test_transcripts import V1, chat, listed, models_root, speech, start, transcribed  # noqa: F401
from .test_translation_columns import NAME, bring, layer, teams  # noqa: F401

pytestmark = pytest.mark.django_db


def revoke(label, user):
    grant = UseGrant.objects.get(acquisition__evidence_item__label=label, proceeding__code="C1")
    grants.revoke(grant, reason="Withdraw synthetic input", user=user)
    return grant


@pytest.mark.parametrize("legacy", [False, True])
def test_translation_input_must_still_be_visible(client, teams, user, legacy):
    url = f"{chat_base(teams)}/translations"
    own = layer(client, teams)
    imported = bring(client, teams).json()
    chosen = imported["layer"]["id"]
    if legacy:
        TranslationLayer.objects.filter(id=chosen).update(origin={}, imported_version=None)
    view = {"title": "Translated", "columns": [teams], "translations": {teams: chosen}}
    saved = client.post(f"{P}/views", view, format="json")
    assert saved.status_code == 201
    page = f"{url}/{chosen}/messages?from=1&to=9"
    assert "Merci" in client.get(page).content.decode()
    grant = revoke(imported["file"]["label"], user)
    assert [l["id"] for l in client.get(url).json()["layers"]] == [own]
    assert client.get(page).status_code == 404
    assert client.post(f"{url}/{chosen}/text", {"seq": 1, "text": "update"}, format="json").status_code == 404
    timeline = tl(client, [teams], layers=str(chosen))
    assert timeline.status_code == 200
    assert NAME.encode() not in timeline.content and b"Merci" not in timeline.content
    assert timeline.json()["columns"][0]["translation"] is None
    assert client.get(f"{P}/views/{saved.json()['id']}").json()["translations"] == {}
    assert client.post(f"{P}/views", view, format="json").status_code == 400
    grants.approve(grant, reason="Restore synthetic input", user=user)
    assert "Merci" in client.get(page).content.decode()
    assert client.get(f"{P}/views/{saved.json()['id']}").json()["translations"] == {teams: chosen}


@pytest.fixture
def folder_chat(client, settings, tmp_path):
    folder = tmp_path / "WhatsApp Chat with Sam Lee"
    folder.mkdir()
    (folder / "_chat.txt").write_text(M.CHAT, encoding="utf-8")
    (folder / M.PHOTO).write_bytes(M.jpeg(7))
    (folder / M.VOICE).write_bytes(M.wav(0.25))
    settings.CHAT_IMPORT_DIRS = [str(tmp_path)]
    resp = client.post("/api/chats/import-path", {"path": str(folder), "proceeding": "C1", "timezone": M.VAN},
                       format="json")
    label = resp.json()["label"]
    acquisition = source_for(label).version.evidence_item.acquisitions.get()
    assert imports.import_companions(acquisition.id, str(folder), [M.PHOTO, M.VOICE])["imported"] == 2
    process(source_for(label))
    process(source_for(label))
    assert M.index(label) == "done"
    return label


def test_folder_photo_cannot_be_retrieved_from_chat_after_revocation(client, folder_chat, user):
    label = folder_chat
    photo = media(label, M.PHOTO)
    url = f"{chat_base(label)}/media/{photo.id}"
    assert client.get(f"{url}/preview").status_code == 200
    grant = revoke(photo.added_item.label, user)
    assert set(files(client, label)) == {M.VOICE}
    listing = client.get(f"{chat_base(label)}/media").json()
    assert listing["index"]["entries"] == 1
    missing = {m["name"]: m["code"] for m in listing["missing"]}
    assert missing[M.PHOTO] == "not_available"
    assert missing["IMG-20241013-WA0009.jpg"] == "not_in_export"
    assert client.get(f"{url}/file", HTTP_RANGE="bytes=0-5").status_code == 404
    assert client.get(f"{url}/preview").status_code == 404
    assert add(client, label, [photo.id]).status_code == 404
    grants.approve(grant, reason="Restore synthetic input", user=user)
    assert b"".join(client.get(f"{url}/file").streaming_content) == M.jpeg(7)


def test_revoked_voice_note_and_derived_text_are_unavailable(client, folder_chat, speech, user):
    chat = folder_chat
    voice = media(chat, V1)
    payload = transcribed(client, chat, media_ids=[voice.id])
    t = payload["transcripts"][0]["id"]
    base = chat_base(chat)
    assert client.post(f"{base}/transcripts/{t}/decide", {"status": "checked"}, format="json").status_code == 200
    layer_id = layer(client, chat)
    translated = f"{base}/translations/{layer_id}/transcripts/{t}/text"
    assert client.post(translated, {"text": "Héron bleu"}, format="json").status_code == 200
    assert client.get(f"{base}/transcripts/search", {"q": "heron"}).json()["total"] == 1
    job = TranslationJob.objects.create(job_id="synthetic-log", layer_id=layer_id, requested_by=user,
                                        skipped={"transcripts": [V1]}, problems=[{"code": "transcript", "messages": [V1]}])
    assert V1 in str(client.get(f"{base}/translations/{layer_id}").json()["job"])
    grant = revoke(voice.added_item.label, user)
    assert V1 not in str(client.get(f"{base}/translations/{layer_id}").json()["job"])
    job.refresh_from_db()
    assert job.skipped["transcripts"] == [V1]
    assert V1 not in files(client, chat) and M.PHOTO in files(client, chat)
    assert listed(client, chat)["transcripts"] == []
    assert client.get(f"{base}/transcripts/{t}").status_code == 404
    assert client.post(translated, {"text": "new"}, format="json").status_code == 404
    assert client.get(f"{base}/transcripts/search", {"q": "heron"}).json()["total"] == 0
    assert not [h for h in client.get("/api/proceedings/C1/search", {"q": "heron"}).json()["results"]
                if h["kind"] == "chat_transcript"]
    assert b"heron" not in tl(client, [chat], layers=str(layer_id)).content.lower()
    start(client, chat, expect=404, media_ids=[voice.id], again=True)
    grants.approve(grant, reason="Restore synthetic input", user=user)
    assert listed(client, chat)["transcripts"][0]["id"] == t


def test_queued_transcription_checks_access_again(client, folder_chat, user, speech):
    chat = folder_chat
    voice = media(chat, V1)
    job_id = start(client, chat, media_ids=[voice.id])["job_id"]
    revoke(voice.added_item.label, user)
    transcribe_job.run(job_id)
    assert not speech.heard
    assert V1 not in str(listed(client, chat))


def test_embedded_zip_copy_survives_loss_of_separate_grant_but_respects_a_seal(client, chat, user):
    photo = media(chat, M.PHOTO)
    assert add(client, chat, [photo.id]).status_code == 200
    photo.refresh_from_db()
    revoke(photo.added_item.label, user)
    url = f"{chat_base(chat)}/media/{photo.id}/file"
    assert client.get(url).status_code == 200
    assert files(client, chat)[M.PHOTO]["added"] == {"here": False, "label": None, "title": None}
    Restriction.objects.create(item=photo.added_item, category="sealed", created_by=user)
    assert client.get(url).status_code == 404
    assert M.PHOTO not in files(client, chat)


def test_transcript_search_uses_the_selected_reading(client, speech):
    from .test_transcripts import CHAT, FILES

    shifted = (CHAT.splitlines()[0] + "\n" + CHAT).encode()
    label = M.import_zip(client, M.make_zip({**FILES, "B.txt": shifted}, chat=CHAT))
    M.index(label)
    transcribed(client, label, media_ids=[media(label, V1).id])
    base = chat_base(label)
    client.patch(f"{base}/settings", {"member_name": "B.txt"}, format="json")
    process(source_for(label))
    M.index(label)
    url = f"{base}/transcripts/search"
    assert client.get(url, {"q": "heron", "gen": 1}).json()["hits"][0]["seq"] == 3
    assert client.get(url, {"q": "heron", "gen": 2}).json()["hits"][0]["seq"] == 4
    for invalid in (999, "bad", "²", "9" * 80):
        assert client.get(url, {"q": "heron", "gen": invalid}).status_code == 404
        assert client.get(base, {"v": invalid}).status_code == 404
    layer_id = layer(client, label)
    layers = f"{base}/translations"
    old = client.get(f"{layers}/{layer_id}", {"gen": 1}).json()
    current = client.get(layers).json()["layers"][0]
    assert old["current_reading"] is False and current["current_reading"] is True
    assert old["total"] + 1 == current["total"]
    assert client.post(f"{layers}/{layer_id}/start?gen=1").status_code == 409
    voice = media(label, V1)
    ids = {"ids": [voice.pk]}
    assert client.post(f"{base}/media/add?gen=999", ids, format="json").status_code == 404
    voice.refresh_from_db()
    assert voice.added_item_id is None
    added = client.post(f"{base}/media/add?gen=1", ids, format="json").json()
    assert added["generation"] == 1
    assert next(f for f in added["files"] if f["id"] == voice.pk)["links"][0]["seq"] == 3


def test_global_search_does_not_match_a_superseded_transcript(client, chat, speech):
    voice = media(chat, V1)
    transcribed(client, chat, media_ids=[voice.id])
    newer = transcribed(client, chat, media_ids=[voice.id], language="en", again=True)["transcripts"][0]
    url = f"{chat_base(chat)}/transcripts"
    assert client.post(f"{url}/{newer['id']}/text", {"text": "Revised words"}, format="json").status_code == 200
    assert client.get(f"{url}/search", {"q": "heron"}).json()["total"] == 0
    assert not [h for h in client.get("/api/proceedings/C1/search", {"q": "heron"}).json()["results"]
                if h["kind"] == "chat_transcript"]


def test_attachment_checks_and_saved_reports_follow_visibility(client, folder_chat, user):
    from .test_compare_api import get
    from .test_compare_store import BASE, one, save

    other = M.import_zip(client, M.make_zip({M.PHOTO: M.jpeg(21)}))
    M.index(other)
    photo = media(folder_chat, M.PHOTO)
    result = get(client, folder_chat, other).json()
    assert result["summary"]["counts"]["media_differs"] == 1
    cid = save(client, folder_chat, other).json()["id"]
    base = BASE.format("C1")
    original = one(client, cid).json()
    assert photo.sha256 in str(original["rows"]) and "media_inputs" not in original["summary"]
    grant = revoke(photo.added_item.label, user)
    assert client.get(chat_base(folder_chat)).json()["attachments_linked"] == 1
    limited = get(client, folder_chat, other).json()
    assert photo.sha256 not in str(limited)
    assert limited["summary"]["counts"]["media_unavailable"] == 1
    assert limited["summary"]["counts"]["identical"] == result["summary"]["counts"]["identical"]
    assert limited["summary"]["counts"]["media_differs"] == 0
    assert "file_hashes" not in next(r for r in limited["rows"] if r["status"] == "media_unavailable")
    assert b"Attachment not checked" in get(client, other, folder_chat, report="csv").content
    assert get(client, folder_chat, other, snapshot=result["snapshot"], report="csv").status_code == 409
    assert one(client, cid).status_code == 404
    assert client.get(base).json()["comparisons"] == []
    for path in ("report", "report-pdf"):
        assert client.get(f"{base}/{cid}/{path}").status_code == 404
    from .test_compare_pdf import pdf_text

    limited_id = save(client, folder_chat, other).json()["id"]
    summary = one(client, limited_id).json()["summary"]
    assert summary == limited["summary"]
    pdf = pdf_text(client.get(f"{base}/{limited_id}/report-pdf"))
    assert "Attachment not checked" in pdf and "Every row is identical" not in pdf
    grants.approve(grant, reason="Restore access", user=user)
    assert one(client, cid).json()["rows"] == original["rows"]
    assert one(client, limited_id).json()["summary"] == summary

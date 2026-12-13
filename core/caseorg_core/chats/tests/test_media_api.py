"""Chat media (C7a) through the API: the file's bytes, previews, Add as evidence, scope and review flags."""

import hashlib
import io

import pytest
from PIL import Image

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, FamilyLink
from caseorg_core.review import policy, services

from ..models import ChatMediaFile
from ..services import media_evidence, media_preview
from . import media_samples as M
from .test_api import chat_base, client, source_for, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


@pytest.fixture
def chat(client):
    label = M.import_zip(client, M.make_zip())
    assert M.index(label) == "done"
    return label


def media(label, name) -> ChatMediaFile:
    return ChatMediaFile.objects.get(source=source_for(label), name=name)


def body_of(resp) -> bytes:
    return b"".join(resp.streaming_content)


def listed(client, label, code="C1"):
    resp = client.get(f"{chat_base(label, code)}/media")
    assert resp.status_code == 200, resp.content
    return {f["name"]: f for f in resp.json()["files"]}


# ------------------------------------------------------------------ the file's bytes


def test_photo_is_streamed_from_the_zip(client, chat):
    photo = media(chat, M.PHOTO)
    resp = client.get(f"{chat_base(chat)}/media/{photo.id}/file")
    assert resp.status_code == 200 and resp["Content-Type"] == "image/jpeg"
    assert body_of(resp) == M.default_files()[M.PHOTO]
    assert resp["Content-Length"] == str(photo.size) and resp["Accept-Ranges"] == "bytes"
    assert resp["Content-Disposition"] == f'inline; filename="{M.PHOTO}"'
    assert resp["X-Content-Type-Options"] == "nosniff" and "sandbox" in resp["Content-Security-Policy"]
    saved = client.get(f"{chat_base(chat)}/media/{photo.id}/file?download=1")
    assert saved["Content-Disposition"].startswith("attachment")


def test_range_requests_on_audio(client, chat):
    voice, data = media(chat, M.VOICE), M.default_files()[M.VOICE]
    url = f"{chat_base(chat)}/media/{voice.id}/file"
    part = client.get(url, HTTP_RANGE="bytes=100-199")
    assert part.status_code == 206 and part["Content-Type"].startswith("audio/")
    assert part["Content-Range"] == f"bytes 100-199/{len(data)}" and part["Content-Length"] == "100"
    assert body_of(part) == data[100:200]
    tail = client.get(url, HTTP_RANGE="bytes=-50")
    assert tail.status_code == 206 and body_of(tail) == data[-50:]
    rest = client.get(url, HTTP_RANGE=f"bytes={len(data) - 10}-")
    assert body_of(rest) == data[-10:]
    beyond = client.get(url, HTTP_RANGE=f"bytes={len(data)}-")
    assert beyond.status_code == 416 and beyond["Content-Range"] == f"bytes */{len(data)}"


def test_other_files_are_always_saved_never_opened_in_place(client):
    html = b"<html><script>alert(1)</script></html>"
    label = M.import_zip(client, M.make_zip({"page.html": html}))
    M.index(label)
    resp = client.get(f"{chat_base(label)}/media/{media(label, 'page.html').id}/file")
    assert resp["Content-Type"] == "application/octet-stream" and resp["Content-Disposition"].startswith("attachment")
    assert body_of(resp) == html


# ------------------------------------------------------------------ previews


def test_preview_is_a_derived_file_never_evidence(client, chat, settings):
    photo = media(chat, M.PHOTO)
    before = (Blob.objects.count(), EvidenceItem.objects.count(), Acquisition.objects.count())
    resp = client.get(f"{chat_base(chat)}/media/{photo.id}/preview")
    assert resp.status_code == 200 and resp["Content-Type"] == "image/jpeg"
    image = Image.open(io.BytesIO(body_of(resp)))
    assert image.format == "JPEG" and max(image.size) <= media_preview.EDGE
    cached = media_preview.cache_path(photo.sha256)
    assert cached.is_file() and "blobs" not in cached.parts and "_derived" in cached.parts
    assert (Blob.objects.count(), EvidenceItem.objects.count(), Acquisition.objects.count()) == before
    assert not Blob.objects.filter(sha256=hashlib.sha256(cached.read_bytes()).hexdigest()).exists()
    # Made again when it is missing.
    cached.unlink()
    assert client.get(f"{chat_base(chat)}/media/{photo.id}/preview").status_code == 200 and cached.is_file()
    # A voice note has no preview; a broken photo says so instead of failing.
    assert client.get(f"{chat_base(chat)}/media/{media(chat, M.VOICE).id}/preview").status_code == 404


def test_large_photo_is_scaled_down_and_a_broken_one_is_refused(client):
    big = io.BytesIO()
    Image.new("RGBA", (1600, 900), (10, 200, 30, 128)).save(big, "PNG")
    broken = M.jpeg(3)[:40]
    label = M.import_zip(client, M.make_zip({"big.png": big.getvalue(), "broken.jpg": broken}))
    M.index(label)
    resp = client.get(f"{chat_base(label)}/media/{media(label, 'big.png').id}/preview")
    assert Image.open(io.BytesIO(body_of(resp))).size == (480, 270)
    bad = client.get(f"{chat_base(label)}/media/{media(label, 'broken.jpg').id}/preview")
    assert bad.status_code == 404 and "can't be previewed" in bad.json()["detail"]


def test_heic_preview(client):
    pillow_heif = pytest.importorskip("pillow_heif")
    pillow_heif.register_heif_opener()
    heic = io.BytesIO()
    try:
        Image.new("RGB", (128, 96), (200, 40, 40)).save(heic, format="HEIF")
    except Exception as exc:  # noqa: BLE001 - a build without an encoder can still read HEIC
        pytest.skip(f"pillow-heif can't write HEIC here: {exc}")
    label = M.import_zip(client, M.make_zip({"IMG_0001.HEIC": heic.getvalue()}))
    M.index(label)
    photo = media(label, "IMG_0001.HEIC")
    assert (photo.kind, photo.media_type) == ("photo", "image/heic")
    resp = client.get(f"{chat_base(label)}/media/{photo.id}/preview")
    assert resp.status_code == 200, resp.content
    image = Image.open(io.BytesIO(body_of(resp)))
    assert image.format == "JPEG" and image.size == (128, 96)


# ------------------------------------------------------------------ Add as evidence


def add(client, label, ids, code="C1"):
    return client.post(f"{chat_base(label, code)}/media/add", {"ids": ids}, format="json")


def test_add_as_evidence_makes_one_item_with_one_link_and_a_repeat_adds_nothing(client, chat):
    photo, source = media(chat, M.PHOTO), source_for(chat)
    items, acquisitions = EvidenceItem.objects.count(), Acquisition.objects.count()
    resp = add(client, chat, [photo.id])
    assert resp.status_code == 200, resp.content
    assert resp.json()["results"] == [{"id": photo.id, "name": M.PHOTO, "status": "added"}]
    photo.refresh_from_db()
    item = photo.added_item
    assert item is not None and item.label != chat and item.title == M.PHOTO
    assert (EvidenceItem.objects.count(), Acquisition.objects.count()) == (items + 1, acquisitions + 1)
    link = FamilyLink.objects.get(parent_version=source.version)
    assert (link.role, link.locator, link.filename, link.child_item) == ("archive_member", M.PHOTO, M.PHOTO, item)
    version = item.versions.get()
    assert version.blob.sha256 == photo.sha256 and version.kind == DocumentVersion.Kind.IMAGE
    assert link.child_acquisition.request_id == media_evidence.request_id(source.version_id, M.PHOTO)
    # It is usable in this case like any other item, and carries where the chat came from.
    c1 = Proceeding.objects.get(code="C1")
    assert scope.visible_items(c1).filter(pk=item.pk).exists()
    files = {f["name"]: f for f in resp.json()["files"]}
    assert files[M.PHOTO]["added"] == {"here": True, "label": item.label, "title": M.PHOTO}
    assert files[M.VOICE]["added"] is None
    # Again, alone and in a selection: nothing more is made.
    again = add(client, chat, [photo.id, photo.id])
    assert again.json()["results"] == [{"id": photo.id, "name": M.PHOTO, "status": "already_added"}]
    ChatMediaFile.objects.filter(id=photo.id).update(added_item=None)  # as if the first try was cut off before this
    assert add(client, chat, [photo.id]).json()["results"][0]["status"] == "already_added"
    assert (EvidenceItem.objects.count(), Acquisition.objects.count()) == (items + 1, acquisitions + 1)
    assert FamilyLink.objects.filter(parent_version=source.version).count() == 1
    assert media(chat, M.PHOTO).added_item == item
    # The file is still read from the chat's own stored export.
    assert body_of(client.get(f"{chat_base(chat)}/media/{photo.id}/file")) == M.default_files()[M.PHOTO]


def test_add_a_selection_keeps_sound_playable(client, chat):
    voice, other = media(chat, M.VOICE), media(chat, "IMG-20241015-WA0005.jpg")
    resp = add(client, chat, [voice.id, other.id])
    assert [r["status"] for r in resp.json()["results"]] == ["added", "added"]
    voice.refresh_from_db()
    version = voice.added_item.versions.get()
    assert version.kind == DocumentVersion.Kind.OTHER and version.blob.media_type == voice.media_type
    assert FamilyLink.objects.filter(role="archive_member").count() == 2
    assert add(client, chat, [voice.id, 999999]).status_code == 404
    assert add(client, chat, []).status_code == 400


# ------------------------------------------------------------------ scope


def test_another_case_sees_nothing(client, chat):
    photo = media(chat, M.PHOTO)
    for url in ("media", f"media/{photo.id}/file", f"media/{photo.id}/preview"):
        assert client.get(f"{chat_base(chat, 'C2')}/{url}").status_code == 404, url
    assert add(client, chat, [photo.id], code="C2").status_code == 404
    assert client.post(f"{chat_base(chat, 'C2')}/media/index").status_code == 404
    assert client.post(f"{chat_base(chat, 'C2')}/media/links/1", {"decision": "confirmed"},
                       format="json").status_code == 404
    assert not EvidenceItem.objects.filter(title=M.PHOTO).exists()


def test_a_file_is_only_found_inside_its_own_chat(client, chat):
    other = M.import_zip(client, M.make_zip({"IMG-20241013-WA0001.jpg": M.jpeg(99)}))
    M.index(other)
    foreign = media(other, M.PHOTO)
    assert client.get(f"{chat_base(chat)}/media/{foreign.id}/file").status_code == 404
    assert client.get(f"{chat_base(chat)}/media/{foreign.id}/preview").status_code == 404
    assert add(client, chat, [foreign.id]).status_code == 404
    assert foreign.added_item is None


def test_signed_out_gets_nothing(chat):
    from rest_framework.test import APIClient

    photo = media(chat, M.PHOTO)
    assert APIClient().get(f"{chat_base(chat)}/media/{photo.id}/file").status_code in (401, 403)


# ------------------------------------------------------------------ review flags


def _held(flags) -> list[str]:
    return [f["code"] for f in flags if f["code"].startswith("privilege")]


def test_flag_on_an_added_photo_does_not_touch_the_chat(client, chat, user):
    photo = media(chat, M.PHOTO)
    add(client, chat, [photo.id])
    photo.refresh_from_db()
    c1 = Proceeding.objects.get(code="C1")
    chat_item = source_for(chat).version.evidence_item
    services.record_assessment(item=photo.added_item, user=user, state="asserted", grounds=["litigation"])
    files = listed(client, chat)
    assert _held(files[M.PHOTO]["flags"]) == ["privilege_asserted"]
    # The chat, and the files still part of it, are not held.
    assert _held(scope.flags_for(c1, chat_item)) == [] and _held(files[M.VOICE]["flags"]) == []
    assert _held(client.get(chat_base(chat)).json()["flags"]) == []
    assert policy.decide(user, c1, item=chat_item, destination=policy.HOSTED_AI).allowed
    assert not policy.decide(user, c1, item=photo.added_item, destination=policy.HOSTED_AI).allowed


def test_a_chats_flag_covers_its_files_but_not_an_added_one(client, chat, user):
    photo = media(chat, M.PHOTO)
    add(client, chat, [photo.id])
    photo.refresh_from_db()
    c1 = Proceeding.objects.get(code="C1")
    chat_item = source_for(chat).version.evidence_item
    services.record_assessment(item=chat_item, user=user, state="asserted", grounds=["litigation"])
    files = listed(client, chat)
    # Every file that is still part of the chat carries the chat's flag ...
    assert _held(files[M.VOICE]["flags"]) == ["privilege_asserted"]
    assert _held(files["IMG-20241015-WA0005.jpg"]["flags"]) == ["privilege_asserted"]
    # ... the photo that became its own item has its own (none), with only the notice that its chat is flagged.
    assert _held(files[M.PHOTO]["flags"]) == []
    assert [f["code"] for f in files[M.PHOTO]["flags"]] == ["family_hold"]
    assert policy.privilege_block(c1, item=photo.added_item) is None
    assert policy.privilege_block(c1, item=chat_item) == "privilege_asserted"


# ------------------------------------------------------------------ comparison


def test_comparison_says_same_or_different_file(client, chat):
    """Their copy of the chat: the same photo, but another recording behind the voice note's name."""
    theirs = M.import_zip(client, M.make_zip({M.PHOTO: M.default_files()[M.PHOTO], M.VOICE: M.wav(0.5)}),
                          name="their export.zip")
    M.index(theirs)
    resp = client.get(f"/api/proceedings/C1/chats/compare?a={chat}&b={theirs}")
    assert resp.status_code == 200, resp.content
    notes = {r["a"]["seq"]: r.get("media") for r in resp.json()["rows"] if r["a"]}
    assert notes[2] == {"same": True, "text": "Same file (equal sha256)"}
    assert notes[3] == {"same": False, "text": "Different file (sha256 differs)"}
    assert notes[1] is None and notes[4] is None  # a text message; a name whose file neither export holds

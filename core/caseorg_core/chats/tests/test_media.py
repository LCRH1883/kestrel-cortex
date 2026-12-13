"""Chat media (C7a): listing the files of an export safely, and linking them to the messages that sent them."""

import io
import zipfile

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Blob, EvidenceItem

from ..models import ChatMediaFile, ChatMediaIndex, ChatMediaLink
from ..services import imports, media_files, media_index, media_links, sources
from . import media_samples as M
from .test_api import chat_base, client, process, source_for, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
Kind = ChatMediaFile.Kind


@pytest.fixture
def chat(client):
    label = M.import_zip(client, M.make_zip())
    assert M.index(label) == "done"
    return label


def files(label):
    return {f.name: f for f in ChatMediaFile.objects.filter(source=source_for(label))}


def links(label, **kw):
    return {(k.media.name, k.seq): k for k in ChatMediaLink.objects.filter(source=source_for(label), **kw)
            .select_related("media")}


# ------------------------------------------------------------------ the listing


def test_files_are_listed_with_size_kind_and_hash_and_nothing_is_stored(chat):
    import hashlib
    found = files(chat)
    assert set(found) == set(M.default_files())  # the chat text itself is not a media file
    photo, voice = found[M.PHOTO], found[M.VOICE]
    data = M.default_files()
    assert (photo.kind, photo.media_type, photo.size) == (Kind.PHOTO, "image/jpeg", len(data[M.PHOTO]))
    assert photo.sha256 == hashlib.sha256(data[M.PHOTO]).hexdigest() and photo.added_item is None
    # The kind comes from the bytes: this "voice note" is WAV data behind an .opus name.
    assert voice.kind == Kind.AUDIO and voice.media_type in ("audio/x-wav", "audio/wav", "audio/vnd.wave")
    # Listing made no evidence and wrote no file: one item and one stored original (plus its working copy).
    assert EvidenceItem.objects.filter(label=chat).count() == 1
    assert not Blob.objects.filter(sha256__in=[f.sha256 for f in found.values()]).exists()
    index = ChatMediaIndex.objects.get(source=source_for(chat))
    assert (index.status, index.entries, index.skipped) == ("done", 6, [])


def test_listing_again_replays(chat):
    before = sorted(ChatMediaFile.objects.values_list("id", "sha256"))
    link_ids = sorted(ChatMediaLink.objects.values_list("id", flat=True))
    assert M.index(chat) == "done"
    assert sorted(ChatMediaFile.objects.values_list("id", "sha256")) == before
    assert sorted(ChatMediaLink.objects.values_list("id", flat=True)) == link_ids


def test_listing_resumes_where_it_stopped(client, monkeypatch):
    label = M.import_zip(client, M.make_zip())
    ticks = iter(range(100))
    monkeypatch.setattr(media_index, "clock", lambda: next(ticks))
    queued = []
    monkeypatch.setattr(media_index, "_enqueue", queued.append)
    # The clock passes the limit after the first file: the rest is left for a follow-up task.
    assert M.index(label, budget_s=1.5) == "continuing"
    assert ChatMediaFile.objects.count() == 1 and queued == [source_for(label).id]
    assert ChatMediaIndex.objects.get().status == "pending" and not ChatMediaLink.objects.exists()
    first = ChatMediaFile.objects.get().id
    assert M.index(label, budget_s=1000) == "done"
    assert ChatMediaFile.objects.count() == 6 and ChatMediaFile.objects.filter(id=first).exists()


def test_a_chat_read_before_is_listed_on_request(client, monkeypatch):
    label = M.import_zip(client, M.make_zip())
    queued = []
    monkeypatch.setattr(media_index, "_enqueue", queued.append)
    resp = client.get(f"{chat_base(label)}/media")
    assert resp.json()["index"]["status"] in ("none", "pending") and resp.json()["files"] == []
    with pytest.MonkeyPatch.context() as mp:
        # on_commit never fires inside a test transaction: run what the request queues.
        mp.setattr(media_index.transaction, "on_commit", lambda fn: fn())
        assert client.post(f"{chat_base(label)}/media/index").status_code == 202
    assert queued == [source_for(label).id]
    assert M.index(label) == "done" and ChatMediaFile.objects.count() == 6


# ------------------------------------------------------------------ zip safety


def _skipped(label):
    return {s["path"]: s["reason"] for s in ChatMediaIndex.objects.get(source=source_for(label)).skipped}


def test_path_tricks_are_refused(client):
    tricks = {"../evil.jpg": M.jpeg(1), "/abs.jpg": M.jpeg(2), "a/../../b.jpg": M.jpeg(3), "C:\\x.jpg": M.jpeg(4),
              "ok/IMG-20241013-WA0001.jpg": M.jpeg(5)}
    label = M.import_zip(client, M.make_zip(tricks))
    assert M.index(label) == "done"
    assert list(files(label)) == [M.PHOTO]
    assert set(_skipped(label)) == set(tricks) - {"ok/IMG-20241013-WA0001.jpg"}
    assert all("outside the export" in r for r in _skipped(label).values())


def test_nested_archive_is_not_opened(client):
    inner = M.make_zip({"IMG-20241013-WA0001.jpg": M.jpeg(9)})
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, "w") as z:  # a Word file is a zip package, not an archive of other files
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    label = M.import_zip(client, M.make_zip({"inner.zip": inner, "DOC-20241013-WA0003.docx": docx.getvalue(),
                                             "backup.tar.gz": b"\x1f\x8b\x08\x00" + b"\0" * 64}, stored=("inner.zip",)))
    assert M.index(label) == "done"
    assert list(files(label)) == ["DOC-20241013-WA0003.docx"]
    assert files(label)["DOC-20241013-WA0003.docx"].kind == Kind.OTHER
    assert set(_skipped(label)) == {"inner.zip", "backup.tar.gz"}
    assert "archive" in _skipped(label)["inner.zip"]


def test_ratio_bomb_is_refused(client):
    label = M.import_zip(client, M.make_zip({"IMG-20241013-WA0001.jpg": M.jpeg(1), "bomb.bmp": b"\0" * 5_000_000}))
    assert M.index(label) == "done"
    assert list(files(label)) == [M.PHOTO]
    assert "unreasonable size" in _skipped(label)["bomb.bmp"]


def test_a_small_file_that_compresses_well_is_kept(client):
    silence = b"\0" * 200_000  # a short silent voice note compresses far past the ratio, but is no bomb
    label = M.import_zip(client, M.make_zip({M.PHOTO: M.jpeg(1), M.VOICE: silence}))
    assert M.index(label) == "done"
    assert set(files(label)) == {M.PHOTO, M.VOICE} and not _skipped(label)


def test_a_named_file_left_out_says_why_not_that_it_is_missing(client, monkeypatch):
    monkeypatch.setattr(media_files, "MAX_MEMBER_BYTES", 600)
    label = M.import_zip(client, M.make_zip({M.PHOTO: M.jpeg(1), M.VOICE: b"x" * 100}))
    assert M.index(label) == "done"
    missing = {m["name"]: m for m in client.get(f"{chat_base(label)}/media").json()["missing"]}
    assert missing[M.PHOTO]["code"] == "left_out" and "too large" in missing[M.PHOTO]["text"]
    assert missing["IMG-20241013-WA0009.jpg"]["code"] == "not_in_export"


def test_oversize_member_is_refused(client, monkeypatch):
    monkeypatch.setattr(media_files, "MAX_MEMBER_BYTES", 100)
    label = M.import_zip(client, M.make_zip({"IMG-20241013-WA0001.jpg": M.jpeg(1), "tiny.txt": b"hello"}))
    assert M.index(label) == "done"
    assert list(files(label)) == ["tiny.txt"] and "too large" in _skipped(label)[M.PHOTO]


def test_too_many_entries_refuses_the_whole_listing(client, monkeypatch):
    label = M.import_zip(client, M.make_zip())
    monkeypatch.setattr(sources, "MAX_ENTRIES", 5)
    assert M.index(label) == "refused"
    index = ChatMediaIndex.objects.get(source=source_for(label))
    assert index.status == "refused" and "too many files" in index.detail
    assert not ChatMediaFile.objects.exists() and not ChatMediaLink.objects.exists()


def test_macos_junk_is_ignored(client):
    label = M.import_zip(client, M.make_zip({M.PHOTO: M.jpeg(1), "__MACOSX/._IMG.jpg": b"x", ".DS_Store": b"x"}))
    assert M.index(label) == "done"
    assert list(files(label)) == [M.PHOTO] and _skipped(label) == {}


# ------------------------------------------------------------------ links


def test_exact_names_link_at_once_and_numbering_only_suggests(chat):
    exact = links(chat, match="exact_name")
    assert set(exact) == {(M.PHOTO, 2), (M.VOICE, 3)}
    assert all(k.status == "confirmed" for k in exact.values())
    # 14 Oct: two "<Media omitted>" and two files dated that day, paired in the app's own order, as suggestions.
    suggested = links(chat, match="numbering")
    assert set(suggested) == {("IMG-20241014-WA0003.jpg", 6), ("IMG-20241014-WA0004.jpg", 7)}
    assert all(k.status == "suggested" for k in suggested.values())
    # 15 Oct: two files but one message. Nothing is guessed; "null" (message 5) never gets a file.
    assert not ChatMediaLink.objects.filter(media__name__startswith="IMG-20241015").exists()
    assert not ChatMediaLink.objects.filter(seq__in=(5, 8)).exists()


def test_listing_names_unmatched_files_and_missing_names(client, chat):
    body = client.get(f"{chat_base(chat)}/media").json()
    by_id = {f["id"]: f for f in body["files"]}
    assert sorted(by_id[i]["name"] for i in body["unmatched"]) == ["IMG-20241015-WA0005.jpg", "IMG-20241015-WA0006.jpg"]
    assert body["missing"] == [{"seq": 4, "name": "IMG-20241013-WA0009.jpg", "code": "not_in_export",
                                "text": "Named but not in this export"}]
    photo = next(f for f in body["files"] if f["name"] == M.PHOTO)
    assert photo["links"] == [{"id": photo["links"][0]["id"], "seq": 2, "match": "exact_name",
                               "match_label": "The message names the file", "status": "confirmed",
                               "status_label": "Confirmed"}]
    assert photo["added"] is None and body["part_of"]["label"] == chat


def test_placeholders_are_worded(client, chat):
    rows = {m["seq"]: m["media_note"] for m in client.get(f"{chat_base(chat)}/messages").json()["messages"]}
    assert rows[1] is None and rows[2] is None
    assert rows[5] == {"code": "unavailable", "text": "No longer available (view-once or expired)"}
    assert rows[6] == {"code": "export_without_media", "text": "The export was made without media"}
    assert media_links.note_for("media_missing", "image omitted")["code"] == "export_without_media"
    assert media_links.note_for("media_missing", "Photo")["text"] == "Media not included in the export"


def test_confirm_and_reject_a_suggestion(client, chat):
    suggested = links(chat, match="numbering")
    first, second = suggested[("IMG-20241014-WA0003.jpg", 6)], suggested[("IMG-20241014-WA0004.jpg", 7)]
    url = f"{chat_base(chat)}/media/links"
    assert client.post(f"{url}/{first.id}", {"decision": "confirmed"}, format="json").json()["status"] == "confirmed"
    assert client.post(f"{url}/{second.id}", {"decision": "rejected"}, format="json").status_code == 200
    first.refresh_from_db()
    assert first.status == "confirmed" and first.decided_by is not None and first.decided_at is not None
    # A rejected suggestion is kept, so listing again does not offer it a second time.
    M.index(chat)
    assert ChatMediaLink.objects.get(id=second.id).status == "rejected"
    assert ChatMediaLink.objects.filter(match="numbering").count() == 2
    body = client.get(f"{chat_base(chat)}/media").json()
    assert "IMG-20241014-WA0004.jpg" in [f["name"] for f in body["files"] if f["id"] in body["unmatched"]]
    # A link made from the file's name is not a suggestion; another chat's link is not found.
    exact = links(chat, match="exact_name")[(M.PHOTO, 2)]
    assert client.post(f"{url}/{exact.id}", {"decision": "rejected"}, format="json").status_code == 400
    assert client.post(f"{url}/999999", {"decision": "confirmed"}, format="json").status_code == 400
    assert client.post(f"{url}/{first.id}", {"decision": "maybe"}, format="json").status_code == 400


def test_links_survive_a_reread(client, chat):
    confirmed = links(chat, match="numbering")[("IMG-20241014-WA0003.jpg", 6)]
    media_links.decide(Proceeding.objects.get(code="C1"), source_for(chat), confirmed.id, "confirmed", None)
    before = {k.id: (k.seq, k.raw_sha256, k.status) for k in ChatMediaLink.objects.all()}
    old_run = source_for(chat).current_run_id
    assert client.patch(f"{chat_base(chat)}/settings", {"self_name": "Sam Lee"}, format="json").status_code == 200
    process(source_for(chat))
    assert source_for(chat).current_run_id != old_run
    assert M.index(chat) == "done"
    assert {k.id: (k.seq, k.raw_sha256, k.status) for k in ChatMediaLink.objects.all()} == before
    body = client.get(f"{chat_base(chat)}/media").json()
    assert {f["name"]: [k["seq"] for k in f["links"]] for f in body["files"] if f["links"]} == {
        M.PHOTO: [2], M.VOICE: [3], "IMG-20241014-WA0003.jpg": [6], "IMG-20241014-WA0004.jpg": [7]}


def test_a_link_follows_its_message_to_a_new_number(chat):
    link = links(chat, match="exact_name")[(M.PHOTO, 2)]
    ChatMediaLink.objects.filter(id=link.id).update(seq=40)  # as if the message had another number in an older reading
    stale = ChatMediaLink.objects.get(id=link.id)
    assert media_links.resolve([stale], source_for(chat).current_run_id) == {link.id: 2}
    assert media_links.relink(source_for(chat))["moved"] == 1
    assert ChatMediaLink.objects.get(id=link.id).seq == 2
    assert ChatMediaLink.objects.filter(media=link.media).count() == 1


def test_numbering_needs_equal_counts_and_matching_kinds():
    assert media_links.numbering_key("IMG-20241013-WA0012.jpg") == ("2024-10-13", 12)
    assert media_links.numbering_key("00000012-PHOTO-2024-01-05-21-14-03.jpg") == ("2024-01-05", 12)
    assert media_links.numbering_key("holiday.jpg") is None


def test_kind_named_by_the_placeholder_must_fit(client):
    chat = (f"2024-10-14, 9:00{M.NB}a.m. - Sam Lee: video omitted\n"
            f"2024-10-14, 9:05{M.NB}a.m. - Alex Doe: Hello\n")
    label = M.import_zip(client, M.make_zip({"IMG-20241014-WA0003.jpg": M.jpeg(1)}, chat=chat))
    assert M.index(label) == "done"
    assert ChatMediaFile.objects.count() == 1 and not ChatMediaLink.objects.exists()  # a photo is not a video


# ------------------------------------------------------------------ export folders


def test_export_folder_files_are_listed_as_already_added(client, settings, tmp_path):
    folder = tmp_path / "imports" / "WhatsApp Chat with Sam Lee"
    folder.mkdir(parents=True)
    (folder / "_chat.txt").write_text(M.CHAT, encoding="utf-8")
    (folder / M.PHOTO).write_bytes(M.jpeg(7))
    settings.CHAT_IMPORT_DIRS = [str(tmp_path / "imports")]
    resp = client.post("/api/chats/import-path", {"path": str(folder), "proceeding": "C1", "timezone": M.VAN},
                       format="json")
    assert resp.status_code == 200, resp.content
    label = resp.json()["label"]
    source = source_for(label)
    acquisition = source.version.evidence_item.acquisitions.get()
    assert imports.import_companions(acquisition.id, str(folder), [M.PHOTO])["imported"] == 1
    for _ in range(2):
        process(source_for(label))  # the read queued at import, and the re-read once the file is stored
    assert M.index(label) == "done"
    photo = ChatMediaFile.objects.get(source=source)
    assert photo.added_item is not None and photo.added_item.label != label and photo.kind == Kind.PHOTO
    assert links(label, match="exact_name").keys() == {(M.PHOTO, 2)}
    body = client.get(f"{chat_base(label)}/media").json()
    assert body["files"][0]["added"] == {"here": True, "label": photo.added_item.label, "title": M.PHOTO}
    got = client.get(f"{chat_base(label)}/media/{photo.id}/file")
    assert b"".join(got.streaming_content) == M.jpeg(7)

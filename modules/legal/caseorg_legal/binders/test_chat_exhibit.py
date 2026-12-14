"""The exhibit copy of chat messages (C7c): what every page states, translations and their labels, what is refused,
Korean text, the saved copy staying as it is, and scope. Synthetic chats only."""

import hashlib
import io
import shutil
import subprocess

import pdfplumber
import pytest

from caseorg_core.chats.models import ChatMediaFile, ChatTranslation
from caseorg_core.chats.services import imports
from caseorg_core.chats.tests import media_samples as M
from caseorg_core.chats.tests.test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401
from caseorg_core.chats.tests.test_assist import answers, local_ai  # noqa: F401  (fixtures)
from caseorg_core.chats.tests.test_transcripts import chat, models_root, speech  # noqa: F401  (fixtures)
from caseorg_core.chats.tests.test_translations import CHAT, make_layer
from caseorg_core.documents.models import DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review import services as review

from .models import BinderLeaf, ChatExhibit

pytestmark = pytest.mark.django_db
URL = "/api/proceedings/C1/chat-exhibits"
LONG_A = "".join(f"[13/10/2024, 10:{i // 60:02d}:{i % 60:02d}] {'Ana Park' if i % 2 else 'Ben Ortiz'}: Budget line {i}"
                 "\n" for i in range(1, 161))
SHORT_B = "[13/10/2024, 10:00:30] Cy Moreau: Budget approved\n[13/10/2024, 10:01:00] Dee Novak: Thanks\n"


def text_chat(client, text, name="WhatsApp Chat with Sam Lee.txt", **fields):
    label = upload(client, text, name=name, **{"timezone": "UTC", "timezone_confirmed": "true", **fields})["label"]
    process(source_for(label))
    return label


def make(client, url=URL, **body):
    return client.post(url, body, format="json")


def stored(label) -> bytes:
    version = DocumentVersion.objects.get(evidence_item__label=label)
    assert version.kind == DocumentVersion.Kind.PDF and version.blob.media_type == "application/pdf"
    with open(version.blob.path, "rb") as f:
        return f.read()


def pages(data: bytes) -> list[str]:
    assert data.startswith(b"%PDF")
    with pdfplumber.open(io.BytesIO(data)) as doc:
        return [" ".join((page.extract_text() or "").split()) for page in doc.pages]


def gs_text(data: bytes) -> str:
    done = subprocess.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=txtwrite", "-sOutputFile=-", "-"],
                          input=data, capture_output=True, check=True, timeout=60)
    return done.stdout.decode()


def test_every_page_states_its_source_and_the_copy_is_an_item_of_the_case(client, user):
    a = text_chat(client, LONG_A, "WhatsApp Chat with Ana Park.txt")
    b = text_chat(client, SHORT_B, "WhatsApp Chat - Cy.txt")
    sa, sb = source_for(a), source_for(b)
    type(sb).objects.filter(id=sb.id).update(clock_offset_seconds=90)
    kept = client.post("/api/proceedings/C1/chats/excerpts", {
        "sources": [a, b], "start": "2024-10-13T10:00:00Z", "end": "2024-10-13T10:10:00Z", "title": "Budget morning",
    }, format="json")
    assert kept.status_code == 201, kept.content
    resp = make(client, excerpt=kept.json()["id"])
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["label"] not in (a, b) and body["excerpt_id"] == kept.json()["id"] and body["translations"] is False
    found = pages(stored(body["label"]))
    assert len(found) == body["pages"] >= 4
    of_a = [p for p in found if p.startswith(f"{a} version 1")]
    of_b = [p for p in found if p.startswith(f"{b} version 1")]
    assert len(of_a) >= 3 and len(of_b) == 1 and len(of_a) + len(of_b) == len(found)  # one chat a page, every page
    for group, source in ((of_a, sa), (of_b, sb)):
        for page in group:
            assert f"Original file sha256 {source.version.blob.sha256}" in page
            assert "Reading 1 (parser " in page and "times read in UTC" in page
            assert f"page {found.index(page) + 1} of {len(found)}" in page
    assert all("clock correction: none" in p for p in of_a)
    assert all("clock correction: +90 seconds" in p for p in of_b)
    assert "Message 1 · line 1 · 2024-10-13 10:00:01 as written · 2024-10-13 10:00:01 UTC · Ana Park" in of_a[0]
    assert "Message 160 · line 160 ·" in of_a[-1] and "Budget line 160" in of_a[-1]
    assert "2024-10-13 10:02:00 UTC after the clock correction" in of_b[0]  # 10:00:30 + 90 s
    assert "Excerpt" in of_a[0] and "Budget morning" in of_a[0] and "No translation is printed." in of_a[0]
    # The copy is an ordinary evidence item of this case, saying what it was made from.
    item = EvidenceItem.objects.get(label=body["label"])
    acquisition = item.acquisitions.get()
    assert item.title == "Exhibit copy of chat messages: Budget morning" and item.is_synthetic is False
    assert acquisition.received_from == f"Made in this app from {a}, {b} (excerpt {kept.json()['id']})"
    assert client.get(f"/api/proceedings/C1/evidence/{body['label']}").status_code == 200
    row = ChatExhibit.objects.get()
    assert row.pdf_sha256 == item.versions.get().blob.sha256 == body["sha256"]
    assert [(s["label"], s["from_seq"], s["to_seq"], s["generation"]) for s in row.sources] == [(a, 1, 160, 1),
                                                                                              (b, 1, 2, 1)]
    assert sorted(r.source_version_id for r in row.source_rows.all()) == sorted([sa.version_id, sb.version_id])
    for params in ({"excerpt": kept.json()["id"]}, {"label": b}):
        assert [e["label"] for e in client.get(URL, params).json()["exhibits"]] == [body["label"]]
    # Deleting the excerpt keeps the copy and its record.
    assert client.delete(f"/api/proceedings/C1/chats/excerpts/{kept.json()['id']}").status_code == 204
    row = ChatExhibit.objects.get()
    assert row.excerpt_id is None and "Budget morning" in row.facts["excerpt"]


def test_translations_are_labelled_and_korean_prints(client, local_ai):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    source = source_for(chat)
    layer = make_layer(client, chat)
    sha = dict(source.current_run.chat_messages.values_list("seq", "raw_sha256"))
    for seq, status, provider in ((5, "candidate", "Fake local"), (6, "approved", "Fake local"), (7, "edited", ""),
                                  (8, "rejected", "Fake local")):
        ChatTranslation.objects.create(layer_id=layer["id"], seq=seq, raw_sha256=sha[seq], text=f"EN {seq}",
                                       status=status, provider=provider)
    run = {"label": chat, "from_seq": 4, "to_seq": 9}
    plain = make(client, **run)
    assert plain.status_code == 201, plain.content
    text = " ".join(pages(stored(plain.json()["label"])))
    assert "Translation ·" not in text and "EN 6" not in text and "No translation is printed." in text
    assert "exhibit copy of messages 4–9" in text and "times read in America/Vancouver" in text
    resp = make(client, **run, translations=True, layers={chat: layer["id"]})
    assert resp.status_code == 201, resp.content
    assert resp.json()["translations"] is True and resp.json()["sources"][0]["layer"] == layer["id"]
    data = stored(resp.json()["label"])
    text = " ".join(pages(data))
    assert "Translation · Local AI · To review, not checked · machine translation, not certified EN 5" in text
    assert "Translation · Local AI · Approved, checked · machine translation, not certified EN 6" in text
    assert "Translation · Typed by hand · Edited, checked EN 7" in text  # typed: not a machine's
    assert "EN 8" not in text  # a rejected translation is never printed
    assert "translation into en: Local AI (3 printed)" in text and "it is never the original" in text
    # A layer of another chat, or of none, is refused rather than ignored.
    other = text_chat(client, SHORT_B, "WhatsApp Chat - Cy.txt")
    wrong = make(client, label=other, from_seq=1, to_seq=2, translations=True, layers={other: layer["id"]})
    assert wrong.status_code == 404
    if shutil.which("gs") is None:
        pytest.skip("Ghostscript is needed to read the Korean text back")
    assert "오늘 늦어요" in gs_text(data)


@pytest.fixture
def media_chat(client):
    label = M.import_zip(client, M.make_zip())
    assert M.index(label) == "done"
    return label


def test_files_of_the_messages_are_printed_or_listed(client, media_chat):
    photo = ChatMediaFile.objects.get(source=source_for(media_chat), name=M.PHOTO)
    voice = ChatMediaFile.objects.get(source=source_for(media_chat), name=M.VOICE)
    first = make(client, label=media_chat, from_seq=1, to_seq=4)
    assert first.status_code == 201, first.content
    data = stored(first.json()["label"])
    text = " ".join(pages(data))
    assert f"Photo: part of {media_chat} (chat), file {M.PHOTO} ·" in text and f"sha256 {photo.sha256}" in text
    assert f"Audio: part of {media_chat} (chat), file {M.VOICE} ·" in text and f"sha256 {voice.sha256}" in text
    assert "Names the file IMG-20241013-WA0009.jpg, which is not in the export" in text
    assert "Voice notes and videos are listed; no transcript is printed." in text
    with pdfplumber.open(io.BytesIO(data)) as doc:
        assert sum(len(page.images) for page in doc.pages) == 1  # the photo, small; the voice note is only listed
    # Once the photo is an item of its own, it is named by its own label.
    assert client.post(f"{chat_base(media_chat)}/media/add", {"ids": [photo.id]}, format="json").status_code == 200
    photo.refresh_from_db()
    again = make(client, label=media_chat, from_seq=1, to_seq=4)
    text = " ".join(pages(stored(again.json()["label"])))
    assert f"Photo: {photo.added_item.label} (its own evidence item, from {media_chat}), file {M.PHOTO}" in text


def test_refused_for_a_privileged_chat_a_privileged_added_file_and_a_marked_message(client, media_chat, user):
    photo = ChatMediaFile.objects.get(source=source_for(media_chat), name=M.PHOTO)
    client.post(f"{chat_base(media_chat)}/media/add", {"ids": [photo.id]}, format="json")
    photo.refresh_from_db()
    held = review.record_assessment(item=photo.added_item, user=user, state="asserted", grounds=["litigation"])
    items = EvidenceItem.objects.count()
    resp = make(client, label=media_chat, from_seq=1, to_seq=4)
    assert resp.status_code == 400 and "not for court" in resp.json()["detail"]
    assert [(r["code"], r["label"]) for r in resp.json()["refused"]] == [("privilege_asserted", photo.added_item.label)]
    assert M.PHOTO in resp.json()["refused"][0]["detail"]
    # Without the message that sent it the run can be printed; with a marked message in it, it can't.
    assert make(client, label=media_chat, from_seq=3, to_seq=4).status_code == 201
    marked = client.post(f"{chat_base(media_chat)}/marks", {"from_seq": 4, "to_seq": 5}, format="json")
    assert marked.status_code == 201, marked.content
    resp = make(client, label=media_chat, from_seq=1, to_seq=5)
    assert resp.status_code == 400
    assert [(r["code"], r.get("seqs")) for r in resp.json()["refused"]] == [
        ("message_marked", [4, 5]), ("privilege_asserted", None)]
    assert "messages 4–5 marked not for court" in resp.json()["refused"][0]["detail"]
    assert make(client, label=media_chat, from_seq=3, to_seq=3).status_code == 201
    # The whole chat tagged: nothing of it is printed. Its excerpt is refused the same way.
    review.record_assessment(item=source_for(media_chat).version.evidence_item, user=user, state="potential",
                             grounds=["litigation"])
    count = EvidenceItem.objects.count()
    resp = make(client, label=media_chat, from_seq=3, to_seq=3)
    assert resp.status_code == 400
    assert [(r["code"], r["label"]) for r in resp.json()["refused"]] == [("privilege_potential", media_chat)]
    kept = client.post("/api/proceedings/C1/chats/excerpts", {
        "sources": [media_chat], "start": "2024-10-13T07:00:00Z", "end": "2024-10-13T07:08:30Z"}, format="json")
    assert kept.status_code == 201, kept.content
    resp = make(client, excerpt=kept.json()["id"])
    assert resp.status_code == 400 and {r["code"] for r in resp.json()["refused"]} == {"privilege_potential",
                                                                                      "privilege_asserted"}
    assert EvidenceItem.objects.count() == count == items + 2 and held.id  # a refusal stores nothing


def test_the_saved_copy_never_changes_and_a_binder_holds_it(client, user):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    first = make(client, label=chat, from_seq=1, to_seq=12).json()
    before = stored(first["label"])
    assert hashlib.sha256(before).hexdigest() == first["sha256"]
    # The chat is read again with other settings: the copy is the file it was.
    source = source_for(chat)
    source.timezone = "Asia/Seoul"
    source.save(update_fields=["timezone"])
    imports.reparse(source)
    process(source)
    source.refresh_from_db()
    assert source.current_run.generation == 2
    assert stored(first["label"]) == before and ChatExhibit.objects.get().pdf_sha256 == first["sha256"]
    record = ChatExhibit.objects.get()
    record.title = "Changed"
    with pytest.raises(ValueError):
        record.save()
    # Making it again makes another item; the first keeps its one version.
    second = make(client, label=chat, from_seq=1, to_seq=12).json()
    assert second["label"] != first["label"] and second["sha256"] != first["sha256"]
    assert "times read in Asia/Seoul" in pages(stored(second["label"]))[0]
    assert "Reading 2 (" in pages(stored(second["label"]))[0] and "Reading 1 (" in pages(before)[0]
    assert EvidenceItem.objects.get(label=first["label"]).versions.count() == 1
    # The earlier reading can still be printed by naming it.
    old = make(client, label=chat, generation=1, from_seq=1, to_seq=2)
    assert old.status_code == 201 and "times read in America/Vancouver" in pages(stored(old.json()["label"]))[0]
    # A binder for the court holds the copy like any item, and a frozen edition keeps that version.
    binder = client.post("/api/proceedings/C1/binders", {"title": "Court book", "audience": "shareable"},
                         format="json").json()
    edition = f"/api/proceedings/C1/binder-editions/{binder['editions'][0]['id']}"
    leaf = {"volume": 1, "tab": "1", "leaf_start": 1, "label": first["label"], "version": 1, "page_start": 1}
    assert client.post(f"{edition}/leaves", leaf, format="json").status_code == 201
    assert client.post(f"{edition}/freeze").status_code == 400  # like any item: not cleared for sharing yet
    UseGrant.objects.filter(acquisition__evidence_item__label=first["label"]).update(audience="shareable")
    frozen = client.post(f"{edition}/freeze")
    assert frozen.status_code == 200, frozen.content
    placed = BinderLeaf.objects.get(edition_id=binder["editions"][0]["id"])
    assert placed.version.blob.sha256 == first["sha256"] and stored(first["label"]) == before


def test_another_case_and_a_signed_out_reader_get_nothing(client):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    made = make(client, label=chat, from_seq=1, to_seq=3).json()
    other = "/api/proceedings/C2/chat-exhibits"
    assert make(client, url=other, label=chat, from_seq=1, to_seq=3).status_code == 404
    assert client.get(other, {"label": chat}).status_code == 404
    assert client.get(other).json()["exhibits"] == []
    kept = client.post("/api/proceedings/C1/chats/excerpts", {
        "sources": [chat], "start": "2024-10-13T00:00:00Z", "end": "2024-10-15T00:00:00Z"}, format="json").json()
    assert make(client, url=other, excerpt=kept["id"]).status_code == 404
    assert client.get(other, {"excerpt": kept["id"]}).json()["exhibits"] == []
    assert client.get(f"/api/proceedings/C2/evidence/{made['label']}").status_code == 404
    # Bad requests say so; nothing is stored for them.
    assert make(client, label=chat, from_seq=3, to_seq=1).status_code == 400
    assert make(client, label=chat, from_seq=1, to_seq=99).status_code == 404
    assert make(client, label=chat).status_code == 400 and make(client).status_code == 400
    assert ChatExhibit.objects.count() == 1
    client.logout()
    assert make(client, label=chat, from_seq=1, to_seq=3).status_code in (401, 403)
    assert client.get(URL).status_code in (401, 403)


def test_only_checked_transcripts_are_printed_and_only_when_asked(client, chat, speech):  # noqa: F811
    from caseorg_core.chats.tests.test_transcripts import V1, V2, media, transcribed

    out = transcribed(client, chat)
    first = next(t for t in out["transcripts"] if t["media"] == media(chat, V1).id)
    assert any(t["media"] == media(chat, V2).id for t in out["transcripts"])  # the second stays a candidate
    url = f"{chat_base(chat)}/transcripts/{first['id']}"
    client.post(f"{url}/text", {"text": "The blue heron landed at noon", "checked": True}, format="json")

    plain = make(client, label=chat, from_seq=3, to_seq=4).json()
    text = " ".join(pages(stored(plain["label"])))
    assert "Transcript ·" not in text and "no transcript is printed" in text

    resp = make(client, label=chat, from_seq=3, to_seq=4, transcripts=True)
    assert resp.status_code == 201, resp.content
    text = " ".join(pages(stored(resp.json()["label"])))
    assert text.count("Transcript · machine transcription (small), corrected by hand") == 1
    assert "The blue heron landed at noon" in text and "not certified" in text
    assert "the recording is the evidence" in text
    assert ChatExhibit.objects.get(evidence_item__label=resp.json()["label"]).facts["transcripts"] == 1


def test_teams_display_and_record_time(client):
    from caseorg_core.chats.tests.samples import TEAMS_TRANSCRIPT

    label = text_chat(client, TEAMS_TRANSCRIPT, name="chat.html", timezone=VAN)
    result = make(client, label=label, from_seq=3, to_seq=3)
    text = " ".join(pages(stored(result.json()["label"])))
    assert "times read in UTC" in text
    assert "11:50 AM as written" in text and "11:46:00 UTC" in text


def test_historical_transcript(client, speech):
    from caseorg_core.chats.tests.test_transcripts import CHAT as original, FILES, V1, media, transcribed

    shifted = (original.splitlines()[0] + "\n" + original).encode()
    label = M.import_zip(client, M.make_zip({**FILES, "B.txt": shifted}, chat=original))
    M.index(label)
    out = transcribed(client, label)
    first = next(t for t in out["transcripts"] if t["media"] == media(label, V1).id)
    url = chat_base(label)
    client.post(f"{url}/transcripts/{first['id']}/text", {"text": "Verified words", "checked": True}, format="json")
    client.patch(url + "/settings", {"member_name": "B.txt"}, format="json")
    process(source_for(label))
    M.index(label)
    result = make(client, label=label, generation=1, from_seq=3, to_seq=3, transcripts=True)
    assert "Verified words" in " ".join(pages(stored(result.json()["label"])))


def test_combined_chat_selection(client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from caseorg_core.chats.models import ChatReview, ChatReviewBookmark

    url = URL + "/collection"
    root = "/api/proceedings/C1/chats"
    label = text_chat(client, LONG_A)
    source = source_for(label)
    groups = [{"key": f"f{source.id}", "reading": source.current_run.generation, "seqs": [3, 1]}]
    for name in ("First", "Second"):
        upload_file = SimpleUploadedFile(f"{name}.txt", SHORT_B.replace("Cy Moreau", name).encode())
        draft = client.post(root + "/reviews", {"file": upload_file}, format="multipart").data["id"]
        groups.append({"key": f"r{draft}", "reading": 0, "seqs": [1]})

    preview = make(client, url, groups=groups)
    assert preview.status_code == 200, preview.data
    assert len(preview.data["sections"]) == 3
    body = dict(groups=groups, preview=preview.data["preview"], title="Selected exchanges")
    assert make(client, url, **{**body, "preview": "invalid"}).status_code == 409
    filed = make(client, url, **body)
    assert filed.status_code == 201, filed.data
    copy = filed.data["label"]
    assert make(client, url, **body).data["label"] == copy
    text = " ".join(pages(stored(copy)))
    assert "Budget line 1" in text and "Budget line 3" in text and "Budget line 2" not in text
    assert "First" in text and "Second" in text and "Thanks" not in text
    assert ChatReviewBookmark.objects.filter(version__evidence_item__label=copy).count() == 2
    assert len(client.get(f"{root}/bookmarks/{copy}?all=1").data["links"]) == 2
    exhibit = ChatExhibit.objects.get(evidence_item__label=copy)
    assert list(exhibit.source_rows.values_list("from_seq", "to_seq")) == [(1, 1), (3, 3)]
    assert len(client.get(f"{URL}/of/{copy}").data["copy"]["made_from"]) == 2
    ChatReview.objects.filter(pk=draft).update(marks={"1": "restricted"})
    assert make(client, url, **{**body, "title": "Changed"}).status_code == 409
    assert make(client, url, groups=groups).status_code == 409
    assert not EvidenceItem.objects.filter(title="Changed").exists()
    assert make(client, url, groups=[{**groups[0], "reading": 99}]).status_code == 409
    assert make(client, url.replace("C1", "C2"), groups=groups).status_code == 404
    marked = client.post(f"{chat_base(label)}/marks", {"from_seq": 3, "to_seq": 3}, format="json")
    assert marked.status_code == 201
    assert make(client, url, groups=groups[:2]).status_code == 409
    assert client.get(f"{URL}/of/{copy}").data["copy"]["warnings"]
    assert make(client, url, groups=[{**groups[0], "seqs": [1]}]).status_code == 200

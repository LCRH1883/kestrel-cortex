"""Chat import and reader API, end to end against the database.

on_commit callbacks never fire inside a test transaction, so each test runs the queued parse
itself (caseorg_core.extraction.jobs.run_extraction) and calls the companion job directly."""

import io
import json
import os

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.chats import api as chat_api
from caseorg_core.chats.models import ChatMessage, ChatParseSettings, ChatParticipant, ChatSource
from caseorg_core.chats.services import imports
from caseorg_core.chats.services import parse as chat_parse
from caseorg_core.documents.models import Acquisition, FamilyLink
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun, Rendition, SourceBlock

from . import samples as S

PASSWORD = "a-long-test-password"
VAN = "America/Vancouver"
ANDROID_LINES = S.WHATSAPP_ANDROID_CA.split("\n")


@pytest.fixture
def user(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


def upload(client, text: str, name: str = "WhatsApp Chat with Sam Lee.txt", proceeding: str = "C1", **fields):
    data = {"files": [SimpleUploadedFile(name, text.encode(), content_type="text/plain")],
            "proceeding": proceeding, **fields}
    resp = client.post("/api/chats/import", data, format="multipart")
    assert resp.status_code == 200, resp.content
    (result,) = resp.json()["results"]
    assert result["status"] == "imported", result
    return result


def process(source: ChatSource) -> ExtractionRun:
    run = source.version.extraction_runs.filter(status=ExtractionRun.Status.PENDING).order_by("-generation").first()
    assert run is not None, "no parse queued"
    jobs.run_extraction(run.id)
    run.refresh_from_db()
    return run


def source_for(label: str, proceeding: str | None = None) -> ChatSource:
    qs = ChatSource.objects.select_related("version").filter(version__evidence_item__label=label)
    if proceeding == "":
        qs = qs.filter(version__evidence_item__proceeding__isnull=True)
    elif proceeding is not None:
        qs = qs.filter(version__evidence_item__proceeding__code=proceeding)
    return qs.get()


@pytest.fixture
def android(client):
    result = upload(client, S.WHATSAPP_ANDROID_CA, timezone=VAN, self_name="Sam Lee")
    run = process(source_for(result["label"]))
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    return result


def chat_base(label: str, code: str = "C1") -> str:
    return f"/api/proceedings/{code}/chats/{label}"


# ------------------------------------------------------------------ import and publish


def test_upload_import_preview_and_parse(client):
    result = upload(client, S.WHATSAPP_ANDROID_CA, timezone=VAN, self_name="Sam Lee")
    assert result["label"].startswith("EV-")
    preview = result["preview"]
    assert preview["profile_key"] == "whatsapp-android"
    assert preview["date_order"] == "ymd"
    assert [m["seq"] for m in preview["messages"]] == list(range(1, 9))
    assert preview["messages"][2]["direction"] == "sent"

    source = source_for(result["label"])
    assert source.status == ChatSource.Status.PENDING and source.timezone == VAN
    run = process(source)
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    source.refresh_from_db()
    assert source.status == ChatSource.Status.READY
    assert source.current_run_id == run.id
    assert source.message_count == 8
    assert source.profile_key == "whatsapp-android" and source.platform == "whatsapp"
    assert [w["code"] for w in source.warnings] == ["tz_unconfirmed"]

    messages = list(ChatMessage.objects.filter(run=run).select_related("block").order_by("seq"))
    blocks = SourceBlock.objects.filter(run=run)
    assert len(messages) == blocks.count() == 8
    for m in messages:
        assert m.block.block_type == "chat_message"
        assert m.block.block_key == f"m{m.seq}"
        assert m.block.text == m.body_text
        assert (m.block.line_start, m.block.line_end) == (m.line_start, m.line_end)
    assert messages[4].edited and messages[4].body_text == "Re: the plan: ok"

    settings_used = ChatParseSettings.objects.get(run=run)
    assert settings_used.source_id == source.id
    assert (settings_used.profile_key, settings_used.timezone, settings_used.date_order, settings_used.self_name) == \
        ("whatsapp-android", VAN, "ymd", "Sam Lee")
    assert settings_used.parser_version and len(settings_used.settings_sha256) == 64

    rendition = Rendition.objects.get(produced_by=run, kind=Rendition.Kind.CHAT_JSONL)
    lines = rendition.blob.path.read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    assert header["original_sha256"] == source.version.blob.sha256
    assert header["messages"] == 8 and len(lines) == 9
    assert json.loads(lines[1])["seq"] == 1

    people = {p.name: p for p in ChatParticipant.objects.filter(run=run)}
    assert set(people) == {"Alex Doe", "Sam Lee"}
    assert people["Sam Lee"].is_self and not people["Alex Doe"].is_self
    assert people["Sam Lee"].message_count == 3 and people["Alex Doe"].message_count == 3
    assert messages[1].participant_id == people["Alex Doe"].id


def test_reimport_same_request_replays(client):
    data = {"files": [SimpleUploadedFile("chat.txt", S.SMS_EXPORTER.encode())], "proceeding": "C1",
            "request_ids": ["chat-replay-0001"]}
    first = client.post("/api/chats/import", data, format="multipart").json()["results"][0]
    data["files"] = [SimpleUploadedFile("chat.txt", S.SMS_EXPORTER.encode())]
    again = client.post("/api/chats/import", data, format="multipart").json()["results"][0]
    assert first["status"] == "imported" and again["status"] == "replayed"
    assert again["source_id"] == first["source_id"]


def test_import_rejects_other_file_types(client):
    data = {"files": [SimpleUploadedFile("notes.pdf", b"%PDF-1.4 not a chat")], "proceeding": "C1"}
    result = client.post("/api/chats/import", data, format="multipart").json()["results"][0]
    assert result["status"] == "error"


# ------------------------------------------------------------------ reading


def test_list_detail_messages_and_original(client, android):
    label = android["label"]
    listed = client.get("/api/proceedings/C1/chats").json()["sources"]
    assert [s["label"] for s in listed if s["label"] == label] == [label]
    entry = next(s for s in listed if s["label"] == label)
    assert entry["message_count"] == 8 and entry["status"] == "ready"

    detail = client.get(chat_base(label)).json()
    assert detail["parse"]["generation"] == 1 and detail["parse"]["current"]
    assert detail["parse"]["settings"]["timezone"] == VAN
    assert detail["original"]["sha256"] == source_for(label).version.blob.sha256
    assert detail["working_copy"]["sha256"]
    assert {p["name"] for p in detail["participants"]} == {"Alex Doe", "Sam Lee"}
    assert detail["pending"] is False

    def seqs(**params):
        body = client.get(f"{chat_base(label)}/messages", params).json()
        return [m["seq"] for m in body["messages"]], body

    first, body = seqs(limit=3)
    assert first == [1, 2, 3] and body["total"] == 8 and body["has_after"] and not body["has_before"]
    assert seqs(after=2, limit=3)[0] == [3, 4, 5]
    assert seqs(before=4, limit=2)[0] == [2, 3]
    around, body = seqs(around=5, limit=4)
    assert around == [3, 4, 5, 6] and body["has_before"] and body["has_after"]
    found, body = seqs(q="caption")
    assert found == [3] and body["total"] == 1
    assert seqs(sender="Alex Doe")[0] == [2, 4, 7]
    alex = next(p["id"] for p in detail["participants"] if p["name"] == "Alex Doe")
    sam = next(p["id"] for p in detail["participants"] if p["name"] == "Sam Lee")
    group = f"s{alex},s{sam},s{alex}"
    assert seqs(person=group)[0] == [2, 3, 4, 5, 7, 8]
    assert seqs(person=group, after=3, limit=2)[0] == [4, 5]
    assert seqs(person=group, q="caption")[0] == [3]
    assert client.get(f"{chat_base(label)}/messages", {"person": f"s{alex},bad"}).status_code == 400
    assert seqs(person=f"s{alex}", after=2)[0] == [4, 7]
    assert seqs(person=f"s{alex}", q="caption")[0] == []
    assert seqs(person="s999999999999999999")[0] == []
    assert client.get(f"{chat_base(label)}/messages", {"person": "invalid"}).status_code == 400
    assert seqs(kind="system")[0] == [1, 6]
    msg = client.get(f"{chat_base(label)}/messages", {"after": 2, "limit": 1}).json()["messages"][0]
    assert msg["lines"] == [3, 5] and msg["kind"] == "media" and msg["sender"] == "Sam Lee"

    original = client.get(f"{chat_base(label)}/original", {"from": 3, "to": 5}).json()
    assert [ln["no"] for ln in original["lines"]] == [3, 4, 5]
    assert [ln["text"] for ln in original["lines"]] == ANDROID_LINES[2:5]
    assert original["line_count"] == 10
    raw = S.WHATSAPP_ANDROID_CA.encode()
    start, end = original["lines"][0]["bytes"][0], original["lines"][-1]["bytes"][1]
    assert [start, end] == msg["bytes"]
    assert raw[start:end].decode() == "\n".join(ANDROID_LINES[2:5])


def test_very_long_first_message_keeps_its_last_line_and_the_next_speaker(client):
    first = "1/27/25, 9:14 AM - Ana: Delivery list"
    last = "1/27/25, 9:35 AM - Bo: Confirmed"
    lines = [first] + [f"배달 목록 {n}" for n in range(2, 843)] + [last]
    text = "\r\n".join(lines)
    label = upload(client, text, timezone="UTC", timezone_confirmed="true")["label"]
    run = process(source_for(label))
    assert run.status == ExtractionRun.Status.READY, run.error
    base = chat_base(label)
    messages = client.get(f"{base}/messages").json()["messages"]
    assert [(m["sender"], m["lines"]) for m in messages] == [("Ana", [1, 842]), ("Bo", [843, 843])]
    raw = text.encode()
    seen = {}
    for start in (1, 381, 761):
        page = client.get(f"{base}/original", {"from": start, "to": start + 450}).json()
        assert page["line_count"] == 843 and len(page["lines"]) <= 400
        for row in page["lines"]:
            a, b = row["bytes"]
            assert raw[a:b].decode() == row["text"]
            seen[row["no"]] = row["text"]
    assert list(seen.values()) == lines


def test_settings_change_makes_new_generation(client, android):
    label = android["label"]
    source = source_for(label)
    first_run = source.current_run
    original = client.get(chat_base(label)).json()
    old_first = ChatMessage.objects.get(run=first_run, seq=2).sent_at

    resp = client.patch(f"{chat_base(label)}/settings", {"timezone": "Asia/Seoul", "date_order": "ymd"}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["pending"] is True
    source.refresh_from_db()
    assert source.status == ChatSource.Status.PENDING and source.current_run_id == first_run.id
    pending = client.get("/api/proceedings/C1/chats/timeline", {"sources": label}).json()
    assert pending["columns"][0]["timezone"] == VAN

    run = process(source)
    assert run.generation == 2 and run.status == ExtractionRun.Status.READY
    source.refresh_from_db()
    assert source.current_run_id == run.id
    assert ChatParseSettings.objects.get(run=run).timezone == "Asia/Seoul"

    detail = client.get(chat_base(label)).json()
    assert detail["parse"]["generation"] == 2 and detail["timezone"] == "Asia/Seoul"
    historical = client.get(chat_base(label), {"gen": 1}).json()
    assert historical["coverage_start"] == original["coverage_start"] != detail["coverage_start"]
    assert historical["parse"]["stats"]["lines"] == original["stats"]["lines"]
    new = client.get(f"{chat_base(label)}/messages", {"limit": 2}).json()
    old = client.get(f"{chat_base(label)}/messages", {"limit": 2, "gen": 1}).json()
    assert new["generation"] == 2 and old["generation"] == 1
    assert ChatMessage.objects.filter(run=first_run).count() == 8
    assert old["messages"][1]["sent_at"] != new["messages"][1]["sent_at"]
    assert client.get(f"{chat_base(label)}/changes").json()["counts"]["changed"] > 0
    assert old_first.isoformat().replace("+00:00", "Z") == old["messages"][1]["sent_at"]
    assert client.get(f"{chat_base(label)}/messages", {"gen": 9}).status_code == 404

    # A title-only change does not queue another parse.
    client.patch(f"{chat_base(label)}/settings", {"title": "Renamed"}, format="json")
    assert source.version.extraction_runs.count() == 2


def test_unchanged_values_with_title_change_do_not_reparse(client, android):
    label = android["label"]
    source = source_for(label)
    resp = client.patch(f"{chat_base(label)}/settings", {
        "title": "Chat with Sam", "timezone": VAN, "date_order": "", "self_name": "Sam Lee",
        "profile_key": "whatsapp-android", "member_name": "", "timezone_confirmed": False,
    }, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["title"] == "Chat with Sam" and resp.json()["pending"] is False
    assert source.version.extraction_runs.count() == 1
    source.refresh_from_db()
    assert source.status == ChatSource.Status.READY


def test_confirming_timezone_clears_reminder_without_reparse(client, android):
    label = android["label"]
    source = source_for(label)
    assert [w["code"] for w in source.warnings] == ["tz_unconfirmed"]
    resp = client.patch(f"{chat_base(label)}/settings", {"timezone_confirmed": True}, format="json")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["timezone_confirmed"] is True and body["warnings"] == [] and body["pending"] is False
    source.refresh_from_db()
    assert source.version.extraction_runs.count() == 1
    assert source.status == ChatSource.Status.READY and source.warnings == []
    # Un-confirming brings the reminder back, still without a new parse.
    client.patch(f"{chat_base(label)}/settings", {"timezone_confirmed": False}, format="json")
    source.refresh_from_db()
    assert [w["code"] for w in source.warnings] == ["tz_unconfirmed"]
    assert source.version.extraction_runs.count() == 1


def test_preview_with_overrides(client):
    result = upload(client, S.WHATSAPP_IOS_AMBIGUOUS, name="_chat.txt")
    label = result["label"]
    assert result["preview"]["date_ambiguous"] is True
    process(source_for(label))
    body = client.post(f"{chat_base(label)}/preview", {"date_order": "mdy"}, format="json").json()
    assert body["date_order"] == "mdy" and not body["date_ambiguous"]
    assert body["messages"][0]["sent_local"] == "2024-01-02T10:00:00"
    source = source_for(label)
    assert source.status == ChatSource.Status.NEEDS_REVIEW  # ambiguous date order needs a decision
    assert source.current_run.status == ExtractionRun.Status.READY  # but the messages are published


# ------------------------------------------------------------------ scope


def test_chat_is_invisible_from_other_proceeding(client, android):
    label = android["label"]
    assert label not in [s["label"] for s in client.get("/api/proceedings/C2/chats").json()["sources"]]
    other = chat_base(label, "C2")
    assert client.get(other).status_code == 404
    assert client.get(f"{other}/messages").status_code == 404
    assert client.get(f"{other}/original").status_code == 404
    assert client.patch(f"{other}/settings", {"timezone": "UTC"}, format="json").status_code == 404
    assert client.post(f"{other}/preview", {}, format="json").status_code == 404
    assert client.get(chat_base(label), {"v": "1"}).status_code == 200
    assert client.get(chat_base(label, "C2"), {"v": "1"}).status_code == 404
    assert source_for(label).version.extraction_runs.count() == 1  # the refused PATCH queued nothing


def test_inbox_import_is_visible_in_no_proceeding(client):
    result = upload(client, S.SMS_EXPORTER, name="sms.txt", proceeding="")
    label = result["label"]
    process(source_for(label))
    for code in ("C1", "C2"):
        assert label not in [s["label"] for s in client.get(f"/api/proceedings/{code}/chats").json()["sources"]]
        assert client.get(chat_base(label, code)).status_code == 404


# ------------------------------------------------------------------ import folder (paths)


@pytest.fixture
def import_root(settings, tmp_path):
    root = tmp_path / "imports"
    folder = root / "WhatsApp Chat with Sam Lee"
    folder.mkdir(parents=True)
    (folder / "WhatsApp Chat with Sam Lee.txt").write_bytes(S.WHATSAPP_ANDROID_CA.encode())
    (folder / "IMG-20241013-WA0001.jpg").write_bytes(b"\xff\xd8\xff\xe0synthetic-jpeg")
    (root / "outside-folder.txt").write_text("x")
    (tmp_path / "secret.txt").write_text("not in the import root")
    settings.CHAT_IMPORT_DIRS = [str(root)]
    return root


def test_path_import_with_companions(client, import_root):
    resp = client.post("/api/chats/import-path", {"path": "WhatsApp Chat with Sam Lee", "proceeding": "C1",
                                                  "timezone": VAN, "self_name": "Sam Lee"}, format="json")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["status"] == "imported" and body["companions_queued"] == 1
    label = body["label"]
    source = source_for(label)
    run = process(source)
    assert run.status == ExtractionRun.Status.READY
    media = ChatMessage.objects.get(run=run, seq=3)
    assert media.media_refs == [{"name": "IMG-20241013-WA0001.jpg", "present": None}]

    acquisition = Acquisition.objects.get(evidence_item=source.version.evidence_item)
    counts = imports.import_companions(acquisition.id, str(import_root / "WhatsApp Chat with Sam Lee"),
                                       ["IMG-20241013-WA0001.jpg"])
    assert counts == {"imported": 1, "existing": 0, "failed": 0}
    link = FamilyLink.objects.get(parent_version=source.version)
    assert link.filename == "IMG-20241013-WA0001.jpg" and link.role == FamilyLink.Role.ATTACHMENT
    # The attachment is its own evidence item, visible in the same proceeding.
    assert client.get(f"/api/proceedings/C1/evidence/{link.child_item.label}").status_code == 200

    rerun = process(source)
    assert rerun.generation == 2
    media = ChatMessage.objects.get(run=rerun, seq=3)
    assert media.media_refs == [{"name": "IMG-20241013-WA0001.jpg", "present": True}]
    assert client.get(chat_base(label)).json()["attachments_linked"] == 1

    again = imports.import_companions(acquisition.id, str(import_root / "WhatsApp Chat with Sam Lee"),
                                      ["IMG-20241013-WA0001.jpg", "../secret.txt"])
    assert again == {"imported": 0, "existing": 1, "failed": 1}


def test_path_import_refuses_paths_outside_root(client, import_root, tmp_path):
    for path in ("../secret.txt", str(tmp_path / "secret.txt"), "../", "/etc"):
        resp = client.post("/api/chats/import-path", {"path": path, "proceeding": "C1"}, format="json")
        assert resp.status_code == 400, path
    assert client.get("/api/chats/import-folder", {"path": "../"}).status_code == 400


def test_import_folder_lists_entries(client, import_root):
    body = client.get("/api/chats/import-folder").json()
    assert body["relative"] == "" and body["parent"] is None
    assert [(e["name"], e["dir"]) for e in body["entries"]] == [
        ("WhatsApp Chat with Sam Lee", True), ("outside-folder.txt", False),
    ]
    inner = client.get("/api/chats/import-folder", {"path": "WhatsApp Chat with Sam Lee"}).json()
    assert {e["name"]: e["chat"] for e in inner["entries"]} == {
        "IMG-20241013-WA0001.jpg": False, "WhatsApp Chat with Sam Lee.txt": True,
    }
    assert inner["relative"] == "WhatsApp Chat with Sam Lee"


def test_path_import_without_configured_root(client, settings):
    settings.CHAT_IMPORT_DIRS = []
    resp = client.post("/api/chats/import-path", {"path": "x.txt", "proceeding": "C1"}, format="json")
    assert resp.status_code == 400


# ------------------------------------------------------------------ search


def test_chat_message_found_by_search(client, android):
    label = android["label"]
    resp = client.get("/api/proceedings/C1/search", {"q": "Running late"})
    assert resp.status_code == 200, resp.content
    hits = [r for r in resp.json()["results"] if r["kind"] == "evidence_passage" and r["label"] == label]
    assert hits, resp.json()
    assert hits[0]["url"].startswith(f"/c/C1/chats/{label}")
    assert hits[0]["url"].endswith("&gen=1&msg=2")
    other = client.get("/api/proceedings/C2/search", {"q": "Running late"}).json()
    assert not [r for r in other["results"] if r.get("label") == label]


def test_count_mismatch_chat_is_still_searchable(client):
    text = S.sms_with_count(4).replace(" Last\n", " Zanzibarite quokka\n")
    result = upload(client, text, name="sms.txt", timezone=VAN)
    label = result["label"]
    run = process(source_for(label))
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    source = source_for(label)
    assert source.status == ChatSource.Status.NEEDS_REVIEW
    assert "count_mismatch" in [w["code"] for w in source.warnings]
    resp = client.get("/api/proceedings/C1/search", {"q": "quokka"})
    hits = [r for r in resp.json()["results"] if r["kind"] == "evidence_passage" and r["label"] == label]
    assert hits and hits[0]["url"].endswith("&msg=3")


def test_empty_parse_needs_review(client):
    text = "[Exported on 08/11/2025, 10:31 with SMS Exporter android app:\n" \
           "Conversation with Alex Doe (+15550100000)\n0 messages\n"
    result = upload(client, text, name="empty.txt", profile_key="sms-exporter")
    run = process(source_for(result["label"]))
    assert run.status == ExtractionRun.Status.NEEDS_REVIEW
    assert source_for(result["label"]).status == ChatSource.Status.NEEDS_REVIEW


# ------------------------------------------------------------------ review fixes


def test_symlinked_chat_file_in_folder_is_never_imported(client, import_root, tmp_path):
    folder = import_root / "linked"
    folder.mkdir()
    os.symlink(tmp_path / "secret.txt", folder / "_chat.txt")
    resp = client.post("/api/chats/import-path", {"path": "linked", "proceeding": "C1"}, format="json")
    assert resp.status_code == 400, resp.content
    # With a real chat beside it, the real one is chosen and the link is not a companion.
    (folder / "WhatsApp Chat.txt").write_bytes(S.WHATSAPP_ANDROID_CA.encode())
    os.symlink(tmp_path / "secret.txt", folder / "IMG-link.jpg")
    (folder / "IMG-real.jpg").write_bytes(b"\xff\xd8\xff")
    body = client.post("/api/chats/import-path", {"path": "linked", "proceeding": "C1"}, format="json").json()
    assert body["status"] == "imported" and body["companions_queued"] == 1
    source = source_for(body["label"])
    assert source.version.original_name == "WhatsApp Chat.txt"
    acquisition = Acquisition.objects.get(evidence_item=source.version.evidence_item)
    counts = imports.import_companions(acquisition.id, str(folder), ["IMG-link.jpg", "IMG-real.jpg", "../secret.txt"])
    assert counts == {"imported": 1, "existing": 0, "failed": 2}


def test_special_files_and_bad_paths_are_refused(client, import_root):
    os.mkfifo(import_root / "pipe.txt")
    for path in ("pipe.txt", "exp\x00x"):
        resp = client.post("/api/chats/import-path", {"path": path, "proceeding": "C1"}, format="json")
        assert resp.status_code == 400, (path, resp.content)
    with pytest.raises(imports.ImportPathError):
        imports.resolve_import_path("a\x00b")


def test_import_folder_does_not_follow_links(client, import_root, tmp_path):
    os.symlink(tmp_path / "secret.txt", import_root / "link.txt")
    os.symlink(tmp_path, import_root / "linkdir")
    entries = {e["name"]: e for e in client.get("/api/chats/import-folder").json()["entries"]}
    assert entries["link.txt"] == {"name": "link.txt", "dir": False, "link": True, "size": None, "chat": False,
                                   "purview": False}
    assert entries["linkdir"]["dir"] is False and entries["linkdir"]["link"] is True
    assert entries["outside-folder.txt"]["size"] == 1 and entries["outside-folder.txt"]["link"] is False


def test_replayed_request_id_from_elsewhere_reveals_nothing(client):
    data = {"files": [SimpleUploadedFile("chat.txt", S.WHATSAPP_ANDROID_CA.encode())], "proceeding": "C1",
            "request_ids": ["shared-request-01"]}
    first = client.post("/api/chats/import", data, format="multipart").json()["results"][0]
    assert first["status"] == "imported"
    for proceeding in ("C2", ""):
        data.update(files=[SimpleUploadedFile("chat.txt", b"anything")], proceeding=proceeding)
        again = client.post("/api/chats/import", data, format="multipart").json()["results"][0]
        assert again["status"] == "replayed" and again["label"] is None
        assert "preview" not in again and "source_id" not in again
    assert ChatSource.objects.count() == 1


def test_replayed_request_id_of_non_chat_creates_no_chat(client, user):
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.documents.intake import import_file

    result = import_file(user=user, stream=io.BytesIO(b"# Notes\n\nplain markdown\n"), filename="notes.md",
                         proceeding=Proceeding.objects.get(code="C1"), request_id="markdown-req-01", synthetic=True)
    data = {"files": [SimpleUploadedFile("chat.txt", S.WHATSAPP_ANDROID_CA.encode())], "proceeding": "C1",
            "request_ids": ["markdown-req-01"]}
    again = client.post("/api/chats/import", data, format="multipart").json()["results"][0]
    assert again["status"] == "replayed" and again["label"] == result.version.evidence_item.label
    assert "preview" not in again
    assert not ChatSource.objects.filter(version=result.version).exists()


def test_long_zip_member_name_publishes(client):
    long_name = "exports/" * 40 + "WhatsApp Chat with Sam Lee.txt"
    data = {"files": [SimpleUploadedFile("export.zip", S.whatsapp_zip(chat_name=long_name))], "proceeding": "C1"}
    result = client.post("/api/chats/import", data, format="multipart").json()["results"][0]
    assert result["status"] == "imported", result
    source = source_for(result["label"])
    run = process(source)
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    source.refresh_from_db()
    assert len(source.member_name) > 255 and source.member_name == long_name
    assert ChatParseSettings.objects.get(run=run).member_name == long_name


def test_publish_uses_the_settings_the_parse_read(client, monkeypatch):
    result = upload(client, S.WHATSAPP_ANDROID_CA, timezone=VAN, self_name="Sam Lee")
    source = source_for(result["label"])
    real_parse = chat_parse.engine.parse

    def parse_then_change(*args, **kwargs):
        out = real_parse(*args, **kwargs)
        ChatSource.objects.filter(id=source.id).update(self_name="Alex Doe", timezone="Asia/Seoul")
        return out

    monkeypatch.setattr(chat_parse.engine, "parse", parse_then_change)
    run = process(source)
    used = ChatParseSettings.objects.get(run=run)
    assert (used.self_name, used.timezone) == ("Sam Lee", VAN)
    assert {p.name for p in ChatParticipant.objects.filter(run=run, is_self=True)} == {"Sam Lee"}
    header = json.loads(Rendition.objects.get(produced_by=run).blob.path.read_text().splitlines()[0])
    assert (header["self_name"], header["timezone"]) == ("Sam Lee", VAN)


def test_settings_change_does_not_overwrite_a_parse_published_meanwhile(client, monkeypatch):
    result = upload(client, S.WHATSAPP_ANDROID_CA, timezone=VAN)
    label = result["label"]
    stale = source_for(label)  # loaded before the parse publishes
    run = process(source_for(label))
    real_source = chat_api._source
    monkeypatch.setattr(chat_api, "_source", lambda code, lbl, request: (real_source(code, lbl, request)[0], stale))
    resp = client.patch(f"{chat_base(label)}/settings", {"title": "Renamed"}, format="json")
    assert resp.status_code == 200, resp.content
    source = source_for(label)
    assert source.title == "Renamed"
    assert source.current_run_id == run.id and source.status == ChatSource.Status.READY
    assert source.message_count == 8


def test_empty_reread_keeps_the_last_messages_and_original_lines_until_recovery(client):
    label = upload(client, S.WHATSAPP_ANDROID_CA, timezone=VAN, timezone_confirmed="true")["label"]
    base = chat_base(label)
    first = process(source_for(label))
    before = client.get(f"{base}/messages").json()
    original = client.get(f"{base}/original", {"from": 3, "to": 5}).json()
    assert client.patch(f"{base}/settings", {"profile_key": "sms-exporter"}, format="json").status_code == 200
    empty = process(source_for(label))
    assert empty.status == ExtractionRun.Status.NEEDS_REVIEW
    current = source_for(label)
    assert current.current_run_id == first.pk and current.message_count == 8
    assert current.warnings[-1]["code"] == "last_parse_empty"
    assert current.warnings[-1]["run"] == empty.pk
    assert client.get(f"{base}/messages").json() == before
    assert client.get(f"{base}/original", {"from": 3, "to": 5}).json() == original
    assert client.get(f"{base}/messages", {"gen": empty.generation}).json()["messages"] == []
    assert client.patch(f"{base}/settings", {"profile_key": "whatsapp-android"}, format="json").status_code == 200
    good = process(current)
    current.refresh_from_db()
    assert current.current_run_id == good.pk and current.warnings == []
    assert client.get(f"{base}/messages", {"gen": first.generation}).json()["messages"] == before["messages"]


@pytest.mark.parametrize("fails_first", [True, False])
@pytest.mark.parametrize("older_fails", [True, False])
def test_chat_warning_follows_the_newest_attempt_in_either_completion_order(client, fails_first, older_fails):
    label = upload(client, S.WHATSAPP_ANDROID_CA, timezone=VAN, timezone_confirmed="true")["label"]
    source = source_for(label)
    older = source.version.extraction_runs.get()
    newer = ExtractionRun.objects.get(pk=imports.reparse(source))
    bad, good = (older, newer) if older_fails else (newer, older)
    bad.status = ExtractionRun.Status.RUNNING
    bad.save(update_fields=["status"])
    if fails_first:
        chat_parse._fail(bad, source, "parse", "Interrupted")
    assert process(source).id == good.pk
    if not fails_first:
        chat_parse._fail(bad, source, "parse", "Interrupted")
    source.refresh_from_db()
    assert source.current_run_id == good.pk and source.message_count == 8
    assert source.status == ChatSource.Status.READY
    if older_fails:
        assert source.warnings == []
    else:
        assert [(w["code"], w["run"]) for w in source.warnings] == [("last_parse_failed", bad.pk)]
    # A second callback after publication cannot rewrite a completed attempt.
    prior = source.warnings
    chat_parse._fail(good, source, "parse", "Already finished")
    source.refresh_from_db()
    assert source.warnings == prior


def test_failed_reparse_keeps_current_parse(client):
    data = {"files": [SimpleUploadedFile("export.zip", S.whatsapp_zip())], "proceeding": "C1", "timezone": VAN}
    label = client.post("/api/chats/import", data, format="multipart").json()["results"][0]["label"]
    first = process(source_for(label))
    resp = client.patch(f"{chat_base(label)}/settings", {"member_name": "missing.txt"}, format="json")
    assert resp.status_code == 200
    failed = process(source_for(label))
    assert failed.status == ExtractionRun.Status.FAILED
    source = source_for(label)
    assert source.current_run_id == first.id
    assert source.status == ChatSource.Status.READY
    assert [w["code"] for w in source.warnings] == ["tz_unconfirmed", "last_parse_failed"]
    # A later good parse clears the failure note.
    client.patch(f"{chat_base(label)}/settings", {"member_name": "WhatsApp Chat with Sam Lee.txt"}, format="json")
    process(source_for(label))
    assert [w["code"] for w in source_for(label).warnings] == ["tz_unconfirmed"]


def test_generations_number_in_sequence(client, android):
    source = source_for(android["label"])
    for _ in range(2):
        imports.reparse(source)
    assert list(source.version.extraction_runs.order_by("generation").values_list("generation", flat=True)) == [1, 2, 3]


def test_parse_names_the_chat_only_while_the_title_is_the_file_name(client):
    plain = upload(client, S.SMS_EXPORTER, name="sms_export.txt", timezone=VAN)
    process(source_for(plain["label"]))
    assert source_for(plain["label"]).title == "SMS Exporter (Android) · Alex Doe"

    typed = upload(client, S.SMS_EXPORTER.replace("Last", "Last typed"), name="sms_export.txt", timezone=VAN,
                   title="Thread with Alex")
    process(source_for(typed["label"]))
    assert source_for(typed["label"]).title == "Thread with Alex"


def test_kakao_export_imports_and_reads(client):
    result = upload(client, S.KAKAO_EN, name="KakaoTalk_Chat_Alex.txt", timezone="Asia/Seoul")
    source = source_for(result["label"])
    assert result["preview"]["profile_key"] == "kakao-en"
    assert process(source).status == ExtractionRun.Status.READY
    source.refresh_from_db()
    assert source.platform == "kakao" and source.message_count == 4
    assert source.title == "KakaoTalk (English) · Chat with Alex Doe"
    first = client.get(f"{chat_base(result['label'])}/messages").json()["messages"][0]
    assert first["sent_at"] == "2024-10-09T00:41:00Z" and first["sent_raw"] == "9:41 AM"


def test_teams_transcript_imports_in_utc(client):
    result = upload(client, S.TEAMS_TRANSCRIPT, name="Chat with Alex Doe.html")
    source = source_for(result["label"])
    assert source.version.blob.media_type == "text/html"
    assert process(source).status == ExtractionRun.Status.READY
    source.refresh_from_db()
    assert source.platform == "teams" and source.message_count == 3
    assert "tz_unconfirmed" not in [w["code"] for w in source.warnings]
    assert (source.timezone, source.timezone_confirmed) == ("UTC", True)
    msgs = client.get(f"{chat_base(result['label'])}/messages").json()["messages"]
    assert [m["reply_to_seq"] for m in msgs] == [None, 1, None]
    assert client.post("/api/chats/profiles", {"source": "teams-purview"}, format="json").status_code == 400


def test_sms_export_remains_evidence_outside_correspondence(client):
    result = upload(client, S.SMS_EXPORTER, name="sms.txt")
    label = result["label"]
    process(source_for(label))
    assert label.startswith("EV-")
    assert label in {row["label"] for row in client.get("/api/proceedings/C1/evidence").json()}
    mailbox = "/api/proceedings/C1/correspondence"
    assert client.get(mailbox).json()["results"] == []
    assert client.get(f"{mailbox}/{label}").status_code == 404


def test_private_review_before_evidence(client, user):
    url = "/api/proceedings/C1/chats/reviews"
    count = Acquisition.objects.count()
    response = client.post(url, {"file": SimpleUploadedFile("chat.txt", S.WHATSAPP_ANDROID_CA.encode())},
                           format="multipart")
    assert response.status_code == 201, response.content
    detail = f"{url}/{response.data['id']}"
    assert client.get(detail.replace("C1", "C2")).status_code == 404
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user(username="other-reviewer"))
    assert other.get(detail).status_code == 404
    rows = client.get(detail).data["rows"]
    assert rows[1]["day"] == "2024-10-13"
    assert client.get(url).json() == [{"id": response.data["id"], "name": "chat.txt", "count": len(rows),
                                      "first_day": rows[0]["day"], "last_day": rows[-1]["day"]}]
    assert other.get(url).json() == []

    def change(action, selection, revision):
        return client.post(detail, dict(action=action, selection=selection, revision=revision), format="json")

    assert change("restricted", [2], 0).status_code == 400  # merged into Confidential
    for index, action in enumerate(["ignore", "confidential", "confidential"]):
        assert change(action, [index + 2], index).status_code == 200
        assert change("preview", [1, index + 2], index + 1).status_code == 409
        assert change("file", [1, index + 2], index + 1).status_code == 409
    preview = change("preview", [1, 5], 3)
    assert preview.status_code == 200
    assert preview["Cache-Control"] == "no-store"
    assert change("file", [1], 0).status_code == 409
    assert Acquisition.objects.count() == count
    response = client.post(detail, {"action": "file", "selection": [5, 1], "revision": 3,
                                    "title": "Plan discussion"}, format="json")
    assert response.status_code == 200, response.content
    from caseorg_core.documents.models import DocumentVersion
    version = DocumentVersion.objects.get(evidence_item__label=response.data["label"])
    assert version.evidence_item.title == "Plan discussion"
    bookmark = f"/api/proceedings/C1/chats/bookmarks/{response.data['label']}"
    assert client.get(bookmark).json() == {"review": int(detail.split("/")[-1]), "msg": 1, "count": 2}
    assert other.get(bookmark).json() == {}
    assert client.get(detail).json()["filed"] == [
        {"label": response.data["label"], "title": "Plan discussion", "ranges": [[1, 1], [5, 5]]},
    ]
    text = version.blob.path.read_text()
    assert preview.data["text"] == text
    assert "Messages omitted" in text and "the plan" in text
    assert "Running late" not in text and "Caption" not in text
    assert change("restore", [2], 3).status_code == 200
    data = client.get(detail).data
    assert data["marks"] == {"3": "confidential", "4": "confidential"}
    # Each marking is one section; restoring its only message removed the Ignored one.
    assert [(s["status"], s["ranges"]) for s in data["sections"]] == [("confidential", [[3, 3]]),
                                                                      ("confidential", [[4, 4]])]


def test_review_requires_explicit_ambiguous_dates(client):
    url = "/api/proceedings/C1/chats/reviews"

    def stage(text, order=""):
        return client.post(url, {"file": SimpleUploadedFile("chat.txt", text.encode()), "order": order},
                           format="multipart")

    assert stage(S.WHATSAPP_IOS_AMBIGUOUS).status_code == 400
    assert client.get(url).data == []
    draft = stage(S.WHATSAPP_IOS_AMBIGUOUS, "dmy")
    assert client.get(f"{url}/{draft.data['id']}").data["rows"][0]["day"] == "2024-02-01"
    kakao = stage(S.KAKAO_EN)
    assert "2024-10-09" in client.get(f"{url}/{kakao.data['id']}").data["rows"][0]["time"]


def test_review_carries_sms_direction_and_clock(client):
    url = "/api/proceedings/C1/chats/reviews"
    upload = SimpleUploadedFile("conversation.txt", S.SMS_EXPORTER.encode())
    result = client.post(url, {"file": upload, "order": "mdy"}, format="multipart")
    assert result.status_code == 201, result.content
    rows = client.get(f"{url}/{result.data['id']}").data["rows"]
    assert [row["direction"] for row in rows[:2]] == ["sent", "received"]
    assert rows[0]["clock"] == "16:41"

"""Importing a whole Purview eDiscovery export folder. The export is built in a temp folder; every name is invented."""

import csv
import io

import pytest

from caseorg_core.chats.models import ChatSource
from caseorg_core.chats.services import imports
from caseorg_core.chats.services import purview_manifest as pm
from caseorg_core.documents.models import Acquisition, DocumentVersion
from caseorg_core.extraction.models import ExtractionRun

from . import samples as S
from .test_api import client, process, source_for, user  # noqa: F401 - fixtures

EXPORT = "Export Alpha"
STAMP = "12.05.2026-0937AM"
MAILBOX = "sam.lee@example.test"
ITEMS = f"Items.1.001.{EXPORT}_files"
TEAMS_DIR = f"{ITEMS}/Exchange/{MAILBOX}/TeamsMessagesData"
MEETING = "<!DOCTYPE html>\n<html><body><div class=\"meeting\"><p>Weekly sync notes</p></div></body></html>\n"
HEADERS = ["File ID", "Conversation name", "ThreadId", "Participants", "Custodian", "Item status",
           "Export native path", "Date"]
ROWS = [
    ["f1", "Chat with Alex Doe", "19:aa11@thread.v2", "Alex Doe; Sam Lee", "Sam Lee", "Success",
     f"{ITEMS}\\Exchange\\{MAILBOX}\\TeamsMessagesData\\Chat with Alex Doe.html", "2024-10-13"],
    ["f2", "Chat with Robin Park", "19:bb22@thread.v2", "Robin Park; Sam Lee", "Sam Lee", "Success",
     f"{ITEMS}\\Exchange\\{MAILBOX}\\TeamsMessagesData\\Chat with Robin Park.html", "2024-10-14"],
    ["f3", "Weekly sync", "19:cc33@thread.v2", "Sam Lee", "Sam Lee", "Success",
     f"{ITEMS}\\Exchange\\{MAILBOX}\\SkypeSpacesData\\Weekly sync.html", "2024-10-15"],
    ["f4", "Chat with Jamie Roe", "19:dd44@thread.v2", "Jamie Roe; Sam Lee", "Sam Lee", "Retrieval error", "",
     "2024-10-16"],
]


def write_report(folder, headers=HEADERS, rows=ROWS, bom=True):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(headers)
    writer.writerows(rows)
    reports = folder / f"Reports-{EXPORT}-{STAMP}"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / f"Items_0_{STAMP}.csv").write_bytes((b"\xef\xbb\xbf" if bom else b"") + out.getvalue().encode())
    (reports / f"Summary_{STAMP}.csv").write_text("Export name,Items\nExport Alpha,4\n")
    return reports


@pytest.fixture
def export(settings, tmp_path):
    root = tmp_path / "imports"
    folder = root / EXPORT
    teams = folder / TEAMS_DIR
    teams.mkdir(parents=True)
    (teams / "Chat with Alex Doe.html").write_bytes(S.TEAMS_TRANSCRIPT.encode())
    (teams / "Chat with Robin Park.html").write_bytes(
        S.TEAMS_TRANSCRIPT.replace("Alex Doe", "Robin Park").replace("alex.doe", "robin.park").encode())
    (teams / "chart.png").write_bytes(b"\x89PNG\r\n\x1a\nsynthetic")
    skype = folder / ITEMS / "Exchange" / MAILBOX / "SkypeSpacesData"
    skype.mkdir()
    (skype / "Weekly sync.html").write_bytes(MEETING.encode())
    write_report(folder)
    (root / "Plain folder").mkdir()
    (root / "Plain folder" / "notes.txt").write_text("x")
    (tmp_path / "secret.txt").write_text("not in the import root")
    settings.CHAT_IMPORT_DIRS = [str(root)]
    return folder


def run_import(client, proceeding="C1", **fields):
    resp = client.post("/api/chats/import-purview", {"path": EXPORT, "proceeding": proceeding, **fields},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_folder_listing_marks_a_purview_export(client, export):
    body = client.get("/api/chats/import-folder").json()
    assert {e["name"]: e["purview"] for e in body["entries"]} == {EXPORT: True, "Plain folder": False}
    assert body["purview"] is False
    assert client.get("/api/chats/import-folder", {"path": EXPORT}).json()["purview"] is True
    # Both halves are needed: the item report and at least one transcript.
    assert not pm.is_export(export / ITEMS) and not pm.is_export(export.parent / "Plain folder")
    (export / f"Reports-{EXPORT}-{STAMP}" / f"Items_0_{STAMP}.csv").unlink()
    assert not pm.is_export(export)


def test_import_stores_transcripts_other_html_and_reports_gaps(client, export):
    body = run_import(client, method="disclosure", received_from="Records office")
    assert body["proceeding"] == "C1" and body["total"] == 3 and body["next_offset"] is None
    assert body["export"]["name"] == EXPORT and body["export"]["date"] == STAMP
    assert body["export"]["columns_missing"] == [] and body["failed"] == [] and body["other_files"] == 1
    assert [(c["name"], c["status"], c["conversation_name"], c["thread_id"]) for c in body["chats"]] == [
        ("Chat with Alex Doe.html", "imported", "Chat with Alex Doe", "19:aa11@thread.v2"),
        ("Chat with Robin Park.html", "imported", "Chat with Robin Park", "19:bb22@thread.v2"),
    ]
    (kept,) = body["kept"]
    assert kept["name"] == "Weekly sync.html" and kept["reason"] == "not a chat transcript"
    assert kept["label"].startswith("EV-") and kept["status"] == "imported"
    # What Purview could not retrieve is reported with its conversation, never hidden.
    assert body["gap_count"] == 1
    (gap,) = body["gaps"]
    assert (gap["conversation_name"], gap["status"], gap["custodian"], gap["row"]) == (
        "Chat with Jamie Roe", "Retrieval error", "Sam Lee", 5)

    source = source_for(body["chats"][0]["label"])
    facts = source.stats["purview"]
    assert facts["export_name"] == EXPORT and facts["export_date"] == STAMP
    assert facts["custodian"] == "Sam Lee" and facts["mailbox_folder"] == MAILBOX
    assert facts["thread_id"] == "19:aa11@thread.v2" and facts["conversation_name"] == "Chat with Alex Doe"
    assert facts["participants"] == "Alex Doe; Sam Lee" and facts["item_status"] == "Success"
    assert facts["in_report"] and facts["report_row"] == 2 and facts["file"] == f"{TEAMS_DIR}/Chat with Alex Doe.html"
    assert facts["sha256"] == source.version.blob.sha256 and len(facts["reports"][0]["sha256"]) == 64
    acquisition = Acquisition.objects.get(evidence_item=source.version.evidence_item)
    assert (acquisition.method, acquisition.received_from) == ("disclosure", "Records office")

    # The parse is queued as for any chat, and publishing it keeps the custody facts.
    assert source.profile_key == "teams-purview" and source.status == ChatSource.Status.PENDING
    assert process(source).status == ExtractionRun.Status.READY
    source.refresh_from_db()
    assert source.platform == "teams" and source.message_count == 3
    assert source.stats["purview"] == facts and "participants" in source.stats
    assert client.get(f"/api/proceedings/C1/chats/{body['chats'][0]['label']}").json()["stats"]["purview"] == facts

    # The other HTML file is ordinary evidence, not a chat.
    version = DocumentVersion.objects.get(evidence_item__label=kept["label"])
    assert version.kind == DocumentVersion.Kind.HTML and not ChatSource.objects.filter(version=version).exists()
    assert client.get(f"/api/proceedings/C1/evidence/{kept['label']}").status_code == 200


def test_importing_the_same_export_again_stores_nothing_twice(client, export):
    first = run_import(client)
    before = (Acquisition.objects.count(), ChatSource.objects.count(), DocumentVersion.objects.count())
    again = run_import(client)
    assert (Acquisition.objects.count(), ChatSource.objects.count(), DocumentVersion.objects.count()) == before
    assert [c["status"] for c in again["chats"]] == ["replayed", "replayed"]
    assert [c["label"] for c in again["chats"]] == [c["label"] for c in first["chats"]]
    assert again["kept"][0]["status"] == "replayed" and again["kept"][0]["label"] == first["kept"][0]["label"]
    assert again["gap_count"] == 1
    # Moving the export folder changes nothing either: ids come from the place inside the export and the bytes.
    export.rename(export.parent / "Renamed export")
    moved = client.post("/api/chats/import-purview", {"path": "Renamed export", "proceeding": "C1"}, format="json")
    assert [c["status"] for c in moved.json()["chats"]] == ["replayed", "replayed"]
    assert Acquisition.objects.count() == before[0]


def test_import_in_pages_covers_every_file_once(client, export):
    seen, offset = [], 0
    while offset is not None:
        body = run_import(client, offset=offset, limit=1)
        assert body["total"] == 3 and len(body["chats"]) + len(body["kept"]) == 1
        seen += [e["name"] for e in body["chats"] + body["kept"]]
        offset = body["next_offset"]
    assert seen == ["Weekly sync.html", "Chat with Alex Doe.html", "Chat with Robin Park.html"]
    assert ChatSource.objects.count() == 2


def test_paths_outside_the_import_folder_and_other_folders_are_refused(client, export, tmp_path):
    outside = tmp_path / "elsewhere" / EXPORT
    outside.parent.mkdir()
    export.rename(outside)  # a real export, but not under the import root
    (export.parent / "link").symlink_to(outside, target_is_directory=True)
    for path in ("../elsewhere/" + EXPORT, str(outside), "link", "../", "/etc", "Plain folder", "missing"):
        resp = client.post("/api/chats/import-purview", {"path": path, "proceeding": "C1"}, format="json")
        assert resp.status_code == 400, path
    assert client.post("/api/chats/import-purview", {"proceeding": "C1"}, format="json").status_code == 400
    assert not ChatSource.objects.exists()


def test_linked_files_inside_an_export_are_never_read(client, export, tmp_path):
    (export / TEAMS_DIR / "linked.html").symlink_to(tmp_path / "secret.txt")
    outside = tmp_path / "more"
    outside.mkdir()
    (outside / "Chat with Kim Vale.html").write_bytes(S.TEAMS_TRANSCRIPT.encode())
    (export / ITEMS / "Exchange" / "linked-mailbox").symlink_to(outside, target_is_directory=True)
    body = run_import(client)
    assert body["total"] == 3 and len(body["chats"]) == 2 and body["failed"] == []


def test_another_proceeding_cannot_see_the_imported_items(client, export):
    body = run_import(client)
    labels = [c["label"] for c in body["chats"]]
    for label in labels:
        process(source_for(label))
    listed = [s["label"] for s in client.get("/api/proceedings/C2/chats").json()["sources"]]
    assert not set(labels) & set(listed)
    for label in labels:
        assert client.get(f"/api/proceedings/C2/chats/{label}").status_code == 404
        assert client.get(f"/api/proceedings/C2/chats/{label}/messages").status_code == 404
        assert client.get(f"/api/proceedings/C1/chats/{label}").status_code == 200
    assert client.get(f"/api/proceedings/C2/evidence/{body['kept'][0]['label']}").status_code == 404
    # Importing the same export for the other proceeding makes its own independent items and never names C1's chats.
    from caseorg_core.documents.models import EvidenceItem

    c1_ids = set(EvidenceItem.objects.filter(proceeding__code="C1", label__in=labels).values_list("id", flat=True))
    other = run_import(client, proceeding="C2")
    assert [c["status"] for c in other["chats"]] == ["imported", "imported"]
    c2_ids = set(
        EvidenceItem.objects.filter(
            proceeding__code="C2", label__in=[c["label"] for c in other["chats"]]
        ).values_list("id", flat=True)
    )
    assert c1_ids and c2_ids and not (c1_ids & c2_ids)
    assert all(c["duplicate_of"] == [] and c["duplicate_elsewhere"] for c in other["chats"])


def test_inbox_import_is_visible_in_no_proceeding(client, export):
    body = run_import(client, proceeding="")
    assert body["proceeding"] is None and len(body["chats"]) == 2
    for code in ("C1", "C2"):
        assert client.get(f"/api/proceedings/{code}/chats/{body['chats'][0]['label']}").status_code == 404
    assert [c["status"] for c in run_import(client, proceeding="")["chats"]] == ["replayed", "replayed"]


def test_report_with_missing_columns_and_unlisted_files(client, export):
    # No BOM, other column names, no path column, and no row for one transcript.
    write_report(export, headers=["Subject", "Error"], bom=False,
                 rows=[["Chat with Alex Doe", ""], ["Chat with Jamie Roe", "Failed to download item"]])
    body = run_import(client)
    assert body["export"]["columns_missing"] == ["thread_id", "participants", "custodian", "date"]
    assert [g["conversation_name"] for g in body["gaps"]] == ["Chat with Jamie Roe"]
    assert [c["in_report"] for c in body["chats"]] == [False, False]
    facts = source_for(body["chats"][0]["label"]).stats["purview"]
    # With no row to go by, the custodian is the mailbox folder the file sits in.
    assert facts["custodian"] == MAILBOX and facts["thread_id"] == "" and facts["report_row"] is None


def test_report_rows_match_files_by_path_then_unique_name(tmp_path):
    reports = write_report(tmp_path, headers=["Conversation name", "Export native path", "Item status"], rows=[
        ["One", "Items.1.001.X_files\\Exchange\\a@example.test\\TeamsMessagesData\\Chat.html", "Success"],
        ["Two", "Items.1.001.X_files\\Exchange\\b@example.test\\TeamsMessagesData\\Chat.html", "Success"],
        ["Three", "Only name.html", "Success"],
    ])
    manifest = pm.read_manifest(pm.manifest_files(reports), imports.open_regular)
    row = manifest.row_for("Items.1.001.X_files/Exchange/b@example.test/TeamsMessagesData/Chat.html")
    assert row.facts["conversation_name"] == "Two" and row.number == 3
    assert manifest.row_for("Items.1.001.X_files/Exchange/c@example.test/TeamsMessagesData/Chat.html") is None
    assert manifest.row_for("Items.1.001.X_files/Exchange/c@example.test/Only name.html").facts[
        "conversation_name"] == "Three"
    assert manifest.gaps() == [] and manifest.files[0]["rows"] == 3


def test_unique_name_must_not_override_a_conflicting_mailbox_path(tmp_path):
    reports = write_report(tmp_path, headers=["Subject", "Export native path", "Filename"], rows=[
        ["A", "Exchange/a@example.test/Chat.html", "Chat.html"],
        ["B", "Exchange/b@example.test/Other.html", ""],
    ])
    manifest = pm.read_manifest(pm.manifest_files(reports), imports.open_regular)
    assert manifest.row_for("Exchange/a@example.test/Other.html") is None
    assert manifest.row_for("Exchange/a@example.test/Chat.html").number == 2
    assert manifest.row_for("Exchange/b@example.test/Chat.html") is None


def test_multiline_cells_count_as_one_spreadsheet_row_and_utf16_is_read(tmp_path):
    text = 'Subject,File Name,Item Status\r\n"첫 번째\r\n대화",Chat.html,Success\r\n다음,Next.html,Success\r\n'
    for encoding in ("utf-8-sig", "utf-16"):
        path = tmp_path / "Items_0_layout.csv"
        path.write_bytes(text.encode(encoding))
        report = pm.read_manifest([path], imports.open_regular)
        assert report.row_for("Chat.html").number == 2
        assert report.row_for("Next.html").number == 3
        assert report.rows[0].facts["conversation_name"] == "첫 번째\r\n대화"


@pytest.mark.parametrize("data", [
    b'Subject,File name\n"A,Chat.html\nB,Another.html\n',
    b"File Name,filename\na.html,b.html\n",
    b"File Name,Item Status\nOne.html,Success,Failed\n",
    b"File Name,Item Status\nOne.html,\x00Success\n",
])
def test_no_silent_manifest_overwrites_or_partial_imports(data, tmp_path):
    path = tmp_path / "Items_0_test.csv"
    path.write_bytes(data)
    with pytest.raises(pm.ManifestError):
        pm.read_manifest([path], imports.open_regular)


def test_filename_only_row_cannot_identify_two_mailboxes_on_separate_import_pages(client, export):
    other = export / ITEMS / "Exchange" / "another@example.test" / "TeamsMessagesData"
    other.mkdir(parents=True)
    name = "Chat with Alex Doe.html"
    (other / name).write_bytes(S.TEAMS_TRANSCRIPT.replace("Alex Doe", "Lake").encode())
    write_report(export, headers=["File name", "Custodian", "ThreadId"], rows=[[name, "Ambiguous", "123"]])
    chats = [chat for offset in range(4) for chat in run_import(client, offset=offset, limit=1)["chats"]
             if chat["name"] == name]
    assert {c["custodian"] for c in chats} == {MAILBOX, "another@example.test"}
    assert all(not c["in_report"] and not c["thread_id"] for c in chats)

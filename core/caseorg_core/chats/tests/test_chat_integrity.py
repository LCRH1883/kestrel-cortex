"""Synthetic regression cases for the handoff between viewing and citing chats."""
import io
import zipfile

import pytest

from ..compare_models import ChatComparison, ChatComparisonRow
from ..services import imports, media_files, sources
from ...documents.models import Acquisition
from . import media_samples as media
from . import samples
from .test_api import chat_base, client, import_root, process, source_for, user
from .test_compare_api import get
from .test_compare_pdf import BASE, pdf_text, save
from .test_excerpts import keep
from .test_purview import TEAMS_DIR, export, run_import
from .test_translation_columns import NAME, TRANS, bring
from .test_timeline import CHAT_A, _chat, tl


def test_slice_excludes_intervening_time_and_detects_changed_clock(client):
    label = _chat(client, CHAT_A.replace("10:05", "14:00", 1), "chat.txt")
    args = (client, [label], "2024-10-13T10:00:00Z", "2024-10-13T10:06:00Z")
    assert keep(*args).status_code == 400
    assert keep(*args, readings=[[1, 1, 60]]).status_code == 409


def test_original_follows_reading(client):
    label = media.import_zip(client, media.make_zip({"B.txt": ("Recording header\n" + media.CHAT + media.CHAT).encode()}))
    url = chat_base(label)
    initial = client.get(url).json()
    client.patch(url + "/settings", {"member_name": "B.txt"}, format="json")
    process(source_for(label))
    assert client.get(url, {"gen": 1}).json()["message_count"] == initial["message_count"]
    assert client.get(url).json()["message_count"] == initial["message_count"] * 2
    assert client.get(url + "/original", {"gen": 1}).json()["member_name"] == media.CHAT_NAME
    assert client.get(url + "/original").json()["member_name"] == "B.txt"


def test_media_difference_in_reports(client):
    a, b = [media.import_zip(client, media.make_zip({media.PHOTO: media.jpeg(i)})) for i in (10, 71)]
    media.index(a)
    media.index(b)
    assert get(client, a, b).json()["summary"]["counts"]["media_differs"] == 1
    assert b"Attachment differs" in get(client, a, b, report="csv").content
    cid = save(client, a, b).json()["id"]
    report = pdf_text(client.get(f"{BASE.format('C1')}/{cid}/report-pdf"))
    assert "Attachment differs" in report and "Every row is identical" not in report
    # Build a separate pre-snapshot comparison with the same attachment row.
    current = ChatComparison.objects.get(pk=cid)
    row = current.rows.get(status="media_differs")
    legacy = ChatComparison.objects.create(
        proceeding=current.proceeding, source_a=current.source_a, source_b=current.source_b,
        run_a=current.run_a, run_b=current.run_b, engine_version=current.engine_version, sides=current.sides,
        offset_seconds=0, tolerance_seconds=0, offset_from="given", row_count=1,
        summary={"counts": {"identical": 1}, "runs": []})
    ChatComparisonRow.objects.create(
        comparison=legacy, position=0, status="identical", a_seq=row.a_seq, b_seq=row.b_seq,
        a_raw_sha256=row.a_raw_sha256, b_raw_sha256=row.b_raw_sha256)
    detail = client.get(f"{BASE.format('C1')}/{legacy.id}").json()
    assert detail["summary"]["counts"]["media_differs"] == 1


def test_duplicate_transcripts_are_ambiguous(tmp_path):
    archive = tmp_path / "chat.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("_chat.txt", b"first")
        with pytest.warns(UserWarning):
            z.writestr("_chat.txt", b"other")
    with pytest.raises(sources.ChatFileError, match="multiple entries"):
        sources.open_chat_file(archive)


def test_duplicate_paths_are_both_excluded():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("a.jpg", b"first")
        with pytest.warns(UserWarning):
            z.writestr("a.jpg", b"other")
    with zipfile.ZipFile(data) as z:
        ok, skipped = media_files.members(z, "_chat.txt")
    assert not ok and len(skipped) == 2


def test_conflicting_threads_and_translation(client, export):
    folder = export / TEAMS_DIR
    (folder / NAME).write_text(TRANS)
    result = run_import(client)
    assert len(result["chats"]) == 2
    labels = [r["label"] for r in result["chats"]]
    for label in labels:
        process(source_for(label))
    translated = bring(client, labels[0]).json()["file"]
    assert translated["already_stored"]
    assert translated["label"] == next(r["label"] for r in result["kept"] if r["name"] == NAME)
    rows = tl(client, labels).json()["messages"]
    assert rows[1]["conflict"] and not rows[1]["duplicate_of"]
    assert not client.get(chat_base(labels[0])).json()["also_in"]["count"]


def test_long_names(client, import_root):
    folder = import_root / "folder"
    folder.mkdir()
    (folder / "_chat.txt").write_text(samples.WHATSAPP_ANDROID_CA)
    names = ["f" * 200 + t for t in ("1.jpg", "2.jpg")]
    for i, name in enumerate(names):
        (folder / name).write_bytes(media.jpeg(i * 20))
    body = client.post("/api/chats/import-path", {"path": "folder", "proceeding": "C1"}, format="json").json()
    acq = Acquisition.objects.get(evidence_item=source_for(body["label"]).version.evidence_item)
    assert imports.import_companions(acq.id, str(folder), names)["imported"] == 2
    assert imports.import_companions(acq.id, str(folder), names + ["missing.jpg"])["existing"] == 2
    assert source_for(body["label"]).stats["companions"]["failed"] == 1

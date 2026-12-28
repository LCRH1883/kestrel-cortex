"""Tests for the disconnected hearing pack export, verification, leak prevention & offline reader."""

from __future__ import annotations

import importlib.util
import io
import json
import re
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile

import pdfplumber
import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from fpdf import FPDF
from rest_framework.test import APIClient

from caseorg_legal.binders import services
from caseorg_legal.binders.models import Audience, Binder, BinderLeaf, CaseAlias
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import vault
from caseorg_core.documents.models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.drafts.models import WorkingDocument, WorkingRevision
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.review.models import PrivilegeAssessment

PASSWORD = "a-long-test-password-for-export"


def _make_pdf_bytes(page_texts: list[str]) -> bytes:
    """Create a real multi-page PDF in memory with distinct text per page."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=False)
    for text in page_texts:
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        pdf.multi_cell(0, 8, text)
    return bytes(pdf.output())


def _store_blob(data: bytes, media_type: str):
    tmp = vault.receive(io.BytesIO(data))
    blob, _ = vault.commit(tmp, media_type)
    return blob


def _create_evidence(
    *,
    user,
    proceeding: Proceeding,
    label: str,
    title: str,
    page_texts: list[str],
    grant_audience: str = UseGrant.Audience.SHAREABLE,
    grant_status: str = UseGrant.Status.APPROVED,
    with_extraction: bool = True,
) -> tuple[EvidenceItem, DocumentVersion, Acquisition, UseGrant]:
    pdf_bytes = _make_pdf_bytes(page_texts)
    blob = _store_blob(pdf_bytes, "application/pdf")
    item = EvidenceItem.objects.create(label=label, title=title, created_by=user, is_synthetic=True)
    CaseEvidence.objects.create(proceeding=proceeding, evidence_item=item)
    acq = Acquisition.objects.create(
        evidence_item=item,
        blob=blob,
        original_filename=f"{label}.pdf",
        method=Acquisition.Method.DOCUMENT_DISCLOSURE,
        request_id=f"req-{label}-{proceeding.code}",
        created_by=user,
    )
    grant = UseGrant.objects.create(
        acquisition=acq,
        proceeding=proceeding,
        purpose=UseGrant.Purpose.HEARING,
        audience=grant_audience,
        status=grant_status,
        reviewed_by=user,
        reviewed_at=timezone.now(),
    )
    version = DocumentVersion.objects.create(
        evidence_item=item,
        number=1,
        blob=blob,
        original_name=f"{label}.pdf",
        kind=DocumentVersion.Kind.PDF,
        created_by=user,
    )
    if with_extraction:
        run = ExtractionRun.objects.create(
            version=version,
            generation=1,
            profile="test-pdf-v1",
            status=ExtractionRun.Status.READY,
            page_count=len(page_texts),
            finished_at=timezone.now(),
        )
        for idx, text in enumerate(page_texts, start=1):
            SourceBlock.objects.create(
                run=run,
                order=idx,
                page=idx,
                origin=SourceBlock.Origin.EMBEDDED,
                text=text,
                search_text=text.lower(),
                block_type="page",
            )
    return item, version, acq, grant


@pytest.fixture
def export_env(db, settings, tmp_path):
    settings.VAULT_DIR = tmp_path / "vault"
    settings.VAULT_DIR.mkdir(parents=True, exist_ok=True)
    User = get_user_model()
    user = User.objects.create_user(username="export_tester", password=PASSWORD)
    client = APIClient()
    assert client.login(username="export_tester", password=PASSWORD)

    proc = Proceeding.objects.create(
        code="EXP1",
        title="Alpha v. Beta",
        court="Supreme Court of British Columbia",
        court_file_number="S-260101",
        is_synthetic=True,
    )

    # Shareable evidence included in binder (pages 1 and 2, only page 1 placed in edition)
    ev_clean, v_clean, acq_clean, grant_clean = _create_evidence(
        user=user,
        proceeding=proc,
        label="EV-9001",
        title="Contract Agreement",
        page_texts=[
            "ALPHA_CONTRACT_CLAUSE_ONE delivery schedule confirmed on March 14.",
            "UNPLACED_PAGE_TWO_SECRET_TERM should not appear in FTS5 when only page 1 is placed.",
        ],
        grant_audience=UseGrant.Audience.SHAREABLE,
    )

    # Non-included withheld/privileged evidence in the same proceeding
    ev_withheld, v_withheld, acq_withheld, grant_withheld = _create_evidence(
        user=user,
        proceeding=proc,
        label="EV-9999",
        title="Solicitor Strategy Memo WITHHELD_TITLE_TOKEN",
        page_texts=["WITHHELD_PRIVILEGED_BODY_TOKEN strictly confidential counsel advice."],
        grant_audience=UseGrant.Audience.PRIVATE,
    )
    PrivilegeAssessment.objects.create(
        item=ev_withheld,
        proceeding=proc,
        state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT],
        private_rationale="PRIVILEGED_RATIONALE_TOKEN",
        reviewer=user,
        reviewed_at=timezone.now(),
    )

    # Case alias with a private alias note
    CaseAlias.objects.create(
        proceeding=proc,
        evidence_item=ev_clean,
        label="EXP1-D001",
        namespace="D",
        issuer="Plaintiff",
        notes="PRIVATE_ALIAS_NOTE_TOKEN",
    )

    # Private working draft in the same proceeding
    draft_blob = _store_blob(b"PRIVATE_DRAFT_SECRET_TOKEN internal litigation strategy.", "text/markdown")
    draft_doc = WorkingDocument.objects.create(
        proceeding=proc,
        kind=WorkingDocument.Kind.DRAFT,
        format=WorkingDocument.Format.MARKDOWN,
        title="PRIVATE_DRAFT_TITLE_TOKEN",
        created_by=user,
    )
    rev = WorkingRevision.objects.create(
        document=draft_doc,
        number=1,
        blob=draft_blob,
        text="PRIVATE_DRAFT_SECRET_TOKEN internal litigation strategy.",
        created_by=user,
    )
    draft_doc.head = rev
    draft_doc.save(update_fields=["head"])

    return {
        "user": user,
        "client": client,
        "proc": proc,
        "ev_clean": ev_clean,
        "v_clean": v_clean,
        "grant_clean": grant_clean,
        "ev_withheld": ev_withheld,
        "v_withheld": v_withheld,
        "grant_withheld": grant_withheld,
    }


def _export_url(code: str, edition_id: int) -> str:
    return f"/api/proceedings/{code}/binder-editions/{edition_id}/export"


# ------------------------------------------------------------------ draft rejection


def test_export_draft_edition_returns_400(export_env):
    proc = export_env["proc"]
    user = export_env["user"]
    binder = Binder.objects.create(proceeding=proc, title="Hearing Binder", audience=Audience.PRIVATE, created_by=user)
    edition = services.new_edition(binder)
    services.add_leaves(
        edition,
        volume=1,
        tab="1",
        leaf_start=1,
        version=export_env["v_clean"],
        page_start=1,
        printed_label="1",
        proceeding=proc,
    )

    resp = export_env["client"].post(_export_url(proc.code, edition.id), {"audience": "private"}, format="json")
    assert resp.status_code == 400
    assert "frozen" in resp.json()["detail"].lower()


# ------------------------------------------------------------------ private pack & verify_pack.py


def test_export_private_pack_integrity_and_tamper_detection(export_env, tmp_path):
    proc = export_env["proc"]
    user = export_env["user"]
    binder = Binder.objects.create(
        proceeding=proc,
        title="Trial Binder",
        hearing="Summary Trial",
        purpose="PRIVATE_BINDER_PURPOSE_NOTE",
        audience=Audience.PRIVATE,
        created_by=user,
    )
    edition = services.new_edition(binder)
    services.add_leaves(
        edition,
        volume=1,
        tab="A",
        leaf_start=10,
        version=export_env["v_clean"],
        page_start=1,
        printed_label="10",
        note="PRIVATE_LEAF_NOTE_CHECK cross-examine witness on clause one",
        proceeding=proc,
    )
    edition = services.freeze(edition, user)

    resp = export_env["client"].post(_export_url(proc.code, edition.id), {}, format="json")
    assert resp.status_code == 200
    assert resp["Content-Type"] == "application/zip"
    assert "hearing-pack-EXP1-ed1-private.zip" in resp["Content-Disposition"]
    assert len(resp["X-Pack-Manifest-Sha256"]) == 64

    pack_dir = tmp_path / "private_pack"
    pack_dir.mkdir()
    with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
        zf.extractall(pack_dir)

    # Required files exist
    for rel in [
        "manifest.json",
        "verify_pack.py",
        "open_reader.py",
        "reader/index.html",
        "index.json",
        "search.sqlite",
        "reverse_index.html",
        "reverse_index.pdf",
        "documents/EV-9001-v1.pdf",
    ]:
        assert (pack_dir / rel).is_file(), f"Missing {rel}"

    # verify_pack.py exits 0 on intact pack
    res_ok = subprocess.run([sys.executable, str(pack_dir / "verify_pack.py")], capture_output=True, text=True)
    assert res_ok.returncode == 0, res_ok.stderr

    # Private pack includes private note and private stamp
    idx = json.loads((pack_dir / "index.json").read_text(encoding="utf-8"))
    assert idx["audience"] == "private"
    assert idx["leaves"][0]["note"] == "PRIVATE_LEAF_NOTE_CHECK cross-examine witness on clause one"
    assert "PRIVATE — DO NOT DISTRIBUTE" in (pack_dir / "reverse_index.html").read_text(encoding="utf-8")

    # search.sqlite FTS5 finds included page text & private leaf note, zero hits for non-included item/page
    conn = sqlite3.connect(str(pack_dir / "search.sqlite"))
    try:
        hit_clause = conn.execute(
            "SELECT label, page, leaf FROM pages_fts WHERE pages_fts MATCH 'ALPHA_CONTRACT_CLAUSE_ONE'"
        ).fetchall()
        assert hit_clause == [("EV-9001", "1", "10")]

        hit_note = conn.execute(
            "SELECT label, leaf FROM pages_fts WHERE pages_fts MATCH 'PRIVATE_LEAF_NOTE_CHECK'"
        ).fetchall()
        assert hit_note == [("EV-9001", "10")]

        hit_unplaced_page = conn.execute(
            "SELECT * FROM pages_fts WHERE pages_fts MATCH 'UNPLACED_PAGE_TWO_SECRET_TERM'"
        ).fetchall()
        assert hit_unplaced_page == []

        hit_withheld = conn.execute(
            "SELECT * FROM pages_fts WHERE pages_fts MATCH 'WITHHELD_PRIVILEGED_BODY_TOKEN'"
        ).fetchall()
        assert hit_withheld == []
    finally:
        conn.close()

    # Tampering a file causes verify_pack.py to exit 1
    (pack_dir / "index.json").write_text('{"tampered": true}\n', encoding="utf-8")
    res_bad = subprocess.run([sys.executable, str(pack_dir / "verify_pack.py")], capture_output=True, text=True)
    assert res_bad.returncode == 1
    assert "MISMATCH" in res_bad.stderr

    # Extra unexpected file also causes verify_pack.py to exit 1
    with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
        zf.extract("index.json", pack_dir)
    (pack_dir / "rogue.txt").write_text("unexpected", encoding="utf-8")
    res_extra = subprocess.run([sys.executable, str(pack_dir / "verify_pack.py")], capture_output=True, text=True)
    assert res_extra.returncode == 1
    assert "EXTRA FILE" in res_extra.stderr


# ------------------------------------------------------------------ policy enforcement & shareable leak prevention


def test_shareable_export_refuses_privileged_and_revoked_items(export_env):
    proc = export_env["proc"]
    user = export_env["user"]

    # Case A: private binder frozen with a privileged item -> shareable export must be refused (403)
    priv_binder = Binder.objects.create(proceeding=proc, title="Mixed Binder", audience=Audience.PRIVATE, created_by=user)
    ed_priv = services.new_edition(priv_binder)
    services.add_leaves(
        ed_priv,
        volume=1,
        tab="1",
        leaf_start=1,
        version=export_env["v_withheld"],
        page_start=1,
        proceeding=proc,
    )
    ed_priv = services.freeze(ed_priv, user)

    resp = export_env["client"].post(_export_url(proc.code, ed_priv.id), {"audience": "shareable"}, format="json")
    assert resp.status_code == 403
    body = resp.json()
    assert len(body["blocked_items"]) == 1
    assert body["blocked_items"][0]["label"] == "EV-9999"
    assert body["blocked_items"][0]["reason_code"] == "privilege_asserted"

    # Case B: shareable binder frozen cleanly, then grant is revoked after freeze -> BOTH private & shareable refused
    sh_binder = Binder.objects.create(proceeding=proc, title="Court Binder", audience=Audience.SHAREABLE, created_by=user)
    ed_sh = services.new_edition(sh_binder)
    services.add_leaves(
        ed_sh,
        volume=1,
        tab="1",
        leaf_start=1,
        version=export_env["v_clean"],
        page_start=1,
        proceeding=proc,
    )
    ed_sh = services.freeze(ed_sh, user)

    grant = export_env["grant_clean"]
    grant.status = UseGrant.Status.REVOKED
    grant.save(update_fields=["status"])

    for aud in ("shareable", "private"):
        r = export_env["client"].post(_export_url(proc.code, ed_sh.id), {"audience": aud}, format="json")
        assert r.status_code == 403
        assert r.json()["blocked_items"][0]["label"] == "EV-9001"
        assert r.json()["blocked_items"][0]["reason_code"] == "no_grant"


def test_shareable_pack_zero_private_leaks(export_env, tmp_path):
    proc = export_env["proc"]
    user = export_env["user"]

    stale_text = "STALE_EXTRACTION_SECRET"
    SourceBlock.objects.filter(run__version=export_env["v_clean"], page=1).update(
        text=stale_text, search_text=stale_text.lower()
    )

    binder = Binder.objects.create(
        proceeding=proc,
        title="Court Hearing Binder",
        hearing="Main Hearing",
        purpose="SECRET_BINDER_PURPOSE_TOKEN",
        audience=Audience.SHAREABLE,
        created_by=user,
    )
    edition = services.new_edition(binder)
    services.add_leaves(
        edition,
        volume=1,
        tab="2",
        leaf_start=5,
        version=export_env["v_clean"],
        page_start=1,
        printed_label="5",
        note="SECRET_LEAF_NOTE_NEVER_SHARE",
        proceeding=proc,
    )
    services.add_leaves(
        edition,
        volume=1,
        tab="2",
        leaf_start=6,
        kind=BinderLeaf.Kind.INSERT,
        note="SECRET_INSERT_NOTE_NEVER_SHARE",
        proceeding=proc,
    )
    edition = services.freeze(edition, user)

    resp = export_env["client"].post(_export_url(proc.code, edition.id), {"audience": "shareable"}, format="json")
    assert resp.status_code == 200
    assert "hearing-pack-EXP1-ed1-shareable.zip" in resp["Content-Disposition"]

    pack_dir = tmp_path / "shareable_pack"
    pack_dir.mkdir()
    with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
        zf.extractall(pack_dir)

    # Integrity check passes
    res_ok = subprocess.run([sys.executable, str(pack_dir / "verify_pack.py")], capture_output=True, text=True)
    assert res_ok.returncode == 0, res_ok.stderr

    # Verify stamp
    rev_html = (pack_dir / "reverse_index.html").read_text(encoding="utf-8")
    assert "SHAREABLE COURT EDITION" in rev_html
    assert "PRIVATE — DO NOT DISTRIBUTE" not in rev_html

    # Extract text from reverse_index.pdf as well
    with pdfplumber.open(pack_dir / "reverse_index.pdf") as pdf:
        rev_pdf_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    assert "SHAREABLE COURT EDITION" in rev_pdf_text

    # Forbidden tokens that MUST NOT appear anywhere in any file of a shareable pack
    forbidden_tokens = [
        "SECRET_LEAF_NOTE_NEVER_SHARE",
        "SECRET_INSERT_NOTE_NEVER_SHARE",
        "SECRET_BINDER_PURPOSE_TOKEN",
        "PRIVATE_DRAFT_SECRET_TOKEN",
        "PRIVATE_DRAFT_TITLE_TOKEN",
        "PRIVATE_ALIAS_NOTE_TOKEN",
        "EV-9999",
        "WITHHELD_TITLE_TOKEN",
        "WITHHELD_PRIVILEGED_BODY_TOKEN",
        "PRIVILEGED_RATIONALE_TOKEN",
        "UNPLACED_PAGE_TWO_SECRET_TERM",
        stale_text,
    ]

    inspected_texts = {
        "manifest.json": (pack_dir / "manifest.json").read_text(encoding="utf-8"),
        "index.json": (pack_dir / "index.json").read_text(encoding="utf-8"),
        "reverse_index.html": rev_html,
        "reverse_index.pdf": rev_pdf_text,
        "reader/index.html": (pack_dir / "reader/index.html").read_text(encoding="utf-8"),
    }
    sqlite_raw = (pack_dir / "search.sqlite").read_bytes()
    assert b"ALPHA_CONTRACT_CLAUSE_ONE" in sqlite_raw

    for token in forbidden_tokens:
        for fname, content in inspected_texts.items():
            assert token not in content, f"Leaked {token!r} in {fname}"
        assert token.encode("utf-8") not in sqlite_raw, f"Leaked {token!r} in search.sqlite raw bytes"

    # The shared copy preserves source-page numbering and leaves excluded pages blank.
    shared_pdf = pack_dir / "documents" / "EV-9001-v1.pdf"
    assert list((pack_dir / "documents").iterdir()) == [shared_pdf]
    with pdfplumber.open(shared_pdf) as pdf:
        assert len(pdf.pages) == 2
        assert "ALPHA_CONTRACT_CLAUSE_ONE" in pdf.pages[0].extract_text()
        assert not pdf.pages[1].extract_text()


# ------------------------------------------------------------------ offline reader test


def test_offline_reader_serves_api_search_and_documents_with_zero_external_urls(export_env, tmp_path):
    proc = export_env["proc"]
    user = export_env["user"]

    binder = Binder.objects.create(proceeding=proc, title="Offline Test Binder", audience=Audience.SHAREABLE, created_by=user)
    edition = services.new_edition(binder)
    services.add_leaves(
        edition,
        volume=1,
        tab="3",
        leaf_start=1,
        version=export_env["v_clean"],
        page_start=1,
        printed_label="1",
        proceeding=proc,
    )
    edition = services.freeze(edition, user)

    resp = export_env["client"].post(_export_url(proc.code, edition.id), {"audience": "shareable"}, format="json")
    assert resp.status_code == 200

    pack_dir = tmp_path / "reader_pack"
    pack_dir.mkdir()
    with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
        zf.extractall(pack_dir)

    # Zero external URLs in reader/index.html and reverse_index.html
    reader_html = (pack_dir / "reader" / "index.html").read_text(encoding="utf-8")
    rev_html = (pack_dir / "reverse_index.html").read_text(encoding="utf-8")
    assert not re.search(r"https?://", reader_html), "External URL found in reader/index.html"
    assert not re.search(r"https?://", rev_html), "External URL found in reverse_index.html"

    # Import open_reader.py from the extracted pack and spin up a local server on ephemeral port
    spec = importlib.util.spec_from_file_location("extracted_open_reader", pack_dir / "open_reader.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    server = mod.create_server(pack_dir, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(f"{base}/") as r:
            assert r.status == 200
            assert b"Disconnected Hearing Pack Reader" in r.read()

        with urllib.request.urlopen(f"{base}/api/index") as r:
            assert r.status == 200
            data = json.loads(r.read().decode("utf-8"))
            assert data["edition"]["number"] == 1
            assert data["leaves"][0]["label"] == "EV-9001"

        with urllib.request.urlopen(f"{base}/api/search?q=ALPHA_CONTRACT_CLAUSE_ONE") as r:
            assert r.status == 200
            sdata = json.loads(r.read().decode("utf-8"))
            assert len(sdata["results"]) == 1
            assert sdata["results"][0]["label"] == "EV-9001"
            assert sdata["results"][0]["page"] == 1

        with urllib.request.urlopen(f"{base}/api/reverse-index") as r:
            assert r.status == 200
            assert b"SHAREABLE COURT EDITION" in r.read()

        with urllib.request.urlopen(f"{base}/documents/EV-9001-v1.pdf") as r:
            assert r.status == 200
            assert r.headers["Content-Type"] == "application/pdf"
            assert r.read().startswith(b"%PDF")

        # Range request support
        req = urllib.request.Request(f"{base}/documents/EV-9001-v1.pdf", headers={"Range": "bytes=0-3"})
        with urllib.request.urlopen(req) as r:
            assert r.status == 206
            assert r.read() == b"%PDF"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# ------------------------------------------------------------------ analysis exports in the hearing pack


def _frozen_edition(env, audience=Audience.SHAREABLE, title="Analysis Pack Binder"):
    binder = Binder.objects.create(proceeding=env["proc"], title=title, audience=audience, created_by=env["user"])
    edition = services.new_edition(binder)
    services.add_leaves(edition, volume=1, tab="A", leaf_start=1, version=env["v_clean"], page_start=1,
                        printed_label="1", proceeding=env["proc"])
    return services.freeze(edition, env["user"])


def _snapshot(env, *, kind="chronology", audience="shareable", edition=None, status="ready", proceeding=None,
              source_label="EV-9001"):
    from caseorg_legal.analysis import test_export_render as fx
    from caseorg_legal.analysis.models import GraphSnapshot, GraphSnapshotFile
    from caseorg_legal.analysis.services import export_render
    from caseorg_legal.analysis.services.common import next_local_id

    proc = proceeding or env["proc"]
    data = fx.BUILDERS[kind](audience)
    data["proceeding"] = {"code": proc.code, "title": proc.title}
    for src in data["sources"]:
        src["evidence_label"], src["version"] = source_label, 1
    existing = list(GraphSnapshot.objects.filter(proceeding=proc).values_list("local_id", flat=True))
    snap = GraphSnapshot.objects.create(
        proceeding=proc, local_id=next_local_id(existing, "EX", proceeding=proc), title=data["title"], kind=kind,
        audience=audience, binder_edition=edition, status=status, data=data, created_by=env["user"],
        frozen_at=timezone.now(), data_sha256="0" * 64, manifest_sha256="1" * 64,
    )
    if status == "ready":
        import hashlib

        for name, media, content in export_render.render(data):
            GraphSnapshotFile.objects.create(snapshot=snap, name=name, media_type=media, content=content,
                                             sha256=hashlib.sha256(content).hexdigest(), size=len(content))
    return snap


def _post_pack(env, edition, audience, refs):
    return env["client"].post(_export_url(env["proc"].code, edition.id),
                              {"audience": audience, "analysis_snapshots": refs}, format="json")


def test_pack_carries_analysis_exports_and_verifies(export_env, tmp_path):
    edition = _frozen_edition(export_env)
    ex_priv = _snapshot(export_env, kind="chronology", audience="private", edition=edition)
    ex_share = _snapshot(export_env, kind="relationship", audience="shareable")

    resp = _post_pack(export_env, edition, "private", [ex_priv.id, ex_share.local_id])
    assert resp.status_code == 200, resp.content[:300]
    pack_dir = tmp_path / "analysis_pack"
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        zf.extractall(pack_dir)

    ok = subprocess.run([sys.executable, str(pack_dir / "verify_pack.py")], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    for rel in ("analysis/EX1/chronology.pdf", "analysis/EX1/chronology.html", "analysis/EX1/snapshot.json",
                "analysis/EX2/relationship.pdf", "analysis/EX2/diagram-1.svg", "analysis/EX2/diagram-2.svg"):
        assert (pack_dir / rel).is_file(), rel
    assert not (pack_dir / "analysis/EX1/export.zip").exists()

    manifest = json.loads((pack_dir / "manifest.json").read_text())
    assert manifest["analysis_exports"] == ["EX1", "EX2"]
    assert "analysis/EX2/diagram-1.svg" in manifest["files"]
    idx = json.loads((pack_dir / "index.json").read_text())
    assert [a["local_id"] for a in idx["analysis"]] == ["EX1", "EX2"]
    assert idx["analysis"][0]["main"] == "analysis/EX1/chronology.pdf"
    assert idx["analysis"][0]["binder_edition"] == "Trial binder, edition 1"
    reader = (pack_dir / "reader/index.html").read_text()
    assert 'id="tab-analysis"' in reader and 'target="pdf-frame"' in reader
    assert not re.search(r"https?://", reader)

    conn = sqlite3.connect(str(pack_dir / "search.sqlite"))
    try:
        hits = conn.execute("SELECT label, title FROM pages_fts WHERE pages_fts MATCH 'TKN021'").fetchall()
        assert [h[0] for h in hits] == ["EX1"] and "row 2" in hits[0][1]
        assert conn.execute("SELECT label FROM pages_fts WHERE pages_fts MATCH 'TKN060'").fetchall()[0][0] == "EX2"
        assert conn.execute("SELECT label FROM pages_fts WHERE pages_fts MATCH 'ALPHA_CONTRACT_CLAUSE_ONE'").fetchall()
    finally:
        conn.close()

    # the offline reader serves the analysis files (and nothing outside the folder)
    spec = importlib.util.spec_from_file_location("analysis_pack_reader", pack_dir / "open_reader.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    server = mod.create_server(pack_dir, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/analysis/EX1/chronology.pdf") as r:
            assert r.headers["Content-Type"] == "application/pdf" and r.read().startswith(b"%PDF")
        with urllib.request.urlopen(f"{base}/analysis/EX2/diagram-1.svg") as r:
            assert r.headers["Content-Type"] == "image/svg+xml"
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{base}/analysis/..%2Fmanifest.json")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_shareable_pack_refuses_private_analysis_and_has_no_leaks(export_env, tmp_path):
    from caseorg_legal.analysis import test_export_render as fx

    edition = _frozen_edition(export_env)
    ex_priv = _snapshot(export_env, kind="matrix", audience="private")
    resp = _post_pack(export_env, edition, "shareable", [ex_priv.local_id])
    assert resp.status_code == 400
    assert "private work product" in resp.json()["detail"]

    ex_share = _snapshot(export_env, kind="proof", audience="shareable", edition=edition)
    resp = _post_pack(export_env, edition, "shareable", [ex_share.local_id])
    assert resp.status_code == 200
    pack_dir = tmp_path / "shareable_analysis"
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        zf.extractall(pack_dir)
    ok = subprocess.run([sys.executable, str(pack_dir / "verify_pack.py")], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    for path in pack_dir.rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            for marker in (fx.EXCLUDED_MARKER, fx.PRIVATE_ONLY_MARKER, "WITHHELD_PRIVILEGED_BODY_TOKEN"):
                assert marker.encode() not in raw, (marker, path)
    frozen_pdf = bytes(ex_share.files.get(name="proof.pdf").content)
    with pdfplumber.open(io.BytesIO(frozen_pdf)) as pdf:
        assert all("SHAREABLE COURT EDITION" in (p.extract_text() or "") for p in pdf.pages)
        page_count = len(pdf.pages)
    with pdfplumber.open(pack_dir / f"analysis/{ex_share.local_id}/proof.pdf") as pdf:
        assert len(pdf.pages) == page_count
        assert all(len(p.images) == 1 and not p.extract_text() for p in pdf.pages)


def test_pack_refuses_unknown_foreign_unready_and_other_edition_exports(export_env):
    edition = _frozen_edition(export_env)
    other_ed = _frozen_edition(export_env, title="Other Binder")
    foreign_proc = Proceeding.objects.create(code="EXP2", title="Other case", is_synthetic=True)
    foreign = _snapshot(export_env, proceeding=foreign_proc)
    queued = _snapshot(export_env, status="queued")
    other = _snapshot(export_env, edition=other_ed)

    for refs, needle in (([foreign.id], "not found"), (["EX99"], "not found"), (["bogus"], "not found"),
                         ([queued.local_id], "not ready"), ([other.local_id], "another binder edition"),
                         ("EX1", "must be a list")):
        r = _post_pack(export_env, edition, "private", refs)
        assert r.status_code == 400, refs
        assert needle in r.json()["detail"], (refs, r.json())


def test_pack_rechecks_sources_cited_by_analysis_exports(export_env):
    edition = _frozen_edition(export_env)
    snap = _snapshot(export_env, audience="shareable", source_label="EV-9999")
    r = _post_pack(export_env, edition, "shareable", [snap.local_id])
    assert r.status_code == 403
    blocked = r.json()["blocked_items"]
    assert blocked and all(b["label"] == "EV-9999" and b["analysis_export"] == snap.local_id for b in blocked)


def test_pack_without_analysis_lists_none(export_env, tmp_path):
    edition = _frozen_edition(export_env)
    resp = export_env["client"].post(_export_url(export_env["proc"].code, edition.id), {"audience": "shareable"},
                                     format="json")
    assert resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        idx = json.loads(zf.read("index.json"))
        manifest = json.loads(zf.read("manifest.json"))
        assert not any(n.startswith("analysis/") for n in zf.namelist())
    assert idx["analysis"] == [] and "analysis_exports" not in manifest


def test_frozen_shareable_pack_refuses_pdf_with_hidden_text(export_env, monkeypatch):
    from caseorg_legal.binders import export

    proc, user = export_env["proc"], export_env["user"]
    binder = Binder.objects.create(proceeding=proc, title="Synthetic binder", created_by=user,
                                   audience=Audience.SHAREABLE)
    edition = services.new_edition(binder)
    services.add_leaves(edition, volume=1, tab="2", leaf_start=1, version=export_env["v_clean"],
                        page_start=1, proceeding=proc)
    edition = services.freeze(edition, user)
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=12)
    doc.text_mode = 3
    doc.cell(0, 8, "Synthetic hidden text")
    monkeypatch.setattr(export, "_display_pdf_bytes", lambda *args, **kwargs: (bytes(doc.output()), True, False))

    private = export.build_hearing_pack(edition, user, audience=Audience.PRIVATE)
    assert private.content
    with pytest.raises(export.ExportValidationError, match="invisible text"):
        export.build_hearing_pack(edition, user, audience=Audience.SHAREABLE)

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts import seed as drafts_seed
from caseorg_core.drafts import services
from caseorg_core.drafts.models import ImmutableRevision, WorkingDocument, WorkingRevision
from caseorg_core.drafts.testing import block, client_for, revoke, seed_evidence, setup_proceedings

SENTENCE = "The approval request is still pending."


@pytest.fixture
def user(db, monkeypatch):
    u = setup_proceedings(monkeypatch)
    seed_evidence(u)
    return u


@pytest.fixture
def client(user):
    return client_for(user)


@pytest.fixture
def anchor(user):
    return services.ensure_block_anchor(block=block("EV-0042", 5), quote=SENTENCE, user=user)


def from_source(client, code="C1", **body):
    body.setdefault("format", "markdown")
    return client.post(f"/api/proceedings/{code}/drafts/from-source", body, format="json")


def save(client, draft_id, content, parent, key, code="C1", **extra):
    return client.put(
        f"/api/proceedings/{code}/drafts/{draft_id}/content",
        {"content": content, "parent_revision": parent, "idempotency_key": key, **extra},
        format="json",
    )


# ------------------------------------------------------------------ create


def test_note_from_anchor_has_heading_quote_citation_and_backlink(client, anchor, isolated_vault):
    resp = from_source(client, anchor_ids=[anchor.id])
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["url"] == f"/c/C1/drafts/{body['id']}"
    assert body["privacy"] == "private" and body["origin"] == "from_source"
    content = body["content"]
    assert "## EV-0042 · Email re renovation approval, May 3, 2024 · PDF p. 5" in content
    assert f"> {SENTENCE}" in content
    assert "— EV-0042 v1, PDF p. 5" in content
    [link] = body["links"]
    assert link["status"] == "source-linked"
    assert link["original_quote"] == SENTENCE and link["anchor_id"] == anchor.id
    assert link["open_url"] == f"/c/C1/read/EV-0042?v=1&page=5&anchor={anchor.id}"

    # The exact bytes are in the vault.
    rev = WorkingRevision.objects.get(document_id=body["id"], number=1)
    assert rev.blob.path.read_bytes() == content.encode("utf-8")


def test_from_source_rejects_sources_not_visible_here(client, user):
    minutes = block("EV-0901", 1, proceeding="C3")  # C3 only
    restricted = services.ensure_block_anchor(block=minutes, quote=minutes.text.splitlines()[0], user=user)
    assert from_source(client, "C1", anchor_ids=[restricted.id]).status_code == 404
    assert from_source(client, "C1", label="EV-0901", version=1, whole=True).status_code == 404
    assert from_source(client, "C3", anchor_ids=[restricted.id]).status_code == 201
    assert from_source(client, "C1", anchor_ids=[999999]).status_code == 404
    assert WorkingDocument.objects.filter(proceeding__code="C1").count() == 0


def test_whole_document_and_selected_pages(client):
    whole = from_source(client, sources=[{"label": "EV-0042", "version": 1, "whole": True}], title="Whole email")
    assert whole.status_code == 201
    body = whole.json()
    assert body["title"] == "Whole email"
    assert [l["page_start"] for l in body["links"]] == [1, 2, 3, 4, 5]
    assert all(l["anchor_id"] is None and l["status"] == "source-linked" for l in body["links"])

    pages = from_source(client, label="EV-0042", version=1, pages=[2, 4], include_headings=False).json()
    assert [l["page_start"] for l in pages["links"]] == [2, 4]
    assert "## " not in pages["content"], "headings switched off"
    assert "— EV-0042 v1, PDF p. 4" in pages["content"], "citation line always kept"
    assert pages["links"][0]["section_ref"].startswith("lines ")

    assert from_source(client, label="EV-0042", version=1, pages=[9]).status_code == 404


def test_docx_from_source_is_a_real_word_file_with_backlinks(client, anchor, isolated_vault):
    import io

    import docx

    resp = from_source(client, anchor_ids=[anchor.id], format="docx")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["format"] == "docx" and body["title"].startswith("Draft from EV-0042")
    assert SENTENCE in body["content"]
    [link] = body["links"]
    assert link["status"] == "source-linked" and link["original_quote"] == SENTENCE
    data = b"".join(client.get(body["file_url"]).streaming_content)
    document = docx.Document(io.BytesIO(data))
    styles = [(p.style.name, p.text) for p in document.paragraphs]
    assert ("Quote", SENTENCE) in styles
    assert any(s == "Heading 2" and "EV-0042" in t and "PDF p. 5" in t for s, t in styles)
    assert any("— EV-0042 v1, PDF p. 5" in t for _, t in styles)


def test_blank_note(client):
    resp = client.post("/api/proceedings/C1/drafts", {"title": "Hearing prep", "format": "markdown"}, format="json")
    assert resp.status_code == 201
    body = resp.json()
    assert body["origin"] == "blank" and body["revision"]["number"] == 1 and body["content"] == ""
    listed = client.get("/api/proceedings/C1/drafts").json()
    assert [d["title"] for d in listed] == ["Hearing prep"]
    assert client.get("/api/proceedings/C2/drafts").json() == []


# ------------------------------------------------------------------ save


def test_save_advances_head_and_replay_returns_same_revision(client, anchor):
    doc = from_source(client, anchor_ids=[anchor.id]).json()
    text = doc["content"] + "\n그리고 my own analysis.\r\n"
    first = save(client, doc["id"], text, 1, "save-key-0001", title="Renamed")
    assert first.status_code == 200, first.content
    assert first.json()["revision"]["number"] == 2 and first.json()["head_revision"] == 2
    assert first.json()["title"] == "Renamed"
    again = save(client, doc["id"], text, 1, "save-key-0001")
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert again.json()["revision"]["number"] == 2
    assert WorkingRevision.objects.filter(document_id=doc["id"]).count() == 2

    # Download returns the exact saved bytes.
    dl = client.get(f"/api/proceedings/C1/drafts/{doc['id']}/revisions/2/download")
    assert dl.status_code == 200
    assert b"".join(dl.streaming_content) == text.encode("utf-8")
    assert "attachment" in dl["Content-Disposition"]


def test_stale_parent_conflict_keeps_submitted_text(client, anchor):
    doc = from_source(client, anchor_ids=[anchor.id]).json()
    assert save(client, doc["id"], "edited elsewhere", 1, "save-key-a001").status_code == 200
    stale = save(client, doc["id"], "my offline edit", 1, "save-key-b001")
    assert stale.status_code == 409
    body = stale.json()
    assert body["head_revision"] == 2 and body["saved_revision"] == 3
    # Head is unchanged; my text is recoverable as revision 3.
    head = client.get(f"/api/proceedings/C1/drafts/{doc['id']}").json()
    assert head["revision"]["number"] == 2 and head["content"] == "edited elsewhere"
    assert [c["number"] for c in head["conflicts"]] == [3]
    mine = client.get(f"/api/proceedings/C1/drafts/{doc['id']}/revisions/3").json()
    assert mine["content"] == "my offline edit" and mine["revision"]["conflict_of"] == 2
    assert mine["revision"]["is_head"] is False
    # A retry of the conflicting save reports the same conflict, without another copy.
    assert save(client, doc["id"], "my offline edit", 1, "save-key-b001").json()["saved_revision"] == 3
    # Keep mine as a separate note.
    copy = client.post(f"/api/proceedings/C1/drafts/{doc['id']}/revisions/3/copy", {}, format="json")
    assert copy.status_code == 201 and copy.json()["content"] == "my offline edit"
    assert copy.json()["links"][0]["label"] == "EV-0042", "backlinks travel with the copy"


def test_edited_quote_is_flagged(client, anchor):
    doc = from_source(client, anchor_ids=[anchor.id]).json()
    # Re-wrapping the quote is not an edit.
    rewrapped = doc["content"].replace("still pending.", "still\n> pending.")
    assert save(client, doc["id"], rewrapped, 1, "save-key-c001").json()["links"][0]["status"] == "source-linked"
    edited = doc["content"].replace("still pending", "pending")
    resp = save(client, doc["id"], edited, 2, "save-key-c002").json()
    assert resp["links"][0]["status"] == "source-linked, edited"
    assert resp["links"][0]["original_quote"] == SENTENCE


def test_revisions_are_immutable(client, anchor):
    doc = from_source(client, anchor_ids=[anchor.id]).json()
    rev = WorkingRevision.objects.get(document_id=doc["id"], number=1)
    rev.text = "tampered"
    with pytest.raises(ImmutableRevision):
        rev.save()


def test_bad_save_requests_create_nothing(client, anchor):
    doc = from_source(client, anchor_ids=[anchor.id]).json()
    assert save(client, doc["id"], "x", 1, "short").status_code == 400
    assert client.put(f"/api/proceedings/C1/drafts/{doc['id']}/content", {"content": "x"}, format="json").status_code == 400
    assert WorkingRevision.objects.filter(document_id=doc["id"]).count() == 1


# ------------------------------------------------------------------ scope


def test_draft_ids_do_not_cross_proceedings(client, anchor):
    doc = from_source(client, anchor_ids=[anchor.id]).json()
    base = f"/api/proceedings/C2/drafts/{doc['id']}"
    for url in (base, f"{base}/revisions", f"{base}/revisions/1", f"{base}/revisions/1/download"):
        assert client.get(url).status_code == 404, url
    assert save(client, doc["id"], "hijack", 1, "save-key-d001", code="C2").status_code == 404
    assert client.post(f"{base}/revisions/1/copy", {}, format="json").status_code == 404
    assert WorkingRevision.objects.filter(document_id=doc["id"]).count() == 1


def test_revoked_source_hides_link_details(client, user, anchor):
    c2_anchor = services.ensure_block_anchor(block=block("EV-0042", 5, proceeding="C2"), quote=SENTENCE, user=user)
    doc = from_source(client, "C2", anchor_ids=[c2_anchor.id]).json()
    assert doc["links"][0]["label"] == "EV-0042"
    revoke("EV-0042", "C2")
    link = client.get(f"/api/proceedings/C2/drafts/{doc['id']}").json()["links"][0]
    assert link["status"] == "source unavailable" and link["available"] is False
    assert "label" not in link and "original_quote" not in link and "open_url" not in link
    # C1's grant is untouched.
    c1 = from_source(client, "C1", anchor_ids=[anchor.id]).json()
    assert c1["links"][0]["status"] == "source-linked"


# ------------------------------------------------------------------ seed


def test_seed_creates_c1_note_once_and_removes_it(user, client):
    lines = drafts_seed.seed(user)
    assert "EV-0042" in lines[0]
    drafts_seed.seed(user)
    docs = WorkingDocument.objects.filter(proceeding__code="C1")
    assert docs.count() == 1
    detail = client.get(f"/api/proceedings/C1/drafts/{docs.get().id}").json()
    assert detail["links"][0]["original_quote"] == SENTENCE
    assert detail["links"][0]["status"] == "source-linked"
    assert drafts_seed.remove_synthetic() == 1
    assert WorkingDocument.objects.count() == 0 and WorkingRevision.objects.count() == 0
    assert Proceeding.objects.filter(code="C1").exists()


def test_whole_source_extraction_skips_docx_section_blocks(user, client):
    from caseorg_core.documents.models import DocumentVersion
    from caseorg_core.extraction.models import ExtractionRun, SourceBlock

    v = DocumentVersion.objects.get(evidence_item__proceeding__code="C1", evidence_item__label="EV-0042", number=1)
    DocumentVersion.objects.filter(pk=v.pk).update(kind=DocumentVersion.Kind.DOCX)
    run = ExtractionRun.objects.filter(version=v, status=ExtractionRun.Status.READY).order_by("-generation").first()
    SourceBlock.objects.create(
        run=run, order=99, page=None, page_hint=1, block_key="p1", block_type="paragraph",
        origin=SourceBlock.Origin.EMBEDDED,
        text="DUPLICATE SECTION BLOCK SHOULD BE SKIPPED",
        search_text="duplicate section block should be skipped",
    )
    resp = from_source(client, label="EV-0042", version=1, whole=True)
    assert resp.status_code == 201, resp.content
    doc = resp.json()
    assert "DUPLICATE SECTION BLOCK SHOULD BE SKIPPED" not in doc["content"]
    assert all(l["page_start"] is not None for l in doc["links"])

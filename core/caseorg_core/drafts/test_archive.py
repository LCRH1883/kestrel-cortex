"""Archive and restore: a reversible way to hide a note from the list. Revisions are never touched."""

import pytest

from caseorg_core.drafts import services
from caseorg_core.drafts.models import DocumentSourceLink, WorkingDocument, WorkingRevision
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


def blank(client, title, code="C1", content=""):
    resp = client.post(
        f"/api/proceedings/{code}/drafts", {"title": title, "format": "markdown", "content": content}, format="json"
    )
    assert resp.status_code == 201, resp.content
    return resp.json()


def listed(client, code="C1", **params):
    return [d["title"] for d in client.get(f"/api/proceedings/{code}/drafts", params).json()]


def revisions_snapshot(doc_id):
    return list(
        WorkingRevision.objects.filter(document_id=doc_id)
        .order_by("number")
        .values_list("id", "number", "blob__sha256", "text", "title")
    )


def test_archive_hides_from_list_and_restore_brings_it_back(client, user):
    keep = blank(client, "Keep me")
    old = blank(client, "Old idea")
    assert old["archived_at"] is None

    resp = client.post(f"/api/proceedings/C1/drafts/{old['id']}/archive")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["archived_at"] is not None and body["id"] == old["id"]
    assert body["revision"]["number"] == 1 and body["content"] == ""

    assert listed(client) == ["Keep me"]
    archived = client.get("/api/proceedings/C1/drafts", {"archived": "1"}).json()
    assert [d["title"] for d in archived] == ["Old idea"] and archived[0]["archived_at"]
    assert client.get("/api/proceedings/C1/drafts").json()[0]["archived_at"] is None

    # Opening an archived note by id still works.
    opened = client.get(f"/api/proceedings/C1/drafts/{old['id']}")
    assert opened.status_code == 200 and opened.json()["archived_at"] == body["archived_at"]
    doc = WorkingDocument.objects.get(pk=old["id"])
    assert doc.archived_by == user

    # Archiving twice keeps the first time.
    again = client.post(f"/api/proceedings/C1/drafts/{old['id']}/archive").json()
    assert again["archived_at"] == body["archived_at"]

    restored = client.post(f"/api/proceedings/C1/drafts/{old['id']}/restore")
    assert restored.status_code == 200 and restored.json()["archived_at"] is None
    assert sorted(listed(client)) == ["Keep me", "Old idea"]
    assert listed(client, archived="1") == []
    assert WorkingDocument.objects.get(pk=old["id"]).archived_by is None
    assert keep["archived_at"] is None


def test_archive_keeps_revisions_links_and_last_saved_time(client, user):
    anchor = services.ensure_block_anchor(block=block("EV-0042", 5), quote=SENTENCE, user=user)
    doc = client.post(
        "/api/proceedings/C1/drafts/from-source", {"anchor_ids": [anchor.id], "format": "markdown"}, format="json"
    ).json()
    saved = client.put(
        f"/api/proceedings/C1/drafts/{doc['id']}/content",
        {"content": doc["content"] + "\nMore.\n", "parent_revision": 1, "idempotency_key": "archive-key-01"},
        format="json",
    )
    assert saved.status_code == 200
    before = revisions_snapshot(doc["id"])
    links_before = DocumentSourceLink.objects.filter(revision__document_id=doc["id"]).count()
    updated_before = WorkingDocument.objects.get(pk=doc["id"]).updated_at

    client.post(f"/api/proceedings/C1/drafts/{doc['id']}/archive")
    client.post(f"/api/proceedings/C1/drafts/{doc['id']}/restore")
    client.post(f"/api/proceedings/C1/drafts/{doc['id']}/archive")

    assert revisions_snapshot(doc["id"]) == before and len(before) == 2
    assert DocumentSourceLink.objects.filter(revision__document_id=doc["id"]).count() == links_before
    after = WorkingDocument.objects.get(pk=doc["id"])
    assert after.updated_at == updated_before, "archiving is not a save"
    assert after.head.number == 2
    revs = client.get(f"/api/proceedings/C1/drafts/{doc['id']}/revisions").json()
    assert [r["number"] for r in revs] == [2, 1]


def test_archive_is_scoped_to_the_proceeding(client):
    doc = blank(client, "C1 only")
    assert client.post(f"/api/proceedings/C2/drafts/{doc['id']}/archive").status_code == 404
    assert client.post(f"/api/proceedings/C1/drafts/999999/archive").status_code == 404
    assert client.get(f"/api/proceedings/C1/drafts/{doc['id']}/archive").status_code == 405
    assert listed(client) == ["C1 only"]


def test_read_only_note_cannot_be_archived(client, user):
    anchor = services.ensure_block_anchor(block=block("EV-0042", 5, proceeding="C2"), quote=SENTENCE, user=user)
    doc = client.post(
        "/api/proceedings/C2/drafts/from-source", {"anchor_ids": [anchor.id], "format": "markdown"}, format="json"
    ).json()
    revoke("EV-0042", "C2")
    resp = client.post(f"/api/proceedings/C2/drafts/{doc['id']}/archive")
    assert resp.status_code == 403
    assert "cannot be archived" in resp.json()["detail"]
    assert WorkingDocument.objects.get(pk=doc["id"]).archived_at is None


def test_archived_note_is_still_found_by_search(client):
    doc = blank(client, "Hearing outline", content="Zanzibar is the venue.")
    client.post(f"/api/proceedings/C1/drafts/{doc['id']}/archive")
    results = client.get("/api/proceedings/C1/search", {"q": "Zanzibar"}).json()["results"]
    assert any(r["kind"] == "draft" for r in results)

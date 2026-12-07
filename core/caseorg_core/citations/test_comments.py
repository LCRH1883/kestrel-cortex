import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import UseGrant
from caseorg_core.drafts.models import DocumentSourceLink, WorkingDocument

from .models import SourceComment
from .testing import make_source

PASSWORD = "a-long-test-password"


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


@pytest.fixture
def c1(user):
    return Proceeding.objects.get(code="C1")


@pytest.fixture
def source(user, c1):
    return make_source(
        user,
        c1,
        "EV-7101",
        [
            ("First page contract clause with delivery date.", "embedded"),
            ("Second page email response confirming delay.", "ocr"),
        ],
    )


def create_anchor(client, code="C1", label="EV-7101", version=1, page=1, start=0, end=26):
    resp = client.post(
        f"/api/proceedings/{code}/anchors",
        {"label": label, "version": version, "page": page, "start": start, "end": end},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    return resp.json()


def comments_url(code="C1", label="EV-7101", version=1):
    return f"/api/proceedings/{code}/evidence/{label}/versions/{version}/comments"


def test_comment_crud_lifecycle(client, source):
    a2 = create_anchor(client, page=2, start=0, end=17)
    a1 = create_anchor(client, page=1, start=11, end=26)

    # Create comment on page 2 with anchor_id
    r2 = client.post(
        comments_url(),
        {"anchor_id": a2["id"], "body": "Verify OCR date here", "category": "question"},
        format="json",
    )
    assert r2.status_code == 201, r2.content
    c2 = r2.json()
    assert c2["body"] == "Verify OCR date here"
    assert c2["category"] == "question"
    assert c2["category_label"] == "Question"
    assert c2["resolved"] is False
    assert c2["saved_note_id"] is None
    assert c2["anchor"]["id"] == a2["id"]
    assert c2["anchor"]["page_start"] == 2
    assert c2["anchor"]["quote"] == "Second page email"
    assert c2["anchor"]["segments"][0]["rects"]

    # Create comment on page 1 via inline anchor payload
    r1 = client.post(
        comments_url(),
        {
            "anchor": {"page": 1, "start": 11, "end": 26},
            "body": "Key delivery clause",
            "category": "issue",
        },
        format="json",
    )
    assert r1.status_code == 201, r1.content
    c1_comment = r1.json()
    assert c1_comment["anchor"]["page_start"] == 1
    assert c1_comment["anchor"]["quote"] == "contract clause"

    # List returns ordered by anchor__page_start (page 1 before page 2)
    listed = client.get(comments_url())
    assert listed.status_code == 200
    items = listed.json()
    assert [x["id"] for x in items] == [c1_comment["id"], c2["id"]]
    assert items[0]["anchor"]["segments"][0]["rects"]

    # Edit body, category, and resolve
    patched = client.patch(
        f"/api/proceedings/C1/comments/{c2['id']}",
        {"body": "Verified against original PDF", "category": "followup", "resolved": True},
        format="json",
    )
    assert patched.status_code == 200, patched.content
    body = patched.json()
    assert body["body"] == "Verified against original PDF"
    assert body["category"] == "followup"
    assert body["resolved"] is True

    # Reopen
    reopened = client.patch(
        f"/api/proceedings/C1/comments/{c2['id']}",
        {"resolved": False},
        format="json",
    )
    assert reopened.status_code == 200
    assert reopened.json()["resolved"] is False

    # Delete
    deleted = client.delete(f"/api/proceedings/C1/comments/{c2['id']}")
    assert deleted.status_code == 204
    assert not SourceComment.objects.filter(id=c2["id"]).exists()
    assert len(client.get(comments_url()).json()) == 1

    # Anchor from a1 still valid; empty body rejected
    bad = client.post(comments_url(), {"anchor_id": a1["id"], "body": "   "}, format="json")
    assert bad.status_code == 400


def test_comment_cross_proceeding_scope_isolation(client, source):
    anchor = create_anchor(client, code="C1", page=1, start=0, end=10)
    created = client.post(
        comments_url(code="C1"),
        {"anchor_id": anchor["id"], "body": "Confidential C1 observation"},
        format="json",
    )
    assert created.status_code == 201
    cid = created.json()["id"]

    # C2 has no grant for EV-7101: cannot list, create, patch, delete, or save-as-note
    assert client.get(comments_url(code="C2")).status_code == 404
    assert (
        client.post(
            comments_url(code="C2"),
            {"anchor_id": anchor["id"], "body": "Unauthorized"},
            format="json",
        ).status_code
        == 404
    )
    assert (
        client.patch(f"/api/proceedings/C2/comments/{cid}", {"resolved": True}, format="json").status_code
        == 404
    )
    assert client.delete(f"/api/proceedings/C2/comments/{cid}").status_code == 404
    assert (
        client.post(f"/api/proceedings/C2/comments/{cid}/save-as-note", {}, format="json").status_code
        == 404
    )

    # Revoking C1's grant hides the comment immediately
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-7101").update(
        status=UseGrant.Status.REVOKED
    )
    assert client.get(comments_url(code="C1")).status_code == 404
    assert (
        client.patch(f"/api/proceedings/C1/comments/{cid}", {"resolved": True}, format="json").status_code
        == 404
    )
    assert (
        client.post(f"/api/proceedings/C1/comments/{cid}/save-as-note", {}, format="json").status_code
        == 404
    )


def test_save_as_note_creates_working_document_and_source_link(client, source):
    anchor = create_anchor(client, code="C1", page=1, start=11, end=26)
    created = client.post(
        comments_url(code="C1"),
        {"anchor_id": anchor["id"], "body": "Delivery date contradicts Exhibit B", "category": "issue"},
        format="json",
    ).json()

    resp = client.post(
        f"/api/proceedings/C1/comments/{created['id']}/save-as-note",
        {},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    payload = resp.json()
    draft_id = payload["draft_id"]
    assert payload["url"] == f"/c/C1/drafts/{draft_id}"
    assert payload["comment"]["saved_note_id"] == draft_id
    assert payload["comment"]["saved_note_url"] == f"/c/C1/drafts/{draft_id}"

    doc = WorkingDocument.objects.select_related("head").get(pk=draft_id)
    assert doc.proceeding.code == "C1"
    assert "contract clause" in doc.head.text
    assert "Delivery date contradicts Exhibit B" in doc.head.text

    links = list(DocumentSourceLink.objects.filter(revision=doc.head))
    assert len(links) == 1
    assert links[0].anchor_id == anchor["id"]
    assert links[0].original_quote == "contract clause"

    # Append a second comment to the existing note via draft_id
    anchor2 = create_anchor(client, code="C1", page=2, start=0, end=17)
    created2 = client.post(
        comments_url(code="C1"),
        {"anchor_id": anchor2["id"], "body": "Follow up with witness on delay", "category": "followup"},
        format="json",
    ).json()

    append_resp = client.post(
        f"/api/proceedings/C1/comments/{created2['id']}/save-as-note",
        {"draft_id": draft_id},
        format="json",
    )
    assert append_resp.status_code == 200, append_resp.content
    assert append_resp.json()["draft_id"] == draft_id

    doc.refresh_from_db()
    assert doc.head.number == 2
    assert "contract clause" in doc.head.text
    assert "Second page email" in doc.head.text
    assert "Follow up with witness on delay" in doc.head.text
    head_links = list(DocumentSourceLink.objects.filter(revision=doc.head).order_by("position"))
    assert [l.anchor_id for l in head_links] == [anchor["id"], anchor2["id"]]


def test_comments_require_sign_in(source):
    assert APIClient().get(comments_url()).status_code == 403

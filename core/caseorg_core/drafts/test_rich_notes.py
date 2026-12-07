import pytest

from caseorg_core.drafts import services
from caseorg_core.drafts.models import NoteBlockLink
from caseorg_core.drafts.testing import block, client_for, revoke, seed_evidence, setup_proceedings


@pytest.fixture
def user(db, monkeypatch):
    u = setup_proceedings(monkeypatch)
    seed_evidence(u)
    return u


@pytest.fixture
def client(user):
    return client_for(user)


def create_note(client, code="C1", title="Rich Strategy Note", content=""):
    resp = client.post(
        f"/api/proceedings/{code}/drafts",
        {"title": title, "format": "markdown", "content": content},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    return resp.json()


# ------------------------------------------------------------------ NoteBlockLink & backlinks


def test_block_link_crud_and_backlinks_with_proceeding_isolation(client, isolated_vault):
    c1_note = create_note(client, "C1", title="C1 Hearing Prep", content="# Fees\n\nCheck EV-0042.")
    c3_note = create_note(client, "C3", title="C3 Separate Note", content="Unrelated proceeding.")

    # Create block link in C1
    create_resp = client.post(
        f"/api/proceedings/C1/drafts/{c1_note['id']}/block-links",
        {
            "block_excerpt": "Check EV-0042 for the May 3 approval email.",
            "target_kind": "claim",
            "target_ref": "A7",
            "target_label": "A7: Fees charged without approval",
            "target_url": "/c/C1/claims/A7",
        },
        format="json",
    )
    assert create_resp.status_code == 201, create_resp.content
    link = create_resp.json()
    assert link["document_id"] == c1_note["id"]
    assert link["target_kind"] == "claim"
    assert link["target_ref"] == "A7"
    assert link["target_url"] == "/c/C1/claims/A7"

    # Also create an evidence link in C1 and a same-ref link in C3 to verify cross-proceeding isolation
    ev_resp = client.post(
        f"/api/proceedings/C1/drafts/{c1_note['id']}/block-links",
        {
            "block_excerpt": "Approval email p.5 quote",
            "target_kind": "evidence",
            "target_ref": "EV-0042 p.5",
            "target_label": "EV-0042 · Email re renovation approval",
            "target_url": "/c/C1/read/EV-0042?v=1&page=5",
        },
        format="json",
    )
    assert ev_resp.status_code == 201
    ev_link = ev_resp.json()

    c3_link_resp = client.post(
        f"/api/proceedings/C3/drafts/{c3_note['id']}/block-links",
        {
            "block_excerpt": "C3 secret block",
            "target_kind": "claim",
            "target_ref": "A7",
            "target_label": "A7 in C3",
            "target_url": "/c/C3/claims/A7",
        },
        format="json",
    )
    assert c3_link_resp.status_code == 201

    # List block links on C1 note
    list_resp = client.get(f"/api/proceedings/C1/drafts/{c1_note['id']}/block-links")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 2

    # Wrong proceeding cannot list or delete C1 note's block links
    assert client.get(f"/api/proceedings/C3/drafts/{c1_note['id']}/block-links").status_code == 404
    assert client.delete(f"/api/proceedings/C3/drafts/{c1_note['id']}/block-links/{link['id']}").status_code == 404

    # Backlinks lookup in C1 returns ONLY C1's link for claim A7 (never C3's!)
    bl_resp = client.get("/api/proceedings/C1/drafts/backlinks?target_kind=claim&target_ref=A7")
    assert bl_resp.status_code == 200
    bl_rows = bl_resp.json()
    assert len(bl_rows) == 1
    assert bl_rows[0]["document_id"] == c1_note["id"]
    assert bl_rows[0]["document_title"] == "C1 Hearing Prep"
    assert bl_rows[0]["document_url"] == f"/c/C1/drafts/{c1_note['id']}"

    # Backlinks lookup in C3 returns ONLY C3's link
    bl_c3 = client.get("/api/proceedings/C3/drafts/backlinks?target_kind=claim&target_ref=A7").json()
    assert len(bl_c3) == 1
    assert bl_c3[0]["document_id"] == c3_note["id"]

    # Delete one link
    del_resp = client.delete(f"/api/proceedings/C1/drafts/{c1_note['id']}/block-links/{link['id']}")
    assert del_resp.status_code == 204
    assert NoteBlockLink.objects.filter(document_id=c1_note["id"]).count() == 1

    # Backlinks for claim A7 in C1 is now empty; evidence link remains
    assert client.get("/api/proceedings/C1/drafts/backlinks?target_kind=claim&target_ref=A7").json() == []
    ev_bl = client.get("/api/proceedings/C1/drafts/backlinks?target_kind=evidence&target_ref=EV-0042+p.5").json()
    assert len(ev_bl) == 1 and ev_bl[0]["id"] == ev_link["id"]


# ------------------------------------------------------------------ Offline PDF export


def test_export_pdf_markdown_with_headings_checklists_and_references(client, isolated_vault):
    content = (
        "# Opening Submissions\n\n"
        "## Key Facts\n\n"
        "- [x] Verify [A7: Fees charged](/c/C1/claims/A7)\n"
        "- [ ] Review [EV-0042 p.5](caseorg://evidence/EV-0042?page=5)\n\n"
        "> The approval request is still pending.\n\n"
        "| Item | Status |\n"
        "| --- | --- |\n"
        "| EV-0042 | Confirmed |\n\n"
        "Unicode check: 법률 문서 — café — §12.\n"
    )
    note = create_note(client, "C1", title="Opening Submissions Note", content=content)

    # Add a block link so the PDF summary section is exercised too
    client.post(
        f"/api/proceedings/C1/drafts/{note['id']}/block-links",
        {
            "block_excerpt": "Verify A7: Fees charged",
            "target_kind": "claim",
            "target_ref": "A7",
            "target_label": "A7: Fees charged",
            "target_url": "/c/C1/claims/A7",
        },
        format="json",
    )

    resp = client.get(f"/api/proceedings/C1/drafts/{note['id']}/export-pdf")
    assert resp.status_code == 200, resp.content
    assert resp["Content-Type"] == "application/pdf"
    assert 'filename="opening-submissions-note-rev1.pdf"' in resp["Content-Disposition"]
    assert resp.content.startswith(b"%PDF-")
    assert len(resp.content) > 1000

    # Cross-proceeding isolation
    assert client.get(f"/api/proceedings/C3/drafts/{note['id']}/export-pdf").status_code == 404


def test_export_pdf_enforces_derived_use_policy(client, user, isolated_vault):
    anchor = services.ensure_block_anchor(
        block=block("EV-0042", 5),
        quote="The approval request is still pending.",
        user=user,
    )
    resp = client.post(
        "/api/proceedings/C1/drafts/from-source",
        {"anchor_ids": [anchor.id], "format": "markdown"},
        format="json",
    )
    assert resp.status_code == 201
    draft_id = resp.json()["id"]

    # Permitted initially
    assert client.get(f"/api/proceedings/C1/drafts/{draft_id}/export-pdf").status_code == 200

    # Revoke EV-0042 in C1 -> export-pdf must be blocked (403)
    revoke("EV-0042", "C1")
    blocked = client.get(f"/api/proceedings/C1/drafts/{draft_id}/export-pdf")
    assert blocked.status_code == 403

"""Proposed and approved snippets, and their place in search."""

from __future__ import annotations

from caseorg_core.ai.tests import ai_world, world  # noqa: F401 - pytest fixtures
from caseorg_core.documents.models import EvidenceItem, UseGrant

from caseorg_core.ai.models import PassageEmbedding


def test_propose_snippet_idempotency_immutability_and_optimistic_concurrency(ai_world):
    client = ai_world["client"]
    anchor_id = ai_world["anchor_pub"]["id"]

    # Propose snippet (idempotent)
    payload = {
        "anchor_ids": [anchor_id],
        "kind": "quote",
        "explanation": "Invoice approval remained pending on March 10.",
        "topic_tags": ["approval", "invoice"],
        "claim_local_id": "A12",
        "idempotency_key": "idem-001",
        "run_id": "run-1",
        "provider_name": "Hermes Local",
        "model_id": "hermes-3",
    }
    r1 = client.post("/api/proceedings/C1/snippets", payload, format="json")
    assert r1.status_code == 201, r1.content
    s1 = r1.json()
    assert s1["created"] is True
    assert s1["status"] == "candidate"
    assert "approval request remains pending" in s1["verbatim_text"]
    assert len(s1["quote_sha256"]) == 64
    orig_verbatim = s1["verbatim_text"]
    orig_sha = s1["quote_sha256"]

    # Duplicate proposal with same (proceeding, run_id, idempotency_key) returns original
    r2 = client.post("/api/proceedings/C1/snippets", payload, format="json")
    assert r2.status_code == 200
    assert r2.json()["id"] == s1["id"]
    assert r2.json()["created"] is False

    # Review: edit explanation & approve with matching revision; verbatim_text MUST NOT change
    rev1 = client.post(
        f"/api/proceedings/C1/snippets/{s1['id']}/review",
        {
            "status": "approved",
            "explanation": "Director had not yet signed the March 10 approval.",
            "topic_tags": ["approval", "signature"],
            "note": "Verified against page 1",
            "expected_revision": 1,
        },
        format="json",
    )
    assert rev1.status_code == 200, rev1.content
    reviewed = rev1.json()
    assert reviewed["status"] == "approved"
    assert reviewed["revision"] == 2
    assert reviewed["explanation"] == "Director had not yet signed the March 10 approval."
    assert reviewed["verbatim_text"] == orig_verbatim
    assert reviewed["quote_sha256"] == orig_sha
    assert len(reviewed["reviews"]) == 1
    assert reviewed["reviews"][0]["new_status"] == "approved"

    # Stale revision -> 409 conflict
    conflict = client.post(
        f"/api/proceedings/C1/snippets/{s1['id']}/review",
        {"status": "rejected", "expected_revision": 1},
        format="json",
    )
    assert conflict.status_code == 409


def test_approved_snippet_surfaces_in_search_and_revoked_grant_hides_immediately(ai_world):
    client = ai_world["client"]
    anchor_id = ai_world["anchor_pub"]["id"]

    # Propose & approve a snippet with distinct wording in explanation ("bottleneck")
    created = client.post(
        "/api/proceedings/C1/snippets",
        {
            "anchor_ids": [anchor_id],
            "kind": "summary",
            "explanation": "Executive sign-off bottleneck on the March invoice.",
            "topic_tags": ["bottleneck"],
        },
        format="json",
    ).json()
    client.post(
        f"/api/proceedings/C1/snippets/{created['id']}/review",
        {"status": "approved", "expected_revision": 1},
        format="json",
    )

    # Ordinary search finds the approved snippet by its explanation wording!
    search_resp = client.get("/api/proceedings/C1/search?q=bottleneck")
    assert search_resp.status_code == 200, search_resp.content
    hits = search_resp.json()["results"]
    assert any(h["kind"] == "approved_snippet" and h["id"] == created["id"] for h in hits)

    # Reindex embeddings endpoint
    idx_resp = client.post("/api/proceedings/C1/ai/reindex-embeddings", {}, format="json")
    assert idx_resp.status_code == 200
    assert idx_resp.json()["blocks_indexed"] >= 2
    assert idx_resp.json()["snippets_indexed"] >= 1
    assert PassageEmbedding.objects.filter(snippet_id=created["id"]).exists()

    # Revoke the UseGrant on EV-9501 -> snippet disappears immediately from list AND search!
    item = EvidenceItem.objects.get(label="EV-9501")
    UseGrant.objects.filter(acquisition__evidence_item=item, proceeding=ai_world["C1"]).update(
        status=UseGrant.Status.REVOKED
    )

    listed = client.get("/api/proceedings/C1/snippets").json()
    assert all(s["id"] != created["id"] for s in listed)

    search_after = client.get("/api/proceedings/C1/search?q=bottleneck").json()["results"]
    assert not any(h["kind"] == "approved_snippet" and h["id"] == created["id"] for h in search_after)

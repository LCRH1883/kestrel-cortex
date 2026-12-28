"""AI profiles, destination and privilege rules, and indexing; also the fixtures the other AI tests use."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from django.utils import timezone

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review.models import PrivilegeAssessment

from caseorg_core.ai.models import AiProfile, AiQuestion
from caseorg_core.ai.services import embeddings as embedding_service
from caseorg_core.ai.services import providers as provider_service

PUBLIC_TEXT = (
    "March 10 invoice notice: approval request remains pending pending final signature from the director."
)
PRIVILEGED_TEXT = (
    "CONFIDENTIAL ATTORNEY-CLIENT ADVICE: counsel recommends settling the pending approval dispute immediately."
)


@pytest.fixture
def ai_world(world):
    """Proceeding C1 with one normal document (EV-9501) and one privileged document (EV-9502)."""
    client = world["client"]
    user = world["user"]
    c1 = world["C1"]

    make_source(user, c1, "EV-9501", [(PUBLIC_TEXT, "embedded")])
    make_source(user, c1, "EV-9502", [(PRIVILEGED_TEXT, "embedded")])

    priv_item = EvidenceItem.objects.get(label="EV-9502")
    PrivilegeAssessment.objects.create(
        item=priv_item,
        proceeding=c1,
        state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT],
        private_rationale="Solicitor-client advice",
        reviewer=user,
        reviewed_at=timezone.now(),
    )

    start = PUBLIC_TEXT.index("approval request")
    end = PUBLIC_TEXT.index("signature") + len("signature")
    anchor_pub = client.post(
        "/api/proceedings/C1/anchors",
        {"label": "EV-9501", "version": 1, "page": 1, "start": start, "end": end},
        format="json",
    ).json()

    priv_start = PRIVILEGED_TEXT.index("counsel recommends")
    priv_end = len(PRIVILEGED_TEXT)
    anchor_priv = client.post(
        "/api/proceedings/C1/anchors",
        {"label": "EV-9502", "version": 1, "page": 1, "start": priv_start, "end": priv_end},
        format="json",
    ).json()

    return {
        **world,
        "anchor_pub": anchor_pub,
        "anchor_priv": anchor_priv,
    }


def test_profile_destination_enforcement_and_crud(ai_world):
    client = ai_world["client"]

    # Local Ollama always coerced to local_ai even if hosted_ai requested
    resp = client.post(
        "/api/ai/profiles",
        {
            "name": "Local Ollama",
            "kind": "local_ollama",
            "destination": "hosted_ai",
            "base_url": "http://localhost:11434",
            "model_id": "lfm3:1.7b",
            "is_default": True,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.content
    local_p = resp.json()
    assert local_p["destination"] == "local_ai"
    assert local_p["model_id"] == "qwen3.5:4b-q4_K_M"

    # OpenAI always coerced to hosted_ai even if local_ai requested
    resp = client.post(
        "/api/ai/profiles",
        {
            "name": "OpenAI GPT",
            "kind": "openai",
            "destination": "local_ai",
            "model_id": "gpt-4.1-mini",
            "api_key_env": "TEST_OPENAI_KEY",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.content
    hosted_p = resp.json()
    assert hosted_p["destination"] == "hosted_ai"

    # Reject secret-looking api_key_env
    bad = client.post(
        "/api/ai/profiles",
        {"name": "Bad", "kind": "openai", "model_id": "gpt-4.1", "api_key_env": "sk-test"},
        format="json",
    )
    assert bad.status_code == 400

    # Patch & delete
    patch_resp = client.patch(f"/api/ai/profiles/{hosted_p['id']}", {"enabled": False}, format="json")
    assert patch_resp.status_code == 200 and patch_resp.json()["enabled"] is False
    del_resp = client.delete(f"/api/ai/profiles/{hosted_p['id']}")
    assert del_resp.status_code == 200


def test_privilege_allowed_for_local_ai_and_denied_for_hosted_ai(ai_world):
    user = ai_world["user"]
    c1 = ai_world["C1"]

    local_hits = embedding_service.hybrid_retrieve(user, c1, "counsel recommends settling", destination="local_ai")
    hosted_hits = embedding_service.hybrid_retrieve(user, c1, "counsel recommends settling", destination="hosted_ai")

    local_labels = {h["label"] for h in local_hits}
    hosted_labels = {h["label"] for h in hosted_hits}

    assert "EV-9502" in local_labels
    assert "EV-9502" not in hosted_labels


def test_ai_settings_permission_hook_single_user_and_multi_user(ai_world):
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient

    User = get_user_model()
    User.objects.create_user("member", password="synthetic-password-123", is_staff=False)
    # Two active users now exist (fixture user + member), so multi-user gate applies.
    member_client = APIClient()
    assert member_client.login(username="member", password="synthetic-password-123")

    # Non-staff can still list profiles (needed for Ask), but cannot mutate profiles or manage tokens.
    assert member_client.get("/api/ai/profiles").status_code == 200
    assert member_client.post(
        "/api/ai/profiles",
        {"name": "Blocked", "kind": "local_ollama", "model_id": "llama3.1:8b"},
        format="json",
    ).status_code == 403
    assert member_client.get("/api/ai/mcp-tokens").status_code == 403
    assert member_client.post(
        "/api/ai/mcp-tokens",
        {"name": "blocked-tok", "destination": "hosted_ai"},
        format="json",
    ).status_code == 403

    # Staff user can manage AI settings even in multi-user mode.
    staff = ai_world["user"]
    staff.is_staff = True
    staff.save(update_fields=["is_staff"])
    staff_resp = ai_world["client"].post(
        "/api/ai/mcp-tokens",
        {"name": "staff-tok", "destination": "hosted_ai"},
        format="json",
    )
    assert staff_resp.status_code == 201
    assert ai_world["client"].post(f"/api/ai/mcp-tokens/{staff_resp.json()['id']}/revoke").status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("kind,url", [
    ("openai", "https://example.invalid"), ("local_ollama", "https://remote.invalid"),
    ("openai_compatible", "http://localhost@remote.invalid"),
])
def test_reindex_refuses_external_input_before_read(ai_world, kind, url):
    profile = AiProfile.objects.create(name="synthetic", kind=kind, embedding_base_url=url,
                                       supports_embeddings=True, embedding_model_id="synthetic")
    with patch.object(embedding_service, "_remote_embed") as send, patch.object(
        embedding_service.ai_scope, "permitted_version_ids"
    ) as read:
        result = ai_world["client"].post("/api/proceedings/C1/ai/reindex-embeddings",
                                         {"profile_id": profile.pk}, format="json")
        assert result.status_code == 400
        send.assert_not_called()
        read.assert_not_called()


@pytest.mark.django_db
def test_reindex_omits_held_blocks(ai_world):
    with patch.object(embedding_service.policy, "blocked_blocks",
                      side_effect=lambda v, r, d: set(r.blocks.values_list("pk", flat=True))):
        result = embedding_service.reindex_proceeding_embeddings(ai_world["user"], ai_world["C1"])
    assert result["blocks_indexed"] == 0


@pytest.mark.parametrize("url,model", [
    ("https://outside.invalid", "m"), ("http://localhost@outside.invalid", "m"),
    ("http://localhost:11434", "m:cloud"), ("http://[::1]outside.invalid", "m"),
])
def test_local_chat_refuses_external_destinations(url, model):
    profile = AiProfile(kind="local_ollama", base_url=url, model_id=model)
    with patch.object(provider_service, "_chat_open") as send:
        with pytest.raises(provider_service.ProviderError):
            provider_service.LocalCompatibleAdapter().complete(profile, "system", "synthetic", max_tokens=20)
        send.assert_not_called()


def test_binder_lookup_does_not_reveal_withheld_metadata(ai_world):
    from caseorg_core.ai.services import tools

    result = tools.dispatch_tool("resolve_binder_location", {"query": "EV-9502"}, user=ai_world["user"],
                                 proceeding=ai_world["C1"], destination="hosted_ai")
    assert result == {"kind": "none", "candidates": []}


def test_profile_cannot_be_reclassified_or_retried_as_local_with_a_remote_address(ai_world):
    client = ai_world["client"]
    profile = AiProfile.objects.create(name="Remote", kind="openai_compatible", destination="hosted_ai",
                                       base_url="https://outside.invalid", model_id="synthetic")
    response = client.patch(f"/api/ai/profiles/{profile.pk}", {"destination": "local_ai"}, format="json")
    assert response.status_code == 400
    response = client.post("/api/proceedings/C1/ai/questions", {
        "question": "Test retry", "destination": "local_ai", "profile_id": profile.pk,
    }, format="json")
    assert response.status_code == 409
    assert not AiQuestion.objects.filter(profile=profile).exists()

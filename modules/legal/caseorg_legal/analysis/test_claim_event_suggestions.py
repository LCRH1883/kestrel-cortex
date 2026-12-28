import pytest

from caseorg_core.chronology.models import ClaimEvent
from caseorg_core.sync import hooks
from caseorg_core.sync.identity import uuid_for

from .services import suggestion_accept, suggestions
from .services.common import AnalysisError
from .test_suggestions import w  # noqa: F401


def candidate(w):
    return {"kind": "claim_event", "payload": {
        "claim": "claim:A1", "event": f"event:{w['e1'].pk}", "role": "earlier_context",
    }, "citations": [{"ref": f"anchor:{w['open'].pk}", "role": "context"}]}


def test_review_membership_requires_source_and_resolves_portable_targets(w):
    url = "/api/proceedings/X1/analysis/suggestions"
    client = w["client"]
    assert client.post(url, {**candidate(w), "citations": []}, format="json").status_code == 400
    result = client.post(url, candidate(w), format="json")
    assert result.status_code == 201, result.content
    sg = suggestions.suggestion_or_404(w["x1"], result.json()["local_id"])
    assert sg.payload["event"] == f"event:{uuid_for(w['e1'])}"
    assert not ClaimEvent.objects.filter(claim=w["a1"]).exists()
    review = client.post(f"{url}/{sg.local_id}/review", {"action": "accept", "revision": sg.revision}, format="json")
    assert review.status_code == 200, review.content
    assert ClaimEvent.objects.get(claim=w["a1"], event=w["e1"]).role == "earlier_context"
    change = {"model": "analysis.GraphSuggestion", "fields": {"kind": "claim_event"}}
    assert not hooks.supports_batch([change], set())
    assert hooks.supports_batch([change], set(hooks.capabilities()))


def test_existing_role_is_never_silently_replaced(w):
    sg, _ = suggestions.propose(w["x1"], w["user"], candidate(w), origin="import")
    existing = ClaimEvent.objects.create(claim=w["a1"], event=w["e1"], role="core")
    with pytest.raises(AnalysisError) as refused:
        suggestion_accept.accept(sg, w["user"])
    assert refused.value.status == 409
    existing.refresh_from_db()
    assert existing.role == "core"


def test_revoked_membership_does_not_appear_in_queue_counts_or_detail(w):
    from caseorg_core.documents.models import UseGrant

    sg, _ = suggestions.propose(w["x1"], w["user"], candidate(w), origin="import")
    visible = suggestions.visible_queue(w["x1"], w["user"])
    assert visible.filter(pk=sg.pk).exists()
    UseGrant.objects.filter(proceeding=w["x1"]).update(status="revoked")
    assert not suggestions.visible_queue(w["x1"], w["user"]).filter(pk=sg.pk).exists()
    url = f"/api/proceedings/X1/analysis/suggestions/{sg.local_id}"
    assert w["client"].get(url).status_code == 404
    result = w["client"].post(f"{url}/review", {"revision": sg.revision, "action": "accept"}, format="json")
    assert result.status_code == 404
    assert not ClaimEvent.objects.filter(claim=w["a1"]).exists()

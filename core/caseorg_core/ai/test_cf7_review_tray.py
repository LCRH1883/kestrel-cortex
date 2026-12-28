"""CF7: quote check on agent proposals (no route accepts a quote that is not in its source) and document summaries."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.ai.models import AiProfile, DocumentSummary, Proposal
from caseorg_core.ai.services import proposals as proposal_service
from caseorg_core.ai.services import summaries
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review import policy
from caseorg_core.review.models import PrivilegeAssessment

PUBLIC_TEXT = "March 10 invoice notice: approval request remains pending pending final signature from the director."
PRIVILEGED_TEXT = "Advice: counsel recommends settling the pending approval dispute immediately."


@pytest.fixture
def ai_world(db):
    """C1 with a normal document (EV-9501, one passage) and one marked not for court (EV-9502). Synthetic."""
    user = get_user_model().objects.create_superuser("cf7-reviewer", password="unused-test-password")
    c1 = Proceeding.objects.create(code="C1", label="Synthetic case")
    make_source(user, c1, "EV-9501", [(PUBLIC_TEXT, "embedded")])
    make_source(user, c1, "EV-9502", [(PRIVILEGED_TEXT, "embedded")])
    PrivilegeAssessment.objects.create(
        item=EvidenceItem.objects.get(label="EV-9502"), proceeding=c1, state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT], private_rationale="Synthetic", reviewer=user,
        reviewed_at=timezone.now(),
    )
    client = APIClient()
    client.force_login(user)
    start = PUBLIC_TEXT.index("approval request")
    end = PUBLIC_TEXT.index("signature") + len("signature")
    resp = client.post("/api/proceedings/C1/anchors",
                       {"label": "EV-9501", "version": 1, "page": 1, "start": start, "end": end}, format="json")
    assert resp.status_code in (200, 201), resp.content
    return {"user": user, "client": client, "C1": c1, "anchor_pub": resp.json()}


def _propose(w, quote=None, citation=None):
    citation = citation or {"anchor_id": w["anchor_pub"]["id"], "quote": quote}
    return proposal_service.create_proposal(
        w["user"], w["C1"], kind="claim", title="Late approval", payload={"title": "Late approval"},
        citations=[citation], destination=policy.UI,
    )


# ------------------------------------------------------------------ quote check on proposals


def test_exact_quote_matches_and_keeps_the_source_wording(ai_world):
    p = _propose(ai_world, "approval request remains pending")
    c, = p.citations
    assert c["quote_check"] == "matches" and c["quote"] == "approval request remains pending"
    assert "ai_quote" not in c


def test_one_word_difference_is_corrected_with_both_wordings(ai_world):
    anchor = Anchor.objects.get(pk=ai_world["anchor_pub"]["id"])
    p = _propose(ai_world, "approval request remains open pending final signature")
    c, = p.citations
    assert c["quote_check"] == "corrected"
    assert c["ai_quote"] == "approval request remains open pending final signature"
    assert c["quote"] in anchor.quote and "open" not in c["quote"]
    row = ai_world["client"].get(f"/api/proceedings/C1/ai/proposals/{p.pk}").json()
    assert row["accept_blocked"] == "" and row["citations"][0]["quote_check"] == "corrected"


def test_absent_quote_cannot_be_accepted_by_the_api_or_the_service(ai_world):
    p = _propose(ai_world, "the director refused to sign anything at all")
    c, = p.citations
    assert c["quote_check"] == "not_found" and c["ai_quote"] == "the director refused to sign anything at all"
    client = ai_world["client"]
    row = client.get(f"/api/proceedings/C1/ai/proposals/{p.pk}").json()
    assert "not found" in row["accept_blocked"]
    resp = client.post(f"/api/proceedings/C1/ai/proposals/{p.pk}/accept", {}, format="json")
    assert resp.status_code == 409
    # An edited payload does not get round it either.
    resp = client.post(f"/api/proceedings/C1/ai/proposals/{p.pk}/accept",
                       {"payload": {"title": "Edited"}, "title": "Edited"}, format="json")
    assert resp.status_code == 409
    with pytest.raises(proposal_service.ProposalError):
        proposal_service.accept_proposal(p, ai_world["user"])
    assert Proposal.objects.get(pk=p.pk).status == Proposal.Status.PENDING
    # Rejecting still works, with its reason.
    resp = client.post(f"/api/proceedings/C1/ai/proposals/{p.pk}/reject", {"review_notes": "Invented"}, format="json")
    assert resp.status_code == 200 and resp.json()["proposal"]["review_notes"] == "Invented"


def test_label_citation_quote_is_checked_against_the_reading(ai_world):
    p = _propose(ai_world, citation={"label": "EV-9501", "version": 1, "page": 1,
                                     "quote": "invoice notice: approval request"})
    assert p.citations[0]["quote_check"] == "matches"
    p = _propose(ai_world, citation={"label": "EV-9501", "version": 1,
                                     "quote": "Nothing like this appears in the document."})
    assert p.citations[0]["quote_check"] == "not_found"


# ------------------------------------------------------------------ summaries


def _profiles():
    local = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, base_url="http://127.0.0.1:9",
                                     model_id="m", destination=AiProfile.Destination.LOCAL_AI)
    hosted = AiProfile.objects.create(name="Hosted", kind=AiProfile.Kind.OPENAI, model_id="gpt",
                                      api_key_env="TEST_KEY", destination=AiProfile.Destination.HOSTED_AI)
    return local, hosted


@pytest.fixture
def fake_model(monkeypatch):
    sent = []

    def complete(profile, prompt):
        sent.append((profile.name, prompt))
        return "A short synthetic summary."

    monkeypatch.setattr(summaries, "_complete", complete)
    return sent


def test_summary_is_made_marked_ai_written_and_shown(ai_world, fake_model):
    local, hosted = _profiles()
    client = ai_world["client"]
    assert client.get("/api/proceedings/C1/ai/summaries/EV-9501").json()["summary"] is None
    resp = client.post("/api/proceedings/C1/ai/summaries/EV-9501", {"profile_id": hosted.id}, format="json")
    assert resp.status_code == 201, resp.content
    s = resp.json()["summary"]
    assert s["text"] == "A short synthetic summary." and s["ai_written"] and s["version"] == 1
    assert s["model_id"] == "gpt" and s["destination"] == "hosted_ai"
    assert PUBLIC_TEXT in fake_model[0][1]


def test_not_for_court_item_is_summarised_by_a_local_model_only(ai_world, fake_model):
    local, hosted = _profiles()
    client = ai_world["client"]
    current = client.get("/api/proceedings/C1/ai/summaries/EV-9502").json()
    assert current["local_only"] is True
    resp = client.post("/api/proceedings/C1/ai/summaries/EV-9502", {"profile_id": hosted.id}, format="json")
    assert resp.status_code == 403 and resp.json()["code"] == "local_only"
    assert fake_model == [] and not DocumentSummary.objects.exists()
    resp = client.post("/api/proceedings/C1/ai/summaries/EV-9502", {"profile_id": local.id}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.json()["summary"]["destination"] == "local_ai"


def test_summary_of_an_item_outside_the_case_is_refused(ai_world, fake_model):
    local, _ = _profiles()
    client = ai_world["client"]
    assert client.get("/api/proceedings/C1/ai/summaries/NO-SUCH").status_code == 404
    resp = client.post("/api/proceedings/C1/ai/summaries/NO-SUCH", {"profile_id": local.id}, format="json")
    assert resp.status_code == 404 and fake_model == []


def test_new_version_needs_a_new_summary(ai_world, fake_model):
    local, _ = _profiles()
    client = ai_world["client"]
    client.post("/api/proceedings/C1/ai/summaries/EV-9501", {"profile_id": local.id}, format="json")
    make_source(ai_world["user"], ai_world["C1"], "EV-9501", [("Second version text of the notice.", "embedded")],
                blob_seed="EV-9501-v2")
    current = client.get("/api/proceedings/C1/ai/summaries/EV-9501").json()
    assert current["version"] == 2 and current["summary"] is None and current["older"]["version"] == 1
    client.post("/api/proceedings/C1/ai/summaries/EV-9501", {"profile_id": local.id}, format="json")
    current = client.get("/api/proceedings/C1/ai/summaries/EV-9501").json()
    assert current["summary"]["version"] == 2 and current["older"] is None
    assert "Second version text" in fake_model[-1][1]

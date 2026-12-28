"""CF7: an optional reason when rejecting a suggestion, kept on the suggestion and fed into the next AI request."""

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import rejections

from .models import GraphSuggestion, SuggestionRun
from .services.suggestion_runs import build_prompt
from .test_suggestions import act, propose, relation, w  # noqa: F401 - pytest fixture


def test_reject_without_a_reason_is_allowed(w):  # noqa: F811
    s, _ = propose(w, relation(w))
    d = act(w, s.local_id, {"revision": 1, "action": "reject"})
    assert d["status"] == "rejected" and d["reject_reason"] == ""


def test_reject_reason_is_stored_shown_and_cleared_on_reopen(w):  # noqa: F811
    s, _ = propose(w, relation(w))
    d = act(w, s.local_id, {"revision": 1, "action": "reject", "note": "The memo came first"})
    assert d["reject_reason"] == "The memo came first"
    assert GraphSuggestion.objects.get(pk=s.pk).reject_reason == "The memo came first"
    d = act(w, s.local_id, {"revision": 2, "action": "reopen"})
    assert d["status"] == "proposed" and d["reject_reason"] == ""


def test_reject_reasons_are_fed_into_the_next_suggestion_prompt(w):  # noqa: F811
    s, _ = propose(w, relation(w))
    act(w, s.local_id, {"revision": 1, "action": "reject", "note": "The memo came first"})
    Proposal.objects.create(proceeding=w["x1"], kind="claim", title="Speculative claim", created_by=w["user"],
                            status=Proposal.Status.REJECTED, review_notes="Not pleaded")
    Proposal.objects.create(proceeding=w["x1"], kind="claim", title="Silent rejection", created_by=w["user"],
                            status=Proposal.Status.REJECTED)
    reasons = rejections.recent_reasons(w["x1"])
    assert {r["reason"] for r in reasons} == {"The memo came first", "Not pleaded"}
    assert rejections.recent_reasons(w["x2"]) == []

    run = SuggestionRun.objects.create(proceeding=w["x1"], run_id="sg-cf7", scope={"kind": "event", "id": 1},
                                       created_by=w["user"])
    prompt = build_prompt(run, "{}", False)
    assert "The memo came first" in prompt and "Not pleaded" in prompt
    assert "Silent rejection" not in prompt
    assert "rejected these earlier suggestions" in prompt

    other = SuggestionRun.objects.create(proceeding=w["x2"], run_id="sg-cf7-other",
                                         scope={"kind": "event", "id": 1}, created_by=w["user"])
    assert "The memo came first" not in build_prompt(other, "{}", False)


def test_agent_prompt_carries_the_reasons(w):  # noqa: F811
    Proposal.objects.create(proceeding=w["x1"], kind="claim", title="Speculative claim", created_by=w["user"],
                            status=Proposal.Status.REJECTED, review_notes="Not pleaded")
    assert "Not pleaded" in rejections.with_reasons("Find claims.", w["x1"])
    assert rejections.with_reasons("Find claims.", w["x2"]) == "Find claims."

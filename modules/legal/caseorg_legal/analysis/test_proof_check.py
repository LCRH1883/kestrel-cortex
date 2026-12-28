"""Check the proof of an allegation: only concerns about refs in the record (with word-for-word quotes) are kept,
privileged passages stay away from hosted AI, and accepting a concern adds a follow-up task. Synthetic world from
test_ai_tools."""

import json

import pytest

from caseorg_core.ai.models import AiProfile, Proposal
from caseorg_core.ai.services import providers
from caseorg_core.tasks.models import Task

from .models import SuggestionRun
from .services import suggestion_runs
from .test_ai_tools import w  # noqa: F401 - pytest fixture


@pytest.fixture
def run_sync(monkeypatch):
    monkeypatch.setattr(suggestion_runs, "enqueue", suggestion_runs.execute)


def _answer(monkeypatch, adapter, reply):
    seen = []

    def answer(self, profile, *, user, proceeding, question, passages, run_id, allowed_tools=None):
        assert allowed_tools == []
        seen.append({"question": question, "passages": passages})
        return reply(passages) if callable(reply) else reply

    monkeypatch.setattr(adapter, "answer", answer)
    return seen


def _start(w, capture, body):
    with capture(execute=True):
        return w["client"].post("/api/proceedings/X1/analysis/proof-check", body, format="json")


def test_concerns_are_checked_and_accepting_one_adds_a_task(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    profile = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       base_url="http://127.0.0.1:9", model_id="m")
    open_a = w["open_a"].id
    reply = json.dumps([
        {"target": "prop:P1", "strength": "weak", "title": "Only the notice supports P1",
         "concern": "The only open source for P1 is the suspension notice itself.",
         "what_would_help": "A witness account or a second document.",
         "quotes": [{"anchor": f"anchor:{open_a}", "quote": "Access was  suspended on 1 May."},
                    {"anchor": f"anchor:{open_a}", "quote": "Access was never suspended"}]},
        {"target": "prop:P99", "strength": "none", "concern": "Not in the record, so dropped."},
        {"target": "claim:A1", "strength": "contested", "concern": "x"},  # too short: dropped
    ])
    seen = _answer(monkeypatch, providers.LocalCompatibleAdapter, reply)
    resp = _start(w, django_capture_on_commit_callbacks, {"claim": "A1", "profile_id": profile.id})
    assert resp.status_code == 202, resp.content
    assert resp.json()["scope"] == {"kind": "proof_check", "id": "A1"}
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert (run.status, run.error, run.created_count) == ("done", "", 1)
    assert "prop:P1" in seen[0]["question"]

    p = Proposal.objects.get(kind=Proposal.Kind.PROOF_CONCERN)
    assert p.title == "Only the notice supports P1"
    assert p.payload["target"] == "prop:P1" and p.payload["strength"] == "weak"
    assert [c["anchor_id"] for c in p.citations] == [open_a]  # the invented quote was dropped

    # Running again does not repeat a concern that is still waiting.
    again = _start(w, django_capture_on_commit_callbacks, {"claim": "A1", "profile_id": profile.id})
    assert SuggestionRun.objects.get(run_id=again.json()["run_id"]).created_count == 0

    ok = w["client"].post(f"/api/proceedings/X1/ai/proposals/{p.id}/accept", {"title": "Find a second source for P1"},
                          format="json")
    assert ok.status_code == 200, ok.content
    task = Task.objects.get(title="Find a second source for P1")
    assert task.claim_local_id == "A1" and task.status == "todo"
    assert "suspension notice" in task.description and "What would help: A witness account" in task.description
    p.refresh_from_db()
    assert (p.created_object_type, p.created_object_id) == ("task", str(task.id))


def test_hosted_ai_never_sees_the_privileged_passage(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    monkeypatch.setenv("TEST_FAKE_KEY", "fake-key")
    hosted = AiProfile.objects.create(name="Hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                      model_id="m", api_key_env="TEST_FAKE_KEY")
    priv = w["priv_a"].id
    seen = _answer(monkeypatch, providers.AnthropicAdapter, json.dumps([
        {"target": "prop:P1", "strength": "weak", "concern": "Relies on the advice passage, which it quotes.",
         "quotes": [{"anchor": f"anchor:{priv}", "quote": "PRIVILEGED ADVICE"}]},
    ]))
    resp = _start(w, django_capture_on_commit_callbacks, {"claim": "A1", "profile_id": hosted.id})
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert run.status == "failed" and "proof concerns" in run.error
    assert "PRIVILEGED ADVICE" not in seen[0]["question"]
    assert all(p["anchor_id"] != priv for p in seen[0]["passages"])
    assert not Proposal.objects.filter(kind=Proposal.Kind.PROOF_CONCERN).exists()


def test_errors(w, django_capture_on_commit_callbacks):
    assert _start(w, django_capture_on_commit_callbacks, {"claim": "A1"}).status_code == 400  # no AI set up
    profile = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       base_url="http://127.0.0.1:9", model_id="m")
    assert _start(w, django_capture_on_commit_callbacks, {"claim": "A9", "profile_id": profile.id}).status_code == 404
    other = w["client"].post("/api/proceedings/X2/analysis/proof-check", {"claim": "A1", "profile_id": profile.id},
                             format="json")
    assert other.status_code == 404  # A1 belongs to X1


def test_cut_brief_cannot_authorize_an_omitted_target(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    from caseorg_core.ai.services import tools
    from .services import proof_check

    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="m")
    monkeypatch.setattr(proof_check, "MAX_BRIEF_CHARS", 100)
    brief = {"claim": {"ref": "claim:A1"}, "elements": [{"label": "x" * 200, "ref": "prop:P1"}]}
    monkeypatch.setattr(tools, "dispatch_tool", lambda *a, **kw: brief)
    seen = _answer(monkeypatch, providers.LocalCompatibleAdapter,
                   json.dumps([{"target": "prop:P1", "concern": "A target omitted from the prompt."}]))
    resp = _start(w, django_capture_on_commit_callbacks, {"claim": "A1", "profile_id": profile.id})
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert run.status == "failed" and run.created_count == 0
    assert suggestion_runs.run_payload(run)["scope"]["partial"]
    assert "prop:P1" not in seen[0]["question"]
    assert json.loads(seen[0]["question"].splitlines()[-1])["claim"]["ref"] == "claim:A1"


def test_invalid_reply_is_not_a_successful_empty_review():
    with pytest.raises(suggestion_runs.RunError, match="complete list"):
        suggestion_runs._candidates_from_text('[{"title": "cut')
    assert suggestion_runs._candidates_from_text("[]") == []
    scope = {}
    assert len(suggestion_runs._candidates_from_text("[{},{}]", scope=scope, limit=1)) == 1
    assert scope["limited"]


@pytest.mark.parametrize("target", ["claim:another", "element:999999", "prop:P1"])
def test_stale_or_unlinked_proof_target_cannot_create_a_task(w, target):
    from .models import ElementProposition

    proposal = Proposal.objects.create(
        proceeding=w["x1"], created_by=w["user"], kind=Proposal.Kind.PROOF_CONCERN, title="Check the record",
        payload={"claim": "A1", "target": target, "concern": "Synthetic concern about the record."},
    )
    if target == "prop:P1":
        ElementProposition.objects.filter(claim=w["a1"], proposition__local_id="P1").delete()
    url = f"/api/proceedings/X1/ai/proposals/{proposal.pk}/accept"
    assert w["client"].post(url, {}, format="json").status_code == 409
    assert w["client"].post(url, {"payload": {**proposal.payload, "target": "claim:A1"}}, format="json").status_code == 409
    assert not Task.objects.filter(title=proposal.title).exists()
    proposal.refresh_from_db()
    assert proposal.status == "pending"


def test_local_proof_constrains_targets_and_checks_quotes(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    profile = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       model_id="qwen3.5:4b-q4_K_M")

    def complete(self, profile, system, prompt, **options):
        fields = options["json_schema"]["items"]["properties"]
        assert "prop:P1" in fields["target"]["enum"] and "prop:P99" not in fields["target"]["enum"]
        return json.dumps([{"target": "prop:P1", "strength": "weak", "concern": "No independent source.",
                            "quotes": [{"anchor": f"anchor:{w['open_a'].id}", "quote": "Invented passage"}]}])

    monkeypatch.setattr(providers.LocalCompatibleAdapter, "complete", complete)
    resp = _start(w, django_capture_on_commit_callbacks, {"claim": "A1", "profile_id": profile.id})
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert (run.status, run.created_count) == ("failed", 0), run.error
    assert not Proposal.objects.filter(kind=Proposal.Kind.PROOF_CONCERN).exists()


@pytest.mark.parametrize("direction,description_only", [("contradicts", False), ("supports", True)])
def test_receipt_cannot_be_quoted_as_proof_of_a_memo(
    w, monkeypatch, run_sync, django_capture_on_commit_callbacks, direction, description_only,
):
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="qwen3.5:4b-q4_K_M")
    anchor = w["open_a"]
    words = "Received in good order, signed by the site supervisor."
    anchor.quote = "" if description_only else words
    anchor.description = words if description_only else ""
    anchor.save(update_fields=["quote", "description"])
    use = w["use_open"]
    use.direction = direction
    use.save(update_fields=["direction"])

    def complete(self, profile, system, prompt, **options):
        assert words in prompt
        assert (f'"description":"{words}"' in prompt) == description_only
        assert (f'"quote":"{words}"' in prompt) != description_only
        return json.dumps([{"target": "prop:P1", "strength": "weak",
                            "concern": "The site manager signed a stop-work memo.",
                            "quotes": [{"anchor": f"anchor:{anchor.pk}", "quote": words}]}])

    monkeypatch.setattr(providers.LocalCompatibleAdapter, "complete", complete)
    response = _start(w, django_capture_on_commit_callbacks, {"claim": "A1", "profile_id": profile.id})
    run = SuggestionRun.objects.get(run_id=response.json()["run_id"])
    assert run.status == "failed" and "proof concerns" in run.error
    assert not Proposal.objects.filter(kind=Proposal.Kind.PROOF_CONCERN).exists()


def test_proof_sources_stay_with_their_proposition_and_direction():
    from .services.proof_check import check, evidence_by_target

    record = {"claim": {"ref": "claim:A1"}, "elements": [{"ref": "element:1", "propositions": [
        {"ref": "prop:P1", "evidence": {"supports": [{"anchor": "anchor:1"}]}},
        {"ref": "prop:P2", "evidence": {"contradicts": [{"anchor": "anchor:2"}]}},
    ]}]}
    refs = evidence_by_target(record)
    passages = {1: {"quote": "The signed memo."}, 2: {"quote": "No memo was signed."}}
    raw = {"target": "prop:P1", "concern": "The memo is disputed.", "strength": "contested",
           "quotes": [{"anchor": "anchor:2", "quote": "No memo was signed."}]}
    assert check(raw, refs, passages) is None
    assert check(dict(raw, target="prop:P2"), refs, passages)
    assert check(dict(raw, target="element:1"), refs, passages)
    gap = dict(raw, strength="none", quotes=[])
    assert check(gap, refs, passages) is None
    assert check(dict(gap, target="prop:P2"), refs, passages)

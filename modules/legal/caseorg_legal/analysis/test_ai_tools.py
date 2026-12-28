"""Analysis MCP tools and AI suggestion runs.

Own synthetic world (no seed data, no network, no real provider):

- X1 (Pat Lee's case) and X2 (another proceeding).
- Passages: EV-OPEN and EV-OPEN2 (ordinary), EV-PRIV (privilege asserted in X1: visible in ``ui`` / ``local_ai``,
  denied to ``hosted_ai``), EV-SEAL (sealed in X1: hidden everywhere).
- Events E1 (05-01), E2 (05-03), E3 (05-10) in X1; EX in X2 only. E1 cites EV-OPEN and EV-PRIV, E2 only EV-PRIV,
  E3 EV-OPEN2 and EV-SEAL. Relation E1 -> E2 rests on EV-PRIV; E2 -> E3 on EV-OPEN.
- Incident INC-1 = E1, E2, E3. Claim A1 (element L1) links E1; proposition P1 about E1 relates to L1 with uses on
  EV-OPEN and EV-PRIV. Steps I1 (P1 + the EV-PRIV use) and I2 (the EV-OPEN use) conclude on L1; the EV-PRIV use
  undercuts I2.
"""

import hashlib
import json
import sys
from datetime import date
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import providers
from caseorg_core.ai.services import tools as tool_service
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation, EventRole, RelationSource
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review.models import PrivilegeAssessment, Restriction

from . import ai_tools
from .models import (
    ElementProposition, FactualProposition, GraphSuggestion, Incident, IncidentEvent, InferenceChallenge,
    InferencePremise, InferenceStep, LegalElement, PremiseGroup, SuggestionRun,
)
from .services import suggestion_runs

PASSWORD = "a-long-test-password"
NOT_FOUND = {"error": "No such record in this proceeding."}
PRIV_TEXT = "PRIVILEGED ADVICE about the access dispute"
SEAL_TEXT = "SEALED ORDER text"
ANALYSIS_TOOLS = {
    "get_incident_brief", "get_event_context", "get_issue_matrix", "find_relationship_paths",
    "list_key_event_candidates", "get_argument_proof", "compare_source_statements", "propose_graph_suggestion",
}


def _source(user, label, grants, quote):
    sha = hashlib.sha256(label.encode()).hexdigest()
    blob = Blob.objects.create(sha256=sha, size=10, media_type="application/pdf", relative_path=f"t/{sha}")
    item = EvidenceItem.objects.create(label=label, title=f"Synthetic {label}", is_synthetic=True, created_by=user)
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.pdf",
                                             kind="pdf", created_by=user)
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.pdf",
                                     request_id=f"req-{label}", created_by=user)
    for p in grants:
        UseGrant.objects.create(acquisition=acq, proceeding=p, status=UseGrant.Status.APPROVED)
    anchor = Anchor.objects.create(version=version, kind="pages", page_start=5, page_end=5, quote=quote,
                                   created_by=user)
    return item, acq, anchor


def _event(user, proceeding, description, day):
    e = Event.objects.create(description=description, precision="day", date_start=date(2024, 5, day), created_by=user)
    EventLink.objects.create(event=e, proceeding=proceeding)
    return e


def _account(user, event, anchor, wording=""):
    return EventAccount.objects.create(event=event, anchor=anchor, wording=wording, created_by=user,
                                       precision=event.precision, date_start=event.date_start)


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("toolsuser", password=PASSWORD)
    x1, x2 = (
        Proceeding.objects.create(code=f"X{i}", court_file_number=f"S-{i}", court="Test", title=f"Tools case {i}",
                                  is_synthetic=True)
        for i in (1, 2)
    )
    lee_party = Party.objects.create(name="Pat Lee", kind="person")
    lee = ProceedingParty.objects.create(proceeding=x1, party=lee_party, role="plaintiff", side="ours")
    a1 = ClaimIssue.objects.create(proceeding=x1, local_id="A1", title="Wrongful suspension of access", advanced_by=lee)
    l1 = LegalElement.objects.create(claim=a1, label="Causation of loss", order=1, created_by=user)
    open_item, open_acq, open_a = _source(user, "EV-OPEN", [x1], "Access was suspended on 1 May.")
    _i2, _a2, open2_a = _source(user, "EV-OPEN2", [x1], "The site meeting took place on 10 May.")
    priv_item, priv_acq, priv_a = _source(user, "EV-PRIV", [x1], PRIV_TEXT)
    seal_item, _sa, seal_a = _source(user, "EV-SEAL", [x1], SEAL_TEXT)
    PrivilegeAssessment.objects.create(
        item=priv_item, proceeding=x1, state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT], reviewer=user, reviewed_at=timezone.now(),
    )
    seal = Restriction.objects.create(item=seal_item, category=Restriction.Category.SEALED, created_by=user,
                                      basis="Synthetic order")
    seal.proceedings.add(x1)

    e1 = _event(user, x1, "Access suspended", 1)
    e2 = _event(user, x1, "Advice received", 3)
    e3 = _event(user, x1, "Site meeting", 10)
    ex = _event(user, x2, "Other case event", 4)
    _account(user, e1, open_a, "Suspension notice")
    _account(user, e1, priv_a, "PRIV WORDING")
    _account(user, e2, priv_a, "PRIV WORDING TWO")
    _account(user, e3, open2_a, "Meeting minutes")
    _account(user, e3, seal_a, "SEAL WORDING")
    EventRole.objects.create(event=e1, party=lee_party, role="actor")
    rel1 = EventRelation.objects.create(from_event=e1, to_event=e2, kind="precedes", created_by=user)
    RelationSource.objects.create(relation=rel1, anchor=priv_a, created_by=user)
    rel2 = EventRelation.objects.create(from_event=e2, to_event=e3, kind="causes", created_by=user,
                                        explanation="Said to have led to the meeting")
    RelationSource.objects.create(relation=rel2, anchor=open_a, created_by=user)
    inc = Incident.objects.create(proceeding=x1, local_id="INC-1", label="Access suspension", created_by=user)
    for e in (e1, e2, e3):
        IncidentEvent.objects.create(incident=inc, event=e, role="core")
    ClaimEvent.objects.create(claim=a1, event=e1)
    p1 = FactualProposition.objects.create(proceeding=x1, local_id="P1", text="Access was suspended", event=e1,
                                           created_by=user)
    ElementProposition.objects.create(claim=a1, element=l1, proposition=p1, created_by=user)
    use_open = EvidenceUse.objects.create(proceeding=x1, proposition=p1, evidence_item=open_item, acquisition=open_acq,
                                          anchor=open_a, direction="supports", explanation="Notice", author=user)
    use_priv = EvidenceUse.objects.create(proceeding=x1, proposition=p1, evidence_item=priv_item, acquisition=priv_acq,
                                          anchor=priv_a, direction="supports", explanation="Advice", author=user)
    i1 = InferenceStep.objects.create(proceeding=x1, local_id="I1", conclusion_element=l1, reasoning="Reasoning I1",
                                      created_by=user)
    g1 = PremiseGroup.objects.create(inference=i1, label="A", kind="joint", order=0)
    InferencePremise.objects.create(group=g1, order=0, proposition=p1)
    InferencePremise.objects.create(group=g1, order=1, evidence_use=use_priv)
    i2 = InferenceStep.objects.create(proceeding=x1, local_id="I2", conclusion_element=l1, reasoning="Reasoning I2",
                                      created_by=user)
    g2 = PremiseGroup.objects.create(inference=i2, label="A", kind="joint", order=0)
    InferencePremise.objects.create(group=g2, order=0, evidence_use=use_open)
    InferenceChallenge.objects.create(proceeding=x1, target=i2, kind="undercutting", reasoning="Advice says otherwise",
                                      by_use=use_priv, created_by=user)
    client = APIClient()
    assert client.login(username="toolsuser", password=PASSWORD)
    return {
        "user": user, "client": client, "x1": x1, "x2": x2, "lee": lee, "a1": a1, "l1": l1, "e1": e1, "e2": e2,
        "e3": e3, "ex": ex, "open_a": open_a, "open2_a": open2_a, "priv_a": priv_a, "seal_a": seal_a, "inc": inc,
        "use_open": use_open, "use_priv": use_priv, "rel1": rel1, "rel2": rel2,
    }


def call(w, name, args, destination="ui"):
    out = tool_service.dispatch_tool(name, args, user=w["user"], proceeding=w["x1"], destination=destination)
    json.dumps(out)  # always JSON-serialisable
    return out


def no_hidden(out, *, privileged=True):
    text = json.dumps(out)
    assert SEAL_TEXT not in text and "EV-SEAL" not in text and "SEAL WORDING" not in text
    if privileged:
        assert PRIV_TEXT not in text and "EV-PRIV" not in text and "PRIV WORDING" not in text


# ------------------------------------------------------------------ registry


def test_registry_lists_the_analysis_tools():
    names = {t["name"] for t in tool_service.TOOL_DEFINITIONS}
    assert ANALYSIS_TOOLS <= names
    assert len(names) == len(tool_service.TOOL_DEFINITIONS)
    for t in ai_tools.TOOL_DEFINITIONS:
        assert t["inputSchema"]["type"] == "object" and t["description"]
    assert set(ai_tools.DISPATCHERS) == ANALYSIS_TOOLS


# ------------------------------------------------------------------ reads under ui / local_ai vs hosted_ai


def test_incident_brief_drops_privileged_material_for_hosted(w):
    ui = call(w, "get_incident_brief", {"incident": "incident:INC-1"})
    no_hidden(ui, privileged=False)
    assert {s["label"] for s in ui["sources"]} == {"EV-OPEN", "EV-OPEN2", "EV-PRIV"}
    assert {r["id"] for r in ui["relations"]} == {w["rel1"].id, w["rel2"].id}
    assert ui["counts"] == {"events": 3, "sources": 3, "relations": 2, "participants": 1}
    assert call(w, "get_incident_brief", {"incident": "INC-1"}, "local_ai") == ui

    hosted = call(w, "get_incident_brief", {"incident": "incident:INC-1"}, "hosted_ai")
    no_hidden(hosted)
    assert {s["label"] for s in hosted["sources"]} == {"EV-OPEN", "EV-OPEN2"}
    assert [r["id"] for r in hosted["relations"]] == [w["rel2"].id]
    assert hosted["counts"] == {"events": 3, "sources": 2, "relations": 1, "participants": 1}
    e2 = next(r for r in hosted["sections"]["during"] if r["ref"] == f"event:{w['e2'].id}")
    assert e2["account_count"] == 0 and hosted["truncated"] is False
    src = next(s for s in hosted["sources"] if s["label"] == "EV-OPEN")
    assert src["quote"] == "Access was suspended on 1 May." and src["anchor"] == f"anchor:{w['open_a'].id}"


def test_event_context_and_generic_not_found(w):
    e1 = f"event:{w['e1'].id}"
    ui = call(w, "get_event_context", {"event": e1})
    no_hidden(ui, privileged=False)
    assert ui["counts"]["accounts"] == 2 and len(ui["relations"]) == 1
    assert ui["claims"] == [{"ref": "claim:A1", "title": "Wrongful suspension of access", "role": "core"}]
    assert ui["incidents"][0]["ref"] == "incident:INC-1" and ui["propositions"][0]["ref"] == "prop:P1"
    hosted = call(w, "get_event_context", {"event": e1}, "hosted_ai")
    no_hidden(hosted)
    assert hosted["counts"] == {"accounts": 1, "competing_accounts": 0, "relations": 0}
    assert hosted["accounts"][0]["source"]["label"] == "EV-OPEN" and hosted["relations"] == []
    # Foreign, unknown, malformed and wrong-kind references all answer the same.
    for ref in (f"event:{w['ex'].id}", "event:999999", "event:abc", "claim:A1", "", None):
        assert call(w, "get_event_context", {"event": ref}, "hosted_ai") == NOT_FOUND


def test_issue_matrix_filters_evidence_steps_and_flags(w):
    ui = call(w, "get_issue_matrix", {"claim": "claim:A1"})
    el = ui["elements"][0]
    prop = el["propositions"][0]
    assert prop["counts"]["supports"] == 2
    steps = {s["ref"]: s for s in el["inferences"]}
    assert set(steps) == {"inference:I1", "inference:I2"}
    assert any(f["code"] == "undercut" for f in steps["inference:I2"]["flags"])

    hosted = call(w, "get_issue_matrix", {"claim": "A1", "element": f"element:{w['l1'].id}"}, "hosted_ai")
    no_hidden(hosted)
    el = hosted["elements"][0]
    prop = el["propositions"][0]
    assert prop["counts"] == {"supports": 1, "contradicts": 0, "context": 0}
    assert [u["label"] for u in prop["evidence"]["supports"]] == ["EV-OPEN"]
    assert [s["ref"] for s in el["inferences"]] == ["inference:I2"]
    assert el["inferences"][0]["flags"] == []
    assert call(w, "get_issue_matrix", {"claim": "claim:B9"}) == NOT_FOUND
    assert call(w, "get_issue_matrix", {"claim": "A1", "element": "element:999999"}) == NOT_FOUND


def test_paths_never_walk_a_hidden_bridge(w):
    args = {"from": f"event:{w['e1'].id}", "to": f"event:{w['e2'].id}", "families": ["timeline", "causal"]}
    ui = call(w, "find_relationship_paths", args)
    assert ui["paths"] and ui["paths"][0]["length"] == 1
    hosted = call(w, "find_relationship_paths", args, "hosted_ai")
    assert hosted["paths"] == [] and hosted["message"] and hosted["truncated"] is False
    no_hidden(hosted)
    # A privileged passage is a node for local work only.
    priv = {"from": f"anchor:{w['priv_a'].id}", "to": f"event:{w['e1'].id}"}
    assert call(w, "find_relationship_paths", priv, "local_ai")["paths"]
    assert call(w, "find_relationship_paths", priv, "hosted_ai") == NOT_FOUND
    assert call(w, "find_relationship_paths", {"from": f"anchor:{w['seal_a'].id}", "to": "claim:A1"}) == NOT_FOUND
    assert call(w, "find_relationship_paths", {"from": "claim:A1", "to": "incident:INC-1"})["paths"][0]["nodes"][0][
        "ref"] == "claim:A1"
    assert "error" in call(w, "find_relationship_paths", {**args, "families": ["nope"]})


def test_key_event_candidates_recompute_indicators(w):
    def degrees(out):
        return {r["event"]["ref"]: r["indicators"]["degree"] for r in out["rows"]}

    e1, e2, e3 = (f"event:{w[k].id}" for k in ("e1", "e2", "e3"))
    ui = call(w, "list_key_event_candidates", {"sort": "date"})
    assert degrees(ui) == {e1: 1, e2: 2, e3: 1}
    hosted = call(w, "list_key_event_candidates", {"sort": "date"}, "hosted_ai")
    no_hidden(hosted)
    assert degrees(hosted) == {e1: 0, e2: 1, e3: 1}
    assert hosted["total"] == 3 and hosted["truncated"] is False
    # All three share INC-1 with E1, so all touch A1 (E2 and E3 through the incident).
    only = call(w, "list_key_event_candidates", {"claim": "claim:A1", "limit": 1, "sort": "date"}, "hosted_ai")
    assert [r["event"]["ref"] for r in only["rows"]] == [e1] and only["total"] == 3 and only["truncated"] is True
    assert only["rows"][0]["issue_coverage"]["claims"] == ["claim:A1"]
    assert call(w, "list_key_event_candidates", {"incident": "incident:INC-9"}) == NOT_FOUND


def test_argument_proof_drops_steps_and_challenges_on_hidden_sources(w):
    ui = call(w, "get_argument_proof", {"claim": "claim:A1"})
    refs = {s["ref"]: s for s in ui["steps"]}
    assert set(refs) == {"inference:I1", "inference:I2"}
    assert refs["inference:I2"]["challenges"] and refs["inference:I2"]["flags"]
    hosted = call(w, "get_argument_proof", {"claim": "claim:A1"}, "hosted_ai")
    no_hidden(hosted)
    assert [s["ref"] for s in hosted["steps"]] == ["inference:I2"]
    assert hosted["steps"][0]["challenges"] == [] and hosted["steps"][0]["flags"] == []
    assert hosted["steps"][0]["groups"][0]["premises"][0]["label"].startswith("EV-OPEN")
    assert call(w, "get_argument_proof", {"inference": "inference:I1"}, "hosted_ai") == NOT_FOUND
    assert call(w, "get_argument_proof", {"inference": "I99"}, "hosted_ai") == NOT_FOUND
    assert "error" in call(w, "get_argument_proof", {"claim": "A1", "inference": "I2"})


def test_compare_source_statements(w):
    a, b = f"anchor:{w['open_a'].id}", f"anchor:{w['priv_a'].id}"
    ui = call(w, "compare_source_statements", {"a": a, "b": b}, "local_ai")
    assert ui["a"]["quote"] == "Access was suspended on 1 May." and ui["b"]["quote"] == PRIV_TEXT
    assert ui["shared_events"] == [{"ref": f"event:{w['e1'].id}", "description": "Access suspended",
                                    "date_label": w["e1"].date_label}]
    assert ui["a"]["uses"] and ui["a"]["text_status"] == "not_processed"
    assert call(w, "compare_source_statements", {"a": a, "b": b}, "hosted_ai") == NOT_FOUND
    assert call(w, "compare_source_statements", {"a": a, "b": f"anchor:{w['seal_a'].id}"}) == NOT_FOUND
    assert call(w, "compare_source_statements", {"a": a, "b": "anchor:999999"}) == NOT_FOUND
    assert "error" in call(w, "compare_source_statements", {"a": a, "b": a})


# ------------------------------------------------------------------ propose_graph_suggestion


def candidate(w, anchor, key):
    return {
        "kind": "event_relation",
        "payload": {"from_event": f"event:{w['e1'].id}", "to_event": f"event:{w['e3'].id}",
                    "relation_type": "precedes"},
        "rationale": "Both passages mention the access dispute.",
        "unresolved_questions": ["What connects these events, if anything?"],
        "citations": [{"ref": anchor, "role": "describes"}],
        "idempotency_key": key,
    }


def test_propose_graph_suggestion_stores_a_candidate_and_nothing_else(w):
    relations = EventRelation.objects.count()
    out = tool_service.dispatch_tool(
        "propose_graph_suggestion", candidate(w, f"anchor:{w['open_a'].id}", "k1"), user=w["user"], proceeding=w["x1"],
        destination="hosted_ai", run_id="run-x", provider_name="fake", model_id="fake-1",
    )
    assert out["created"] is True
    assert out["suggestion"]["status"] == "proposed" and out["suggestion"]["citations_ok"] is True
    s = GraphSuggestion.objects.get(local_id=out["suggestion"]["local_id"])
    assert (s.origin, s.destination, s.run_id, s.provider_name, s.model_id) == (
        "ai", "hosted_ai", "run-x", "fake", "fake-1")
    assert EventRelation.objects.count() == relations and s.accepted_id is None

    again = call(w, "propose_graph_suggestion", candidate(w, f"anchor:{w['open_a'].id}", "k1"), "hosted_ai")
    assert again["created"] is False and GraphSuggestion.objects.count() == 1

    # A privileged citation under hosted_ai is a problem with the same text as an unknown one.
    priv = call(w, "propose_graph_suggestion", candidate(w, f"anchor:{w['priv_a'].id}", "k2"), "hosted_ai")
    unknown = call(w, "propose_graph_suggestion", candidate(w, "anchor:999999", "k3"), "hosted_ai")
    assert priv["suggestion"]["citations_ok"] is False and priv["suggestion"]["problems"]
    assert [p["message"] for p in priv["suggestion"]["problems"]] != []
    assert {p["code"] for p in priv["suggestion"]["problems"]} == {p["code"] for p in unknown["suggestion"]["problems"]}
    no_hidden(priv)
    assert "error" in call(w, "propose_graph_suggestion", {"kind": "event_relation", "payload": "x"}, "hosted_ai")


# ------------------------------------------------------------------ runs


@pytest.fixture
def run_sync(monkeypatch):
    """The worker task runs synchronously when the request's transaction commits."""
    monkeypatch.setattr(suggestion_runs, "enqueue", suggestion_runs.execute)


def _fake_anthropic(monkeypatch, rounds):
    """Install a fake ``anthropic`` SDK. ``rounds``: list of callables(kwargs) -> response. Returns sent payloads."""
    sent: list[str] = []
    state = {"n": 0}

    def create(**kwargs):
        sent.append(json.dumps(kwargs.get("messages"), default=str))
        fn = rounds[min(state["n"], len(rounds) - 1)]
        state["n"] += 1
        return fn(kwargs)

    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(
        Anthropic=lambda **kw: SimpleNamespace(messages=SimpleNamespace(create=create))))
    monkeypatch.setenv("TEST_ANTHROPIC_KEY", "fake-key")
    return sent


def _hosted_profile():
    return AiProfile.objects.create(name="Fake Claude", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                    model_id="fake-model", api_key_env="TEST_ANTHROPIC_KEY", supports_tools=True,
                                    is_default=True)


def _tool_use(i, c):
    return SimpleNamespace(type="tool_use", id=f"tu_{i}", name="propose_graph_suggestion", input=c)


def _start(w, django_capture_on_commit_callbacks, body):
    with django_capture_on_commit_callbacks(execute=True):
        resp = w["client"].post("/api/proceedings/X1/analysis/suggestion-runs", body, format="json")
    return resp


def test_run_with_fake_adapter_creates_two_suggestions(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    profile = _hosted_profile()
    good = candidate(w, f"anchor:{w['open_a'].id}", "run-good")
    bad = candidate(w, "anchor:999999", "run-bad")
    sent = _fake_anthropic(monkeypatch, [
        lambda kw: SimpleNamespace(content=[_tool_use(1, good), _tool_use(2, bad)]),
        lambda kw: SimpleNamespace(content=[SimpleNamespace(type="text", text="Two candidates proposed.")]),
    ])
    resp = _start(w, django_capture_on_commit_callbacks,
                  {"profile_id": profile.id, "scope": {"kind": "claim", "id": "A1"}, "instructions": "Focus on May."})
    assert resp.status_code == 202, resp.content
    body = resp.json()
    assert body["status"] == "queued" and body["profile"] == {"id": profile.id, "name": "Fake Claude",
                                                             "destination": "hosted_ai"}
    assert body["scope"] == {"kind": "claim", "id": "A1"} and body["finished_at"] is None

    detail = w["client"].get(f"/api/proceedings/X1/analysis/suggestion-runs/{body['run_id']}").json()
    assert detail["status"] == "done" and detail["created_count"] == 2 and detail["error"] == ""
    assert detail["finished_at"] is not None
    made = GraphSuggestion.objects.filter(run_id=body["run_id"]).order_by("id")
    assert [s.citations_ok for s in made] == [True, False] and made[1].problems
    assert {s.status for s in made} == {"proposed"} and {s.destination for s in made} == {"hosted_ai"}
    assert all(s.provider_name == "Fake Claude" and s.model_id == "fake-model" for s in made)
    # The prompt is scoped and hosted-safe: no privileged or sealed text was ever sent.
    everything = "\n".join(sent)
    assert "Focus on May." in everything and "claim:A1" in everything
    assert PRIV_TEXT not in everything and "EV-PRIV" not in everything and SEAL_TEXT not in everything
    listed = w["client"].get("/api/proceedings/X1/analysis/suggestion-runs").json()["results"]
    assert [r["run_id"] for r in listed] == [body["run_id"]]


def test_interrupted_run_keeps_what_it_proposed(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    profile = _hosted_profile()
    good = candidate(w, f"anchor:{w['open_a'].id}", "run-1")

    def boom(kw):
        raise RuntimeError("connection reset")

    _fake_anthropic(monkeypatch, [lambda kw: SimpleNamespace(content=[_tool_use(1, good)]), boom])
    resp = _start(w, django_capture_on_commit_callbacks,
                  {"profile_id": profile.id, "scope": {"kind": "event", "id": w["e1"].id}})
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert run.status == "failed" and run.created_count == 1 and "connection reset" in run.error
    assert GraphSuggestion.objects.filter(run_id=run.run_id, status="proposed").count() == 1
    # Re-running a finished run does nothing.
    suggestion_runs.execute(run.run_id)
    run.refresh_from_db()
    assert run.status == "failed" and run.created_count == 1


def test_run_status_transitions(w, monkeypatch, django_capture_on_commit_callbacks):
    profile = _hosted_profile()
    seen = []

    def answer(self, profile, *, user, proceeding, question, passages, run_id, allowed_tools=None):
        assert set(allowed_tools) == ANALYSIS_TOOLS
        seen.append(SuggestionRun.objects.get(run_id=run_id).status)
        assert "PRIV" not in question and all(p["label"] != "EV-PRIV" for p in passages)
        return "No candidates."

    monkeypatch.setattr(providers.AnthropicAdapter, "answer", answer)
    monkeypatch.setenv("TEST_ANTHROPIC_KEY", "fake-key")
    queued = []
    monkeypatch.setattr(suggestion_runs, "enqueue", queued.append)
    resp = _start(w, django_capture_on_commit_callbacks,
                  {"profile_id": profile.id, "scope": {"kind": "incident", "id": "INC-1"}})
    run_id = resp.json()["run_id"]
    assert queued == [run_id] and SuggestionRun.objects.get(run_id=run_id).status == "queued"
    suggestion_runs.execute(run_id)
    run = SuggestionRun.objects.get(run_id=run_id)
    assert seen == ["running"] and run.status == "done" and run.created_count == 0


def test_local_profile_json_answer_and_destination(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    profile = AiProfile.objects.create(name="Fake local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       base_url="http://127.0.0.1:9", model_id="fake")
    prompts = []

    def answer(self, profile, *, user, proceeding, question, passages, run_id, allowed_tools=None):
        assert set(allowed_tools) == ANALYSIS_TOOLS
        prompts.append(question)
        return "Here you go:\n" + json.dumps([candidate(w, f"anchor:{w['priv_a'].id}", "local-1")])

    monkeypatch.setattr(providers.LocalCompatibleAdapter, "answer", answer)
    resp = _start(w, django_capture_on_commit_callbacks,
                  {"profile_id": profile.id, "scope": {"kind": "event", "id": f"event:{w['e1'].id}"}})
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert run.status == "done" and run.created_count == 1 and run.destination == "local_ai"
    s = GraphSuggestion.objects.get(run_id=run.run_id)
    # Local AI may use the privileged passage; it never falls back to a hosted destination.
    assert s.destination == "local_ai" and s.citations_ok is True
    assert "PRIV WORDING" in prompts[0]


def test_run_errors(w, django_capture_on_commit_callbacks):
    client = w["client"]
    resp = client.post("/api/proceedings/X1/analysis/suggestion-runs", {"scope": {"kind": "claim", "id": "A1"}},
                       format="json")
    assert resp.status_code == 400 and "without AI" in resp.json()["detail"]
    off = AiProfile.objects.create(name="Off", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                   model_id="m", enabled=False)
    assert client.post("/api/proceedings/X1/analysis/suggestion-runs", {"scope": {"kind": "claim", "id": "A1"}},
                       format="json").status_code == 400
    assert client.post("/api/proceedings/X1/analysis/suggestion-runs",
                       {"profile_id": off.id, "scope": {"kind": "claim", "id": "A1"}}, format="json").status_code == 400
    profile = _hosted_profile()
    generic = {"detail": "No such record in this proceeding."}
    for scope in ({"kind": "event", "id": w["ex"].id}, {"kind": "claim", "id": "B1"}, {"kind": "incident", "id": "X"}):
        resp = client.post("/api/proceedings/X1/analysis/suggestion-runs", {"profile_id": profile.id, "scope": scope},
                           format="json")
        assert resp.status_code == 404 and resp.json() == generic
    assert client.post("/api/proceedings/X1/analysis/suggestion-runs",
                       {"profile_id": profile.id, "scope": {"kind": "party", "id": 1}}, format="json").status_code == 400
    other = SuggestionRun.objects.create(proceeding=w["x2"], run_id="sg-other", profile=profile,
                                         destination="hosted_ai", scope={"kind": "event", "id": w["ex"].id},
                                         created_by=w["user"])
    assert client.get(f"/api/proceedings/X1/analysis/suggestion-runs/{other.run_id}").json() == generic
    assert client.get("/api/proceedings/X1/analysis/suggestion-runs/sg-none").status_code == 404
    assert client.get("/api/proceedings/ZZ/analysis/suggestion-runs").status_code == 404


def test_run_offers_and_runs_only_the_analysis_tools(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    profile = _hosted_profile()
    good = candidate(w, f"anchor:{w['open_a'].id}", "allow-1")
    offered: list[list[str]] = []
    replies: list = []

    def first(kw):
        offered.append([t["name"] for t in kw.get("tools") or []])
        return SimpleNamespace(content=[
            SimpleNamespace(type="tool_use", id="tu_law", name="search_case_law", input={"query": "access"}),
            SimpleNamespace(type="tool_use", id="tu_leg", name="search_legislation", input={"query": "access"}),
            SimpleNamespace(type="tool_use", id="tu_case", name="search_case", input={"query": "access"}),
            _tool_use(4, good),
        ])

    def second(kw):
        replies.extend(kw["messages"][-1]["content"])
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="One candidate proposed.")])

    _fake_anthropic(monkeypatch, [first, second])
    ran: list[str] = []
    real = tool_service.dispatch_tool

    def spy(name, arguments, **kwargs):
        ran.append(name)
        return real(name, arguments, **kwargs)

    monkeypatch.setattr(tool_service, "dispatch_tool", spy)
    resp = _start(w, django_capture_on_commit_callbacks,
                  {"profile_id": profile.id, "scope": {"kind": "claim", "id": "A1"}})
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert run.status == "done" and run.created_count == 1
    assert set(offered[0]) == ANALYSIS_TOOLS and len(offered[0]) == len(ANALYSIS_TOOLS)
    # The scope brief and the proposal ran; case-law, legislation and ordinary search were refused, never run.
    assert ran == ["get_issue_matrix", "propose_graph_suggestion"]
    refused = {r["tool_use_id"]: json.loads(r["content"]) for r in replies}
    for tu, name in (("tu_law", "search_case_law"), ("tu_leg", "search_legislation"), ("tu_case", "search_case")):
        assert refused[tu] == {"error": f"The tool {name!r} is not available in this run."}
    assert "suggestion" in refused["tu_4"]


def test_hosted_proof_excludes_marked_anchor(w, monkeypatch):
    from caseorg_core.review import policy

    marked = w["open_a"].pk
    monkeypatch.setattr(policy, "anchor_blocked", lambda a, dest: dest == policy.HOSTED_AI and a.pk == marked)
    brief = call(w, "get_issue_matrix", {"claim": "claim:A1"}, destination="hosted_ai")
    assert "claim:A1" in str(brief)
    assert f"anchor:{marked}" not in str(brief)
    assert "Access was suspended on 1 May." not in str(brief)


@pytest.mark.parametrize("kind", ["claim", "incident", "event"])
def test_local_structured_graph_candidates(w, monkeypatch, run_sync, django_capture_on_commit_callbacks, kind):
    profile = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       model_id="qwen3.5:4b-q4_K_M", supports_tools=True)
    key = {"claim": "A1", "event": str(w["e1"].id), "incident": "INC-1"}[kind]
    target = f"{kind}:{key}"

    def complete(self, profile, system, prompt, **options):
        assert target in prompt and target in json.dumps(options["json_schema"])
        choices = [{"kind": "search_term", "payload": {"term": "Access", "target": ref}}
                   for ref in ("claim:INVENTED", target, target)]
        choices.append({"kind": "search_term", "payload": {"term": "NOT IN BRIEF", "target": target}})
        if kind == "event":
            choices.insert(0, {"kind": "incident_link", "payload": {"incident": "incident:INC-1", "event": target}})
        return json.dumps(choices)

    monkeypatch.setattr(providers.LocalCompatibleAdapter, "complete", complete)
    resp = _start(w, django_capture_on_commit_callbacks,
                  {"profile_id": profile.id, "scope": {"kind": kind, "id": key}})
    assert resp.status_code == 202, resp.content
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert (run.status, run.created_count) == ("done", 1), run.error
    assert GraphSuggestion.objects.get(run_id=run.run_id).payload["target"] == target


def test_bad_candidates_are_not_an_empty_success(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):
    profile = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       model_id="qwen3.5:4b-q4_K_M")
    monkeypatch.setattr(providers.LocalCompatibleAdapter, "complete",
                        lambda *a, **kw: '[{"kind":"search_term","payload":{"target":"claim:A1"}}]')
    resp = _start(w, django_capture_on_commit_callbacks,
                  {"profile_id": profile.id, "scope": {"kind": "claim", "id": "A1"}})
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert run.status == "failed" and "could not be matched" in run.error
    assert not GraphSuggestion.objects.filter(run_id=run.run_id).exists()


def test_local_facts_use_only_the_selected_passage():
    from .services import local_candidates

    record = {"ref": "claim:A1", "evidence": [
        {"anchor": "anchor:2", "quote": "The request is pending."},
        {"anchor": "anchor:3"}]}
    refs, quotes = local_candidates.references(record)
    raw = {"kind": "proposition", "source": "anchor:2", "payload": {"claim": "claim:A1", "text": "Refused"}}
    checked = local_candidates.grounded(raw, refs, quotes, record)
    assert checked["payload"]["text"] == "The request is pending."
    assert checked["citations"] == [{"ref": "anchor:2", "role": "describes"}]
    assert local_candidates.grounded({**raw, "source": "anchor:3"}, refs, quotes, record) is None
    assert local_candidates.grounded({**raw, "payload": {"claim": "claim:A9"}}, refs, quotes, record) is None


def test_long_sentences_are_not_search_terms():
    from .services import local_candidates

    sentence = "The contractor was told to leave the site."
    record = {"ref": "claim:A1", "text": sentence}
    raw = {"kind": "search_term", "payload": {"term": sentence, "target": "claim:A1"}}
    assert local_candidates.grounded(raw, {"claim:A1"}, {}, record) is None

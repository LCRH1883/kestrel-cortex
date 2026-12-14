"""Reviewed search terms, deterministic rules and the end-to-end check.

End to end: approve only one of several suggestions; with every AI profile disabled, the accepted record and the
accepted term are found by ordinary search (search.service.search) and rejected or unreviewed candidates are not.
"""

import pytest

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_core.chronology.models import Event, EventAccount, EventLink
from caseorg_core.citations.seed import ev0042_anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.search import service

from . import seed as analysis_seed
from .models import GraphSuggestion, SearchTerm, SourceOriginGroup
from .services import search_terms, suggestion_rules
from .services.suggestions import propose

TERMS = "/api/proceedings/{code}/analysis/search-terms"
RULES = "/api/proceedings/{code}/analysis/suggestions/rules"
SUGGESTIONS = "/api/proceedings/{code}/analysis/suggestions"
REVIEW = "/api/proceedings/{code}/analysis/suggestions/{sg}/review"
NOT_FOUND = {"detail": "No such record in this proceeding."}


@pytest.fixture
def sw(world):  # noqa: F811 - fixture reuse
    analysis_seed.seed(world["user"])
    world["anchor"] = ev0042_anchor()
    world["memo"] = Event.objects.get(is_synthetic=True, description=analysis_seed.MEMO_TEXT)
    world["meeting"] = Event.objects.get(is_synthetic=True, description=analysis_seed.MEETING_TEXT)
    return world


def term_hits(world, q, proceeding=None):
    res = service.search(world["user"], proceeding or world["C1"], q)
    return [h for h in res["results"] if h["kind"] == "analysis_term"], res


def c1_event(world, description, **fields) -> Event:
    event = Event.objects.create(description=description, precision=fields.pop("precision", "unknown"),
                                 created_by=world["user"], is_synthetic=True, **fields)
    EventLink.objects.create(event=event, proceeding=world["C1"])
    return event


# ------------------------------------------------------------------ end to end


def test_exit_accept_one_of_several_found_offline_rejected_never(sw, monkeypatch):
    from caseorg_core.ai.models import AiProfile
    from caseorg_core.ai.services import providers

    client, c1 = sw["client"], sw["C1"]
    AiProfile.objects.create(name="synthetic-local", kind=AiProfile.Kind.LOCAL_OLLAMA, model_id="fixture",
                             base_url="http://127.0.0.1:9", enabled=True)
    AiProfile.objects.update(enabled=False)
    assert not AiProfile.objects.filter(enabled=True).exists()

    def no_model(*a, **k):
        raise AssertionError("ordinary search must not reach a model")

    monkeypatch.setattr(providers, "adapter_for", no_model)

    inspection = c1_event(sw, "Weekly site coordination meeting follow-up.")
    candidates = [
        {"kind": "search_term", "payload": {"term": "quillwork huddle", "kind": "alias",
                                            "target": f"event:{sw['meeting'].id}"}},
        {"kind": "search_term", "payload": {"term": "zephyr notice", "kind": "synonym",
                                            "target": f"event:{sw['memo'].id}"}},
        {"kind": "search_term", "payload": {"term": "marigold check", "kind": "tag",
                                            "target": f"event:{inspection.id}"}},
        {"kind": "event", "payload": {"description": "Crane permit for the Harbourview balcony was posted.",
                                      "date": {"precision": "month", "date_start": "2024-05-01"}},
         "citations": [{"ref": f"anchor:{sw['anchor'].id}", "role": "describes"}]},
        {"kind": "event", "payload": {"description": "Tarpaulin delivery for the Harbourview balcony arrived.",
                                      "date": {"precision": "month", "date_start": "2024-05-01"}},
         "citations": [{"ref": f"anchor:{sw['anchor'].id}", "role": "describes"}]},
    ]
    ids = []
    for c in candidates:
        resp = client.post(SUGGESTIONS.format(code="C1"), c, format="json")
        assert resp.status_code == 201, resp.content
        ids.append((resp.json()["local_id"], resp.json()["revision"]))
    (t_ok, r1), (t_rej, r2), (t_open, _), (e_ok, r4), (e_rej, r5) = ids

    def act(local_id, revision, action, note=None):
        body = {"revision": revision, "action": action, **({"note": note} if note else {})}
        resp = client.post(REVIEW.format(code="C1", sg=local_id), body, format="json")
        assert resp.status_code == 200, resp.content
        return resp.json()

    accepted_term = act(t_ok, r1, "accept")
    act(t_rej, r2, "reject", "Nobody uses this name.")
    accepted_event = act(e_ok, r4, "accept")
    act(e_rej, r5, "reject", "Not in the passage.")
    assert accepted_term["accepted"]["kind"] == "search_term"
    statuses = dict(GraphSuggestion.objects.filter(proceeding=c1, local_id__in=[i for i, _ in ids])
                    .values_list("local_id", "status"))
    assert statuses == {t_ok: "accepted", t_rej: "rejected", t_open: "proposed", e_ok: "accepted",
                        e_rej: "rejected"}

    # The accepted term finds its target; the hit is the target, not the suggestion.
    hits, res = term_hits(sw, "quillwork huddle")
    assert [(h["target_kind"], h["target_id"]) for h in hits] == [("event", sw["meeting"].id)]
    assert hits[0]["url"] == f"/c/C1/chronology?event={sw['meeting'].id}" and not res["provider_errors"]
    assert term_hits(sw, "quillwork")[0]  # prefix of the phrase
    # Rejected and unreviewed candidates are not search terms.
    for q in ("zephyr notice", "marigold check"):
        hits, res = term_hits(sw, q)
        assert hits == [] and res["total"] == 0, q
    # The accepted event is found by ordinary search; the rejected one is nowhere.
    res = service.search(sw["user"], c1, "crane permit")
    assert any(h["kind"] == "event" and h["id"] == accepted_event["accepted"]["id"] for h in res["results"])
    assert service.search(sw["user"], c1, "tarpaulin")["total"] == 0
    # Seeded: the hand-added "site meeting" term finds the routine meeting; rejected SG4 is never found.
    hits, _ = term_hits(sw, "site meeting")
    assert [h["target_id"] for h in hits] == [sw["meeting"].id]
    assert term_hits(sw, "membrane standup")[1]["total"] == 0


# ------------------------------------------------------------------ provider scope


def test_term_hidden_with_its_target_and_never_crosses_proceedings(sw):
    c1, c2 = sw["C1"], sw["C2"]
    temp = c1_event(sw, "Temporary synthetic scaffold note.")
    term = search_terms.add_term(proceeding=c1, user=sw["user"], term="Vellichor ladder", kind="alias",
                                 target=f"event:{temp.id}")
    assert [h["id"] for h in term_hits(sw, "vellichor")[0]] == [term.id]
    assert term_hits(sw, "vellichor", c2)[0] == []
    # An evidence-item target disappears with its grant.
    item_term = search_terms.add_term(proceeding=c1, user=sw["user"], term="Pending email", kind="tag",
                                      target="item:EV-0042")
    assert [h["target_kind"] for h in term_hits(sw, "pending email")[0]] == ["item"]
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-0042", proceeding=c1).update(
        status=UseGrant.Status.REVOKED)
    assert term_hits(sw, "pending email")[0] == []
    rows = sw["client"].get(TERMS.format(code="C1")).json()
    assert item_term.id not in [r["id"] for r in rows]
    resp = sw["client"].delete(f"{TERMS.format(code='C1')}/{item_term.id}")
    assert resp.status_code == 404 and resp.json() == NOT_FOUND
    # An event removed from the proceeding takes its term out of search and the list.
    EventLink.objects.filter(event=temp, proceeding=c1).delete()
    assert term_hits(sw, "vellichor")[0] == []
    assert term.id not in [r["id"] for r in sw["client"].get(TERMS.format(code="C1")).json()]


# ------------------------------------------------------------------ API


def test_search_terms_api_crud_and_errors(sw):
    client, url = sw["client"], TERMS.format(code="C1")
    rows = client.get(url).json()
    seeded = next(r for r in rows if r["term"] == "site meeting")
    assert seeded["target"]["kind"] == "event" and seeded["target"]["id"] == sw["meeting"].id
    assert seeded["suggestion"] is None and seeded["kind"] == "alias"
    assert seeded["target"]["href"] == f"/c/C1/chronology?event={sw['meeting'].id}"

    resp = client.post(url, {"term": "  stop   instruction ", "kind": "synonym", "target": "prop:P2",
                             "note": "Plaintiff's wording."}, format="json")
    assert resp.status_code == 201, resp.content
    row = resp.json()
    assert row["term"] == "stop instruction" and row["target"]["kind"] == "prop"
    assert row["target"]["href"] == "/c/C1/analysis/matrix?proposition=P2"
    dup = client.post(url, {"term": "Stop instruction", "target": "prop:P2"}, format="json")
    assert dup.status_code == 409 and dup.json()["code"] == "duplicate"
    for target in ("event:999999", f"event:{_c2_only_event(sw).id}", "prop:P99", "item:EV-0901"):
        resp = client.post(url, {"term": "x", "target": target}, format="json")
        assert resp.status_code == 404 and resp.json() == NOT_FOUND, target
    assert client.post(url, {"term": "x", "target": "nonsense"}, format="json").status_code == 400
    assert client.post(url, {"term": "", "target": "prop:P2"}, format="json").status_code == 400
    for target in ("incident:INC-1", "claim:A12", "inference:I1", "item:EV-0043"):
        resp = client.post(url, {"term": f"t {target}", "target": target}, format="json")
        assert resp.status_code == 201, (target, resp.content)

    assert client.delete(f"{url}/{row['id']}").status_code == 204
    assert not SearchTerm.objects.filter(id=row["id"]).exists()
    # Another proceeding's term and an unknown proceeding answer the generic 404.
    other = SearchTerm.objects.create(proceeding=sw["C2"], term="c2 only", target_kind="event",
                                      target_id=_c2_only_event(sw).id, created_by=sw["user"])
    resp = client.delete(f"{url}/{other.id}")
    assert resp.status_code == 404 and resp.json() == NOT_FOUND
    assert client.get(TERMS.format(code="NOPE")).status_code == 404


def _c2_only_event(world) -> Event:
    return Event.objects.filter(links__proceeding=world["C2"]).exclude(links__proceeding=world["C1"]).first()


# ------------------------------------------------------------------ rules


def test_rule_candidates(sw):
    c1 = sw["C1"]
    found = suggestion_rules.candidates(c1)
    shared = {c["idempotency_key"]: c for c in found["shared_passage"]}
    stop = Event.objects.get(description__startswith=analysis_seed.STOP_PREFIX)
    pending = Event.objects.get(description__startswith=analysis_seed.PENDING_PREFIX)
    invoice = Event.objects.get(description__startswith="Harbour Supply Co. invoiced")
    lo, hi = sorted((stop.id, invoice.id))
    c = shared[f"rule:shared_passage:event:{lo}-event:{hi}"]
    assert c["payload"] == {"from_event": f"event:{stop.id}", "to_event": f"event:{invoice.id}",
                            "relation_type": "precedes"}
    assert c["unresolved_questions"] == [suggestion_rules.SHARED_QUESTION]
    assert all(x["role"] == "describes" for x in c["citations"])
    # Already related (contributed-to): no candidate.
    lo, hi = sorted((stop.id, pending.id))
    assert f"rule:shared_passage:event:{lo}-event:{hi}" not in shared

    # SO2 covers the forward and its reply; identical bytes (memo and attachment) are already counted once.
    pair = {"item:EV-0094", "item:EV-0097"}
    assert not any(set(c["payload"]["items"]) == pair for c in found["origin_candidates"])
    assert not any("item:EV-0095" in c["payload"]["items"] for c in found["origin_candidates"])
    SourceOriginGroup.objects.filter(proceeding=c1, local_id="SO2").delete()
    [c] = [c for c in suggestion_rules.candidates(c1)["origin_candidates"] if set(c["payload"]["items"]) == pair]
    assert c["kind"] == "common_origin" and c["idempotency_key"].startswith("rule:origin_candidates:quote:")
    assert "may quote it" in c["payload"]["basis"] and c["citations"] == []

    assert found["undated_with_wording"] == []
    undated = c1_event(sw, "A neighbour heard the crew mention a restart.")
    acc = EventAccount.objects.create(event=undated, precision="unknown", date_text="sometime after the stop",
                                      anchor=ev0042_anchor(), created_by=sw["user"])
    EventAccount.objects.create(event=undated, precision="unknown", date_text="no passage", created_by=sw["user"])
    [c] = suggestion_rules.candidates(c1)["undated_with_wording"]
    assert c["idempotency_key"] == f"rule:undated_with_wording:account:{acc.id}"
    assert c["payload"]["date"] == {"precision": "unknown", "date_text": "sometime after the stop"}
    # A hidden passage takes its candidates away.
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-0042", proceeding=c1).update(
        status=UseGrant.Status.REVOKED)
    assert suggestion_rules.candidates(c1)["undated_with_wording"] == []


def test_run_rules_twice_creates_nothing_new(sw):
    client = sw["client"]
    first = client.post(RULES.format(code="C1"))
    assert first.status_code == 200, first.content
    rules = {r["name"]: r for r in first.json()["rules"]}
    assert set(rules) == {"shared_passage", "origin_candidates", "undated_with_wording", "invoice_receipt"}
    assert rules["shared_passage"]["created"] >= 1 and rules["shared_passage"]["label"] == "Shared passage"
    total = sum(r["created"] for r in rules.values())
    stored = GraphSuggestion.objects.filter(proceeding=sw["C1"], origin="rule")
    assert stored.count() == total and all(s.status == "proposed" and s.destination == "ui" for s in stored)
    assert all(s.rule in rules and s.idempotency_key.startswith(f"rule:{s.rule}:") for s in stored)
    assert all(s.citations_ok and not s.problems for s in stored.filter(rule="shared_passage"))
    second = client.post(RULES.format(code="C1")).json()["rules"]
    assert all(r["created"] == 0 for r in second)
    assert {r["name"]: r["existing"] for r in second} == {n: r["created"] for n, r in rules.items()}
    assert GraphSuggestion.objects.filter(proceeding=sw["C1"], origin="rule").count() == total
    assert client.post(RULES.format(code="NOPE")).status_code == 404


def test_rejected_rule_suggestion_is_not_proposed_again(sw):
    c1, user = sw["C1"], sw["user"]
    [c] = suggestion_rules.candidates(c1)["shared_passage"][:1]
    s, created = propose(c1, user, c, origin="rule", rule="shared_passage")
    assert created
    s.status = GraphSuggestion.Status.REJECTED
    s.save(update_fields=["status"])
    result = {r["name"]: r for r in suggestion_rules.run(c1, user)["rules"]}
    assert result["shared_passage"]["existing"] >= 1
    assert GraphSuggestion.objects.get(id=s.id).status == "rejected"
    assert GraphSuggestion.objects.filter(proceeding=c1, idempotency_key=c["idempotency_key"]).count() == 1

"""Key events: structural indicators on the event-only metric projection, and the separate priority review.

Pure-function tests use known graphs (path, star, two triangles joined by a bridge, parallel links). The DB world is
built here (no seed data):

- K1, K2: two proceedings. EV-S is permitted in both; EV-B is permitted in both but sealed for K2.
- H "Routine site meeting" (K1) precedes N1..N5 (K1): the high-degree generic event.
- M "Stop-work notice served" (K1): one relation to N1; proposition P1 is about M and supports the disputed
  element "Notice given" of A12. The user marks M high priority: degree ranking and priority differ.
- X, Y (K1, K2): both described by the sealed EV-B passage (a source link only K1 may see); relation X -> Y rests
  on the sealed passage too. In K2 (and K2 strict with K1 compared) X and Y are unconnected.
- S1 (K1), S2 (K2): both described by the shared EV-S passage; INC-1 (K1) contains S1 and H.
"""

import hashlib
import json
from datetime import date

import networkx as nx
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import Event, EventAccount, EventLink, EventRelation, EventRole, RelationSource
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction

from .models import ElementProposition, FactualProposition, Incident, IncidentEvent, KeyEventReview, LegalElement
from .services import metrics

PASSWORD = "a-long-test-password"
GENERIC = {"detail": "No such record in this proceeding."}
BANNED = ("important", "strong", "decisive", "key event", "proved", "weight of")


# ------------------------------------------------------------------ pure graph math


def test_path_p5_indicators():
    G = nx.path_graph(5)  # 0-1-2-3-4
    ind = metrics.indicators(G)
    # Normalised betweenness = shortest paths through v / ((n-1)(n-2)/2) = pairs / 6.
    assert ind[2]["betweenness"] == round(4 / 6, 3)  # (0,3) (0,4) (1,3) (1,4)
    assert ind[1]["betweenness"] == ind[3]["betweenness"] == 0.5  # 3 pairs each
    assert ind[0]["betweenness"] == ind[4]["betweenness"] == 0.0
    assert {n for n, v in ind.items() if v["articulation"]} == {1, 2, 3}
    assert [ind[n]["degree"] for n in range(5)] == [1, 2, 2, 2, 1]
    assert all(v["component"] == {"id": 1, "size": 5} for v in ind.values())


def test_star_indicators():
    G = nx.star_graph(5)  # centre 0, leaves 1..5
    ind = metrics.indicators(G)
    assert ind[0]["betweenness"] == 1.0 and ind[0]["degree"] == 5 and ind[0]["articulation"] is True
    assert all(ind[n]["betweenness"] == 0.0 and not ind[n]["articulation"] and ind[n]["degree"] == 1
               for n in range(1, 6))


def test_two_triangles_joined_by_a_bridge():
    G = nx.Graph([(0, 1), (1, 2), (0, 2), (3, 4), (4, 5), (3, 5), (2, 3)])
    ind = metrics.indicators(G)
    assert {n for n, v in ind.items() if v["articulation"]} == {2, 3}
    # Bridge endpoints: 2 lies on the 6 shortest paths {0,1} x {3,4,5}; n=6 -> divide by 10.
    assert ind[2]["betweenness"] == ind[3]["betweenness"] == 0.6
    assert ind[0]["betweenness"] == 0.0
    # Remove the bridge: two components, numbered by their smallest member.
    G.remove_edge(2, 3)
    ind = metrics.indicators(G)
    assert ind[0]["component"] == {"id": 1, "size": 3} and ind[5]["component"] == {"id": 2, "size": 3}
    assert not any(v["articulation"] for v in ind.values())


def test_parallel_links_collapse_into_one_edge():
    links = [
        (1, 2, "relation", "Caused", ["rel:7"]),
        (2, 1, "relation", "Precedes", ["rel:8"]),
        (1, 2, "source", "Both cite EV-1 p. 5", ["acc:3", "acc:4"]),
        (2, 3, "relation", "Precedes", ["rel:9"]),
        (4, 4, "relation", "self", ["rel:10"]),
    ]
    G, pair_links, collapsed = metrics.collapse(links)
    G.add_nodes_from([1, 2, 3, 4])
    assert G.number_of_edges() == 2 and collapsed == 2
    assert [x["edge_ids"] for x in pair_links[(1, 2)]] == [["rel:7"], ["rel:8"], ["acc:3", "acc:4"]]
    ind = metrics.indicators(G)
    assert ind[1]["degree"] == 1 and ind[2]["degree"] == 2 and ind[2]["articulation"] is True
    assert ind[4] == {"degree": 0, "betweenness": 0.0, "articulation": False, "component": {"id": 2, "size": 1}}


def test_empty_and_tiny_graphs():
    assert metrics.indicators(nx.Graph()) == {}
    G = nx.Graph([(1, 2)])
    ind = metrics.indicators(G)
    assert ind[1]["betweenness"] == 0.0 and not ind[1]["articulation"]


# ------------------------------------------------------------------ DB world


def _source(user, label: str, grants: list[Proceeding]):
    sha = hashlib.sha256(label.encode()).hexdigest()
    blob = Blob.objects.create(sha256=sha, size=10, media_type="application/pdf", relative_path=f"t/{sha}")
    item = EvidenceItem.objects.create(label=label, title=f"Synthetic {label}", is_synthetic=True, created_by=user)
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.pdf",
                                             kind="pdf", created_by=user)
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.pdf",
                                     request_id=f"req-{label}", created_by=user)
    for p in grants:
        UseGrant.objects.create(acquisition=acq, proceeding=p, status=UseGrant.Status.APPROVED)
    anchor = Anchor.objects.create(version=version, kind="pages", page_start=5, page_end=5,
                                   quote=f"Passage of {label}", created_by=user)
    return item, acq, anchor


def _event(user, desc, procs, day=1, precision="day"):
    if precision == "unknown":
        e = Event.objects.create(description=desc, precision="unknown", created_by=user)
    else:
        e = Event.objects.create(description=desc, precision="day", date_start=date(2024, 3, day), created_by=user)
    for p in procs:
        EventLink.objects.create(event=e, proceeding=p)
    return e


def _rel(user, a, b, kind="precedes", **kw):
    return EventRelation.objects.create(from_event=a, to_event=b, kind=kind, created_by=user, **kw)


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("metrics", password=PASSWORD)
    k1, k2 = [
        Proceeding.objects.create(code=f"K{i}", court_file_number=f"S-{i}", court="Test", title=f"Test case {i}",
                                  is_synthetic=True)
        for i in (1, 2)
    ]
    shared_item, shared_acq, shared = _source(user, "EV-S", [k1, k2])
    bridge_item, _bridge_acq, bridge = _source(user, "EV-B", [k1, k2])
    seal = Restriction.objects.create(item=bridge_item, category=Restriction.Category.SEALED, created_by=user,
                                      basis="Synthetic order")
    seal.proceedings.add(k2)

    h = _event(user, "Routine site meeting", [k1], day=2)
    ns = [_event(user, f"Follow-up item {i}", [k1], day=3 + i) for i in range(1, 6)]
    for n in ns:
        _rel(user, h, n, review_status="reviewed")
    m = _event(user, "Stop-work notice served", [k1], day=20)
    _rel(user, m, ns[0], kind="causes")
    x = _event(user, "Gate log entry", [k1, k2], day=21)
    y = _event(user, "Crane departs", [k1, k2], day=22)
    for e in (x, y):
        EventAccount.objects.create(event=e, anchor=bridge, precision="day", date_start=e.date_start,
                                    created_by=user)
    rel_xy = _rel(user, x, y, kind="causes", explanation="Sealed-basis causal note")
    RelationSource.objects.create(relation=rel_xy, anchor=bridge, created_by=user)
    s1 = _event(user, "Inspection on site", [k1], day=25)
    s2 = _event(user, "Inspection report filed", [k2], day=26)
    for e in (s1, s2):
        EventAccount.objects.create(event=e, anchor=shared, precision="day", date_start=e.date_start,
                                    created_by=user)
    rejected = _event(user, "Rejected-link event", [k1], day=27)
    _rel(user, rejected, s1, review_status="rejected")
    undated = _event(user, "Undated phone call", [k1], precision="unknown")

    lee = Party.objects.create(name="Pat Lee", kind="person")
    pp = ProceedingParty.objects.create(proceeding=k1, party=lee, role="plaintiff", side="ours")
    a12 = ClaimIssue.objects.create(proceeding=k1, local_id="A12", title="Wrongful stop-work", advanced_by=pp)
    a3 = ClaimIssue.objects.create(proceeding=k1, local_id="A3", title="Delay", advanced_by=pp)
    notice = LegalElement.objects.create(claim=a12, label="Notice given", order=1, created_by=user)
    other_el = LegalElement.objects.create(claim=a3, label="Delay caused", order=1, created_by=user)
    p1 = FactualProposition.objects.create(proceeding=k1, local_id="P1", text="Notice was served on 20 March.",
                                           event=m, dispute_state="disputed", created_by=user)
    ElementProposition.objects.create(claim=a12, element=notice, proposition=p1, created_by=user)
    use = EvidenceUse.objects.create(proceeding=k1, proposition=p1, evidence_item=shared_item,
                                     acquisition=shared_acq, anchor=shared, direction="supports", author=user)
    from caseorg_core.chronology.models import ClaimEvent

    ClaimEvent.objects.create(claim=a3, event=s1)
    inc1 = Incident.objects.create(proceeding=k1, local_id="INC-1", label="Site inspection", created_by=user)
    for e in (s1, h):
        IncidentEvent.objects.create(incident=inc1, event=e)
    inc2 = Incident.objects.create(proceeding=k1, local_id="INC-2", label="Follow-ups", created_by=user)
    IncidentEvent.objects.create(incident=inc2, event=ns[0])
    northgate = Party.objects.create(name="Northgate Construction Ltd", kind="organization", short_name="Northgate")
    for e in (m, x):
        EventRole.objects.create(event=e, party=northgate, role="actor")

    client = APIClient()
    assert client.login(username="metrics", password=PASSWORD)
    return {"user": user, "client": client, "k1": k1, "k2": k2, "h": h, "ns": ns, "m": m, "x": x, "y": y,
            "s1": s1, "s2": s2, "rejected": rejected, "undated": undated, "a12": a12, "a3": a3, "notice": notice,
            "other_el": other_el, "p1": p1, "use": use, "inc1": inc1, "inc2": inc2, "shared": shared,
            "bridge": bridge, "rel_xy": rel_xy}


def get(client, url, status=200):
    resp = client.get(url)
    assert resp.status_code == status, resp.content
    return resp.json()


def key_events(client, code, query="", status=200):
    return get(client, f"/api/proceedings/{code}/analysis/key-events?{query}", status)


def rows_by_id(out):
    return {r["event"]["id"]: r for r in out["rows"]}


def strip_reviews(out):
    out = json.loads(json.dumps(out))
    for r in out["rows"]:
        r.pop("review")
        r.pop("explanation")
    out.pop("incident_reviews")
    return out


# ------------------------------------------------------------------ ranking vs priority


def test_degree_ranking_differs_from_priority_and_neither_changes_the_other(w):
    c = w["client"]
    before = key_events(c, "K1", "sort=degree")
    assert before["rows"][0]["event"]["id"] == w["h"].id
    rows = rows_by_id(before)
    h, m = rows[w["h"].id], rows[w["m"].id]
    assert h["metrics"]["degree"] == 5 and m["metrics"]["degree"] == 2  # N1 (relation), S1 (shared passage)
    assert h["metrics"]["articulation"] is True
    # The material event: one connection, but linked to a disputed element of A12.
    assert m["metrics"]["issue_coverage"]["direct_elements"] == [
        {"id": w["notice"].id, "label": "Notice given", "claim": "A12"}]
    assert m["review"] is None

    resp = c.post("/api/proceedings/K1/analysis/key-event-reviews",
                  {"event_id": w["m"].id, "priority": "high", "explanation": "Notice is the disputed element.",
                   "claim": "A12", "element_ids": [w["notice"].id]}, format="json")
    assert resp.status_code == 201, resp.content
    review = resp.json()
    assert review["target"] == {"kind": "event", "id": w["m"].id} and review["priority_label"] == "High priority"
    assert review["elements"] == [{"id": w["notice"].id, "label": "Notice given", "claim": "A12"}]
    assert review["revision"] == 1 and review["reviewed_by"] == "metrics"

    after = key_events(c, "K1", "sort=degree")
    # The review changes no indicator and no order by degree.
    assert strip_reviews(after) == strip_reviews(before)
    assert [r["event"]["id"] for r in after["rows"]] == [r["event"]["id"] for r in before["rows"]]
    m_after = rows_by_id(after)[w["m"].id]
    assert m_after["review"]["priority"] == "high"
    assert m_after["explanation"].endswith("marked high priority in review.")
    assert "1 element of A12" in m_after["explanation"]
    # Sorting by priority puts the reviewed event first; degree is unchanged.
    by_priority = key_events(c, "K1", "sort=priority")
    assert by_priority["rows"][0]["event"]["id"] == w["m"].id and by_priority["rows"][0]["metrics"]["degree"] == 2
    assert by_priority["sort"] == "priority"
    # A changed indicator does not change the review.
    _rel(w["user"], w["m"], w["ns"][1])
    again = rows_by_id(key_events(c, "K1"))[w["m"].id]
    assert again["metrics"]["degree"] == 3 and again["review"] == m_after["review"]
    assert KeyEventReview.objects.get(id=review["id"]).revision == 1


def test_response_shape_limits_and_neutral_language(w):
    out = key_events(w["client"], "K1")
    assert out["cases"] == ["K1"] and out["mode"] == "union" and out["sort"] == "degree"
    proj = out["projection"]
    assert proj["links"] == ["relations", "sources"] and proj["truncated"] is False
    assert "Events only" in proj["description"] and "Parallel links" in proj["description"]
    assert any("not part of the projection" in x for x in proj["excluded"])
    assert any("participants" in x for x in proj["excluded"])
    assert out["coverage"]["complete"] in (True, False) and isinstance(out["coverage"]["notes"], list)
    assert any("do not measure importance" in x for x in out["limits"])
    for r in out["rows"]:
        assert set(r) == {"event", "incidents", "review", "metrics", "explanation"}
        assert set(r["metrics"]) == {"issue_coverage", "cross_case", "degree", "betweenness", "articulation",
                                     "component", "bridges_incidents", "sources", "dispute", "gaps"}
        assert set(r["metrics"]["sources"]) >= {"occurrences", "items", "origins", "supporting_origins",
                                                "challenging_origins", "unreviewed_candidates"}
        assert r["explanation"].endswith(".")
        low = r["explanation"].lower()
        assert not any(b in low for b in BANNED), r["explanation"]
    # Rejected relation excluded; undated event has a gap; limit is applied after sorting.
    rows = rows_by_id(out)
    assert rows[w["rejected"].id]["metrics"]["degree"] == 0
    assert {"unknown_date", "no_source"} <= {g["code"] for g in rows[w["undated"].id]["metrics"]["gaps"]}
    assert len(key_events(w["client"], "K1", "limit=3")["rows"]) == 3
    by_date = key_events(w["client"], "K1", "sort=date")["rows"]
    assert by_date[0]["event"]["id"] == w["h"].id and by_date[-1]["event"]["id"] == w["undated"].id
    key_events(w["client"], "K1", "sort=strength", status=400)
    key_events(w["client"], "K1", "links=weights", status=400)


def test_projection_counts_collapse_and_links(w):
    c = w["client"]
    # M -- N1 by relation; add a second, parallel relation and a shared participant.
    _rel(w["user"], w["ns"][0], w["m"], kind="contributed_to")
    out = key_events(c, "K1")
    proj = out["projection"]
    # Relations H-N1..5, M-N1 (x2 parallel), X-Y; shared EV-B passage X-Y (parallel to the relation);
    # shared EV-S passage M-S1 (P1's evidence use and S1's account).
    assert proj["collapsed_parallel"] == 2
    assert proj["edges"] == 8
    assert rows_by_id(out)[w["m"].id]["metrics"]["degree"] == 2
    detail = get(c, f"/api/proceedings/K1/analysis/key-events/{w['m'].id}")
    nb = detail["neighbours"]
    assert [n["event"]["id"] for n in nb] == [w["ns"][0].id, w["s1"].id]
    assert sorted(x["label"] for x in nb[0]["links"]) == ["Caused", "Contributed to"]
    assert all(x["kind"] == "relation" and x["edge_ids"][0].startswith("rel:") for x in nb[0]["links"])
    assert detail["map_href"] == f"/c/K1/analysis/map?root=event:{w['m'].id}&sel=event:{w['m'].id}"
    assert detail["timeline_href"] == f"/c/K1/analysis/timeline?event={w['m'].id}"
    xy = get(c, f"/api/proceedings/K1/analysis/key-events/{w['x'].id}")["neighbours"][0]["links"]
    assert sorted(x["kind"] for x in xy) == ["relation", "source"]
    src = next(x for x in xy if x["kind"] == "source")
    assert src["label"] == "Both cite EV-B p. 5" and all(e.startswith("acc:") for e in src["edge_ids"])
    # Participants: off by default; on, M and X share Northgate.
    on = key_events(c, "K1", "links=relations,sources,participants")
    assert on["projection"]["links"] == ["relations", "sources", "participants"]
    assert rows_by_id(on)[w["m"].id]["metrics"]["degree"] == 3


def test_issue_coverage_incidents_and_sources(w):
    out = key_events(w["client"], "K1")
    rows = rows_by_id(out)
    s1, h, m = rows[w["s1"].id], rows[w["h"].id], rows[w["m"].id]
    assert s1["metrics"]["issue_coverage"]["direct_claims"] == ["A3"]
    # H shares INC-1 with S1 (A3): indirect only.
    assert h["metrics"]["issue_coverage"]["indirect_claims"] == ["A3"]
    assert h["metrics"]["issue_coverage"]["direct_claims"] == []
    # H (INC-1) neighbours N1 (INC-2): connects two incidents.
    assert h["metrics"]["bridges_incidents"] == ["INC-1", "INC-2"]
    assert "connects INC-1 and INC-2" in h["explanation"]
    assert s1["incidents"] == [{"local_id": "INC-1", "label": "Site inspection"}]
    # M: the evidence use on P1 (about M) cites EV-S; S1's account cites the same passage -> a source link.
    assert m["metrics"]["sources"]["occurrences"] == 1 and m["metrics"]["sources"]["origins"] == 1
    assert m["metrics"]["sources"]["supporting_origins"] == 1
    det = get(w["client"], f"/api/proceedings/K1/analysis/key-events/{w['s1'].id}")
    src = next(n for n in det["neighbours"] if n["event"]["id"] == w["m"].id)["links"][0]
    assert src["kind"] == "source" and set(src["edge_ids"]) >= {f"about:{w['p1'].id}", f"use:{w['use'].id}",
                                                                 f"cites:{w['use'].id}"}
    # Claim and incident filters narrow rows only.
    only = key_events(w["client"], "K1", "claim=A12")
    assert [r["event"]["id"] for r in only["rows"]] == [w["m"].id]
    inc = key_events(w["client"], "K1", "incident=INC-1&sort=date")
    assert [r["event"]["id"] for r in inc["rows"]] == [w["h"].id, w["s1"].id]
    assert inc["projection"] == out["projection"]
    assert key_events(w["client"], "K1", "claim=Z9", status=404) == GENERIC
    assert key_events(w["client"], "K1", "incident=INC-99", status=404) == GENERIC


def test_claim_level_links_are_listed_apart_and_never_merged(w):
    """A proposition linked to an allegation with no element: listed under ``claim_level`` only."""
    c, user, k1, k2 = w["client"], w["user"], w["k1"], w["k2"]
    before = key_events(c, "K1", "sort=issue_coverage")
    assert all(r["metrics"]["issue_coverage"]["claim_level"] == [] for r in before["rows"])
    p2 = FactualProposition.objects.create(proceeding=k1, local_id="P2", text="Work stopped on 20 March.",
                                           event=w["m"], created_by=user)
    ElementProposition.objects.create(claim=w["a3"], proposition=p2, created_by=user)
    # Not counted: a rejected proposition, a rejected link, and another case's proposition about a shared event.
    p3 = FactualProposition.objects.create(proceeding=k1, local_id="P3", text="Rejected wording.", event=w["m"],
                                           review_status="rejected", created_by=user)
    ElementProposition.objects.create(claim=w["a12"], proposition=p3, created_by=user)
    p4 = FactualProposition.objects.create(proceeding=k1, local_id="P4", text="Other wording.", event=w["m"],
                                           created_by=user)
    ElementProposition.objects.create(claim=w["a12"], proposition=p4, review_status="rejected", created_by=user)
    pp2 = ProceedingParty.objects.create(proceeding=k2, party=Party.objects.create(name="Sam Roe", kind="person"),
                                         role="plaintiff", side="ours")
    b9 = ClaimIssue.objects.create(proceeding=k2, local_id="B9", title="Other case claim", advanced_by=pp2)
    p9 = FactualProposition.objects.create(proceeding=k2, local_id="P9", text="K2 wording.", event=w["x"],
                                           created_by=user)
    ElementProposition.objects.create(claim=b9, proposition=p9, created_by=user)

    after = key_events(c, "K1", "sort=issue_coverage")
    rows = rows_by_id(after)
    cov = rows[w["m"].id]["metrics"]["issue_coverage"]
    assert cov["claim_level"] == [{"claim": "A3", "propositions": ["P2"]}]
    # Existing fields unchanged: element coverage and direct claims stay as they were.
    old = rows_by_id(before)[w["m"].id]["metrics"]["issue_coverage"]
    assert {k: cov[k] for k in ("direct_claims", "direct_elements", "indirect_claims")} == {
        k: old[k] for k in ("direct_claims", "direct_elements", "indirect_claims")}
    assert rows[w["x"].id]["metrics"]["issue_coverage"]["claim_level"] == []
    # Never part of a score: the issue-coverage order is the same as before.
    assert [r["event"]["id"] for r in after["rows"]] == [r["event"]["id"] for r in before["rows"]]
    assert "linked to A3 at allegation level (no element)" in rows[w["m"].id]["explanation"]
    assert any("Allegation-level links" in x for x in after["limits"])
    # The allegation filter finds the event through its allegation-level link.
    assert w["m"].id in {r["event"]["id"] for r in key_events(c, "K1", "claim=A3")["rows"]}
    # K2 sees X but not K1's propositions; its own claim-level link counts there.
    k2_rows = rows_by_id(key_events(c, "K2"))
    assert k2_rows[w["x"].id]["metrics"]["issue_coverage"]["claim_level"] == [{"claim": "B9", "propositions": ["P9"]}]
    assert "P2" not in json.dumps(key_events(c, "K2"))
    # Detail and overview say it in words, apart from element coverage.
    det = get(c, f"/api/proceedings/K1/analysis/key-events/{w['m'].id}")
    assert det["metrics"]["issue_coverage"]["claim_level"] == cov["claim_level"]
    ov = get(c, "/api/proceedings/K1/analysis/overview")
    item = next(i for s in ov["sections"] if s["key"] == "key_events" for i in s["rows"]
                if i["id"] == f"event:{w['m'].id}")
    assert item["detail"] == "Linked to 0 allegations and 1 element; allegation-level, no element: A3"
    # MCP list_key_event_candidates reports it as its own field too.
    from caseorg_core.ai.services import tools as tool_service

    out = tool_service.dispatch_tool("list_key_event_candidates", {"sort": "date"}, user=user, proceeding=k1,
                                     destination="ui")
    mcp = next(r for r in out["rows"] if r["event"]["ref"] == f"event:{w['m'].id}")
    assert mcp["issue_coverage"]["claim_level"] == [{"claim": "claim:A3", "propositions": ["prop:P2"]}]
    assert mcp["issue_coverage"]["elements"] == [f"element:{w['notice'].id}"]


# ------------------------------------------------------------------ visibility


def test_hidden_bridge_does_not_affect_c2_or_strict_metrics(w):
    c = w["client"]
    k2 = key_events(c, "K2")
    rows = rows_by_id(k2)
    assert set(rows) == {w["x"].id, w["y"].id, w["s2"].id}
    x = rows[w["x"].id]
    assert x["metrics"]["degree"] == 0 and x["metrics"]["sources"]["occurrences"] == 0
    assert x["metrics"]["component"]["size"] == 1
    assert "no_source" in {g["code"] for g in x["metrics"]["gaps"]}
    assert k2["projection"]["edges"] == 0 and k2["projection"]["collapsed_parallel"] == 0
    raw = json.dumps(k2)
    assert "EV-B" not in raw and "Sealed" not in raw and "acc:" not in raw
    # Strict from K2 with K1 compared: exactly what K2 alone shows, compared cases only add tags.
    strict = key_events(c, "K2", "compare=K1&mode=strict")
    assert strict["cases"] == ["K2", "K1"] and strict["mode"] == "strict"
    srows = rows_by_id(strict)
    assert set(srows) == set(rows)
    for eid in rows:
        a, b = rows[eid]["metrics"], srows[eid]["metrics"]
        for k in ("degree", "betweenness", "articulation", "component", "sources", "dispute", "bridges_incidents"):
            assert a[k] == b[k], (eid, k)
    assert srows[w["x"].id]["metrics"]["cross_case"] == {"count": 2, "cases": ["K2", "K1"]}
    assert "EV-B" not in json.dumps(strict) and "Sealed" not in json.dumps(strict)
    # The K2 detail of X lists no neighbour; guessing a K1-only event from K2 is a generic 404.
    assert get(c, f"/api/proceedings/K2/analysis/key-events/{w['x'].id}")["neighbours"] == []
    assert get(c, f"/api/proceedings/K2/analysis/key-events/{w['h'].id}", 404) == GENERIC
    # Union with K1: K1 may see the passage, so the link exists there, tagged by the cases that see it.
    union = rows_by_id(key_events(c, "K2", "compare=K1"))
    assert union[w["x"].id]["metrics"]["degree"] == 1 and w["h"].id in union


def test_compare_union_and_strict_rows(w):
    c = w["client"]
    union = key_events(c, "K1", "compare=K2")
    rows = rows_by_id(union)
    assert w["s2"].id in rows and rows[w["s2"].id]["metrics"]["cross_case"]["cases"] == ["K2"]
    assert rows[w["x"].id]["metrics"]["cross_case"]["count"] == 2
    # S1 (K1) and S2 (K2) share the EV-S passage once both cases are in view.
    assert rows[w["s2"].id]["metrics"]["degree"] >= 1
    strict = rows_by_id(key_events(c, "K1", "compare=K2&mode=strict"))
    assert w["s2"].id not in strict
    assert key_events(c, "K1", "compare=NOPE", status=404) == GENERIC
    assert key_events(c, "NOPE", status=404) == GENERIC
    assert "compare=K2" in get(c, f"/api/proceedings/K1/analysis/key-events/{w['x'].id}?compare=K2")["map_href"]


# ------------------------------------------------------------------ reviews


def test_review_writes_404_409_and_rationale(w):
    c = w["client"]
    base = "/api/proceedings/K1/analysis/key-event-reviews"
    # Another proceeding's event, an unknown event: generic 404.
    assert c.post(base, {"event_id": w["s2"].id, "priority": "high"}, format="json").json() == GENERIC
    assert c.post(base, {"event_id": 999999, "priority": "high"}, format="json").status_code == 404
    assert c.post(base, {"incident": "INC-99", "priority": "low"}, format="json").status_code == 404
    assert c.post(base, {"priority": "high"}, format="json").status_code == 400
    assert c.post(base, {"event_id": w["h"].id, "incident": "INC-1", "priority": "high"},
                  format="json").status_code == 400
    # Deferred / not material need a rationale.
    resp = c.post(base, {"event_id": w["h"].id, "priority": "not_material"}, format="json")
    assert resp.status_code == 400 and resp.json()["code"] == "rationale_required"
    # Elements must be in the proceeding and of the chosen claim.
    assert c.post(base, {"event_id": w["h"].id, "priority": "low", "claim": "A12",
                         "element_ids": [w["other_el"].id]}, format="json").status_code == 400
    assert c.post(base, {"event_id": w["h"].id, "priority": "low", "claim": "B1"}, format="json").status_code == 400
    resp = c.post(base, {"event_id": w["h"].id, "priority": "not_material",
                         "explanation": "Routine meeting; nothing in dispute."}, format="json")
    assert resp.status_code == 201
    rid = resp.json()["id"]
    dup = c.post(base, {"event_id": w["h"].id, "priority": "high"}, format="json")
    assert dup.status_code == 409 and dup.json()["code"] == "review_exists" and dup.json()["review"]["id"] == rid
    inc = c.post(base, {"incident": "INC-1", "priority": "medium"}, format="json")
    assert inc.status_code == 201
    assert inc.json()["target"] == {"kind": "incident", "id": w["inc1"].id, "local_id": "INC-1"}
    listed = get(c, base)
    assert {r["id"] for r in listed} == {rid, inc.json()["id"]}
    assert key_events(c, "K1")["incident_reviews"][0]["target"]["local_id"] == "INC-1"
    # PATCH: revision required, stale -> 409, ok -> bump.
    url = f"{base}/{rid}"
    assert c.patch(url, {"priority": "high"}, format="json").status_code == 400
    stale = c.patch(url, {"revision": 7, "priority": "high"}, format="json")
    assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"
    ok = c.patch(url, {"revision": 1, "priority": "high", "claim": "A12", "element_ids": [w["notice"].id]},
                 format="json")
    assert ok.status_code == 200 and ok.json()["revision"] == 2 and ok.json()["claim"] == "A12"
    assert c.patch(url, {"revision": 1, "priority": "low"}, format="json").status_code == 409
    # Another proceeding's review id: generic 404 from K2, without leaking anything.
    assert c.get(f"/api/proceedings/K2/analysis/key-event-reviews/{rid}").json() == GENERIC
    assert c.patch(f"/api/proceedings/K2/analysis/key-event-reviews/{rid}", {"revision": 2, "priority": "low"},
                   format="json").status_code == 404
    assert c.delete(f"/api/proceedings/K2/analysis/key-event-reviews/{rid}").status_code == 404
    assert c.get(f"/api/proceedings/K2/analysis/key-event-reviews").json() == []
    # A review whose event is no longer linked here is not listed and answers 404.
    EventLink.objects.filter(event=w["h"], proceeding=w["k1"]).delete()
    assert c.get(url).status_code == 404 and rid not in {r["id"] for r in get(c, base)}
    EventLink.objects.create(event=w["h"], proceeding=w["k1"])
    assert c.delete(url).status_code == 204 and not KeyEventReview.objects.filter(id=rid).exists()


def test_review_never_changes_events_or_evidence(w):
    def snapshot():
        return (list(Event.objects.order_by("id").values()), list(EventRelation.objects.order_by("id").values()),
                list(EventAccount.objects.order_by("id").values()), list(EvidenceUse.objects.order_by("id").values()))

    before = snapshot()
    c = w["client"]
    r = c.post("/api/proceedings/K1/analysis/key-event-reviews",
               {"event_id": w["m"].id, "priority": "deferred", "explanation": "Wait for disclosure."}, format="json")
    assert r.status_code == 201
    c.patch(f"/api/proceedings/K1/analysis/key-event-reviews/{r.json()['id']}",
            {"revision": 1, "priority": "high"}, format="json")
    c.delete(f"/api/proceedings/K1/analysis/key-event-reviews/{r.json()['id']}")
    assert snapshot() == before


def test_truncation_sets_flag_and_coverage_note(w, monkeypatch):
    monkeypatch.setattr(metrics, "MAX_EVENTS", 3)
    out = key_events(w["client"], "K1", "sort=date")
    assert out["projection"]["truncated"] is True and out["projection"]["events"] == 3
    assert out["coverage"]["complete"] is False
    assert any(n["code"] == "metrics_truncated" for n in out["coverage"]["notes"])
    assert len(out["rows"]) == 3

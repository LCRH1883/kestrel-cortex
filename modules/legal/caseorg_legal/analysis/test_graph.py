"""Relationship map: scoped graph projection and permission-aware path finding.

Small synthetic world built here (no seed data), so caps and counts are exact:

- G1, G2, G3: three proceedings.
- EV-S1 is permitted in G1 and G2; anchor ``shared`` (p. 5) on it describes E1 (G1) and E2 (G2).
  INC-1 (G1) contains E1, INC-2 (G2) contains E2: a shared-source path INC-1 → INC-2 across G1+G2.
- EV-R is permitted in G1 and G2 but sealed for G2; anchor ``bridge`` on it describes E3 (G1) and E4 (G2).
  INC-3 (G1) ∋ E3, INC-4 (G2) ∋ E4: the bridge is restricted in G2, so no path INC-3 → INC-4.
- E5, E6 are linked to G1 and G2; relation E5 → E6 rests on the sealed passage (visible in G1 only).
"""

import hashlib
import json
from datetime import date

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import Event, EventAccount, EventLink, EventRelation, EventRole, RelationSource
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction

from .models import GraphLayoutPosition, GraphView, Incident, IncidentEvent
from .services import projection
from .services.paths import NO_PATH

PASSWORD = "a-long-test-password"
GENERIC = {"detail": "No such record in this proceeding."}


def _source(user, label: str, grants: list[Proceeding]) -> tuple[EvidenceItem, Acquisition, Anchor]:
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


def _event(user, desc: str, procs: list[Proceeding]) -> Event:
    e = Event.objects.create(description=desc, precision="day", date_start=date(2024, 3, 12), created_by=user)
    for p in procs:
        EventLink.objects.create(event=e, proceeding=p)
    return e


def _incident(user, proc, local_id, label, events) -> Incident:
    inc = Incident.objects.create(proceeding=proc, local_id=local_id, label=label, created_by=user)
    for e in events:
        IncidentEvent.objects.create(incident=inc, event=e)
    return inc


@pytest.fixture
def g(db):
    user = get_user_model().objects.create_user("mapper", password=PASSWORD)
    procs = [
        Proceeding.objects.create(code=f"G{i}", court_file_number=f"S-{i}", court="Test", title=f"Test case {i}",
                                  is_synthetic=True)
        for i in (1, 2, 3)
    ]
    g1, g2, g3 = procs
    shared_item, shared_acq, shared = _source(user, "EV-S1", [g1, g2])
    bridge_item, bridge_acq, bridge = _source(user, "EV-R", [g1, g2])
    seal = Restriction.objects.create(item=bridge_item, category=Restriction.Category.SEALED, created_by=user,
                                      basis="Synthetic order")
    seal.proceedings.add(g2)

    e1 = _event(user, "Stop-work instruction given on site", [g1])
    e2 = _event(user, "Crane hire cancelled", [g2])
    e3 = _event(user, "Gate log entry", [g1])
    e4 = _event(user, "Sealed-bridge only event", [g2])
    e5 = _event(user, "Supplier invoice issued", [g1, g2])
    e6 = _event(user, "Payment withheld", [g1, g2])
    for e in (e1, e2):
        EventAccount.objects.create(event=e, anchor=shared, precision="day", date_start=date(2024, 3, 12),
                                    created_by=user)
    for e in (e3, e4):
        EventAccount.objects.create(event=e, anchor=bridge, precision="day", date_start=date(2024, 3, 12),
                                    created_by=user)
    northgate = Party.objects.create(name="Northgate Construction Ltd", kind="organization", short_name="Northgate")
    EventRole.objects.create(event=e5, party=northgate, role="actor")
    ProceedingParty.objects.create(proceeding=g1, party=northgate, role="defendant", side="opposing")
    ProceedingParty.objects.create(proceeding=g2, party=northgate, role="plaintiff", side="ours")
    rel = EventRelation.objects.create(from_event=e5, to_event=e6, kind="causes", proponent=northgate,
                                       explanation="Sealed-basis causal note", created_by=user)
    RelationSource.objects.create(relation=rel, anchor=bridge, created_by=user)

    inc1 = _incident(user, g1, "INC-1", "Site stoppage", [e1])
    inc2 = _incident(user, g2, "INC-2", "Crane dispute", [e2])
    inc3 = _incident(user, g1, "INC-3", "Gate access", [e3])
    inc4 = _incident(user, g2, "INC-4", "Hidden bridge target", [e4])

    lee = Party.objects.create(name="Pat Lee", kind="person")
    pp = ProceedingParty.objects.create(proceeding=g1, party=lee, role="plaintiff", side="ours")
    claim1 = ClaimIssue.objects.create(proceeding=g1, local_id="A1", title="Wrongful stop-work instruction",
                                       advanced_by=pp)
    use1 = EvidenceUse.objects.create(proceeding=g1, claim=claim1, evidence_item=shared_item, acquisition=shared_acq,
                                      anchor=shared, direction="supports", explanation="G1 reading of the passage",
                                      author=user)
    client = APIClient()
    assert client.login(username="mapper", password=PASSWORD)
    return {
        "user": user, "client": client, "g1": g1, "g2": g2, "g3": g3, "shared": shared, "bridge": bridge,
        "e1": e1, "e2": e2, "e3": e3, "e4": e4, "e5": e5, "e6": e6, "rel": rel, "party": northgate,
        "inc1": inc1, "inc2": inc2, "inc3": inc3, "inc4": inc4, "claim1": claim1, "use1": use1,
    }


def graph(client, code, query, status=200):
    resp = client.get(f"/api/proceedings/{code}/analysis/graph?{query}")
    assert resp.status_code == status, resp.content
    return resp.json()


def paths(client, code, body, status=200):
    resp = client.post(f"/api/proceedings/{code}/analysis/paths", body, format="json")
    assert resp.status_code == status, resp.content
    return resp.json()


def ids(payload):
    return {n["id"] for n in payload["nodes"]}


# ------------------------------------------------------------------ paths


def test_incident_to_incident_shared_source_path_across_cases(g):
    body = {"from": f"incident:{g['inc1'].id}", "to": f"incident:{g['inc2'].id}", "compare": ["G2"]}
    out = paths(g["client"], "G1", body)
    assert out["message"] is None and len(out["paths"]) == 1
    p = out["paths"][0]
    shared = f"anchor:{g['shared'].id}"
    assert p["nodes"] == [f"incident:{g['inc1'].id}", f"event:{g['e1'].id}", shared, f"event:{g['e2'].id}",
                          f"incident:{g['inc2'].id}"]
    assert p["length"] == 4
    assert [h["kind"] for h in p["hops"]] == ["MEMBER_OF", "DESCRIBES", "DESCRIBES", "MEMBER_OF"]
    # Walking against the recorded direction is shown, never rewritten.
    assert [h["reversed"] for h in p["hops"]] == [True, True, False, False]
    assert p["cases"] == ["G1", "G2"] and p["common_cases"] == []
    nodes = {n["id"]: n for n in out["nodes"]}
    assert nodes[shared]["cases"] == ["G1", "G2"] and nodes[shared]["href"].startswith("/c/G1/read/EV-S1?v=1&page=5")
    assert nodes[shared]["evidence_type"] == "application/pdf"
    dated = nodes[f"event:{g['e1'].id}"]
    assert (dated["date_start"], dated["date_precision"]) == ("2024-03-12", "day")
    assert nodes[f"incident:{g['inc1'].id}"]["root"] is True
    assert {e["id"] for e in out["edges"]} == {h["edge"] for h in p["hops"]}
    # Neither proceeding alone has the path.
    alone = paths(g["client"], "G1", {**body, "compare": []}, status=404)
    assert alone == GENERIC
    # Strict mode: the G2 incident is not something G1 may see.
    assert paths(g["client"], "G1", {**body, "mode": "strict"}, status=404) == GENERIC


def test_restricted_bridge_is_absent_from_paths_graph_and_messages(g):
    c = g["client"]
    body = {"from": f"incident:{g['inc3'].id}", "to": f"incident:{g['inc4'].id}", "compare": ["G2"]}
    out = paths(c, "G1", body)
    assert out["paths"] == [] and out["message"] == NO_PATH and out["nodes"] == [] and out["edges"] == []
    raw = json.dumps(out)
    assert "EV-R" not in raw and "Sealed" not in raw and "bridge" not in raw.lower()
    # From G2's side the hidden passage, its account and the bridge-only event's links do not exist.
    g2 = graph(c, "G2", f"root=incident:{g['inc4'].id}&depth=3")
    assert ids(g2) == {f"incident:{g['inc4'].id}", f"event:{g['e4'].id}"}
    assert g2["truncated"] is False
    raw = json.dumps(g2)
    assert "EV-R" not in raw and f"anchor:{g['bridge'].id}" not in raw
    # The causal relation resting on the sealed passage: visible in G1, absent in G2 (endpoints still visible).
    rel_id = f"rel:{g['rel'].id}"
    g2_rel = graph(c, "G2", f"root=event:{g['e5'].id}&depth=2")
    assert f"event:{g['e5'].id}" in ids(g2_rel) and rel_id not in {e["id"] for e in g2_rel["edges"]}
    assert f"event:{g['e6'].id}" not in ids(g2_rel)
    assert "Sealed-basis" not in json.dumps(g2_rel)
    g1_rel = graph(c, "G1", f"root=event:{g['e5'].id}&depth=1")
    edge = next(e for e in g1_rel["edges"] if e["id"] == rel_id)
    assert edge["kind"] == "CAUSES" and edge["family"] == "causal" and edge["cases"] == ["G1"]
    assert edge["proponent"] == "Northgate" and edge["sources"][0]["label"] == "EV-R"
    # Path search between the relation's events from G2 finds nothing and says so neutrally.
    out = paths(c, "G2", {"from": f"event:{g['e5'].id}", "to": f"event:{g['e6'].id}"})
    assert out["paths"] == [] and out["message"] == "No eligible connection within these filters."
    # Guessing the hidden anchor as a root: generic 404.
    assert graph(c, "G2", f"root=anchor:{g['bridge'].id}", status=404) == GENERIC


def test_hidden_rows_never_count_toward_truncation(g, django_assert_max_num_queries):
    user, g1 = g["user"], g["g1"]
    # 250 events that matter only in G1, all recorded as members of G2's incident.
    hidden = Event.objects.bulk_create(
        [Event(description=f"G1-only {i}", precision="unknown", created_by=user) for i in range(250)]
    )
    EventLink.objects.bulk_create([EventLink(event=e, proceeding=g1) for e in hidden])
    IncidentEvent.objects.bulk_create([IncidentEvent(incident=g["inc2"], event=e) for e in hidden])
    out = graph(g["client"], "G2", f"root=incident:{g['inc2'].id}")
    assert ids(out) == {f"incident:{g['inc2'].id}", f"event:{g['e2'].id}"}
    assert out["truncated"] is False and "G1-only" not in json.dumps(out)
    # The same rows visible in G1 (an incident of G1) do hit the node cap: closest first, truncated.
    inc = _incident(user, g1, "INC-9", "Large", hidden)
    with django_assert_max_num_queries(42):  # bulk loads: does not grow with the number of rows
        out = graph(g["client"], "G1", f"root=incident:{inc.id}&compare=G2")
    assert len(out["nodes"]) == 200 and out["truncated"] is True
    assert out["nodes"][0]["id"] == f"incident:{inc.id}" and out["limits"] == {"nodes": 200, "edges": 500, "depth": 3}
    assert all(e["source"] in ids(out) and e["target"] in ids(out) for e in out["edges"])


def test_edge_cap_keeps_closest_and_reachable(g):
    proj = projection.build(g["g1"], [g["g2"]])
    root = f"incident:{g['inc1'].id}"
    out = projection.graph(proj, [root], 3, max_edges=2)
    assert out["truncated"] is True and len(out["edges"]) == 2
    # Every returned node still has a path to the root through returned edges.
    assert out["edges"][0]["id"] == f"member:{g['inc1'].memberships.get().id}"
    assert ids(out) <= {root, f"event:{g['e1'].id}", f"anchor:{g['shared'].id}", f"use:{g['use1'].id}",
                        f"event:{g['e2'].id}"}
    small = projection.graph(proj, [root], 3, max_nodes=2)
    assert ids(small) == {root, f"event:{g['e1'].id}"} and small["truncated"] is True


# ------------------------------------------------------------------ graph filters and modes


def test_depth_and_family_filters(g):
    c, root = g["client"], f"incident:{g['inc1'].id}"
    one = graph(c, "G1", f"root={root}")
    assert ids(one) == {root, f"event:{g['e1'].id}"}
    two = graph(c, "G1", f"root={root}&depth=2")
    assert f"anchor:{g['shared'].id}" in ids(two)
    three = graph(c, "G1", f"root={root}&depth=3")
    assert {f"use:{g['use1'].id}"} <= ids(three)
    # G2's event is not seen through G1 alone.
    assert f"event:{g['e2'].id}" not in ids(three)
    member_only = graph(c, "G1", f"root={root}&depth=3&family=membership")
    assert ids(member_only) == {root, f"event:{g['e1'].id}"}
    assert {e["family"] for e in member_only["edges"]} == {"membership"}
    # Path search respects families too.
    body = {"from": root, "to": f"incident:{g['inc2'].id}", "compare": ["G2"], "families": ["membership", "issue"]}
    assert paths(c, "G1", body)["message"] == NO_PATH
    assert graph(c, "G1", f"root={root}&depth=4", status=400)
    assert graph(c, "G1", f"root={root}&family=gossip", status=400)


def test_strict_versus_union_tags(g):
    c, shared = g["client"], f"anchor:{g['shared'].id}"
    union = graph(c, "G1", f"root={shared}&compare=G2&depth=1")
    nodes = {n["id"]: n for n in union["nodes"]}
    assert union["mode"] == "union" and [x["code"] for x in union["cases"]] == ["G1", "G2"]
    assert nodes[shared]["cases"] == ["G1", "G2"]
    assert nodes[f"event:{g['e2'].id}"]["cases"] == ["G2"]
    assert nodes[f"event:{g['e1'].id}"]["cases"] == ["G1"]
    strict = graph(c, "G1", f"root={shared}&compare=G2&mode=strict&depth=1")
    assert f"event:{g['e2'].id}" not in ids(strict) and f"event:{g['e1'].id}" in ids(strict)
    assert {n["id"]: n for n in strict["nodes"]}[shared]["cases"] == ["G1", "G2"]
    # Shared events keep every case tag; compare equal to the primary is ignored.
    both = graph(c, "G1", f"root=event:{g['e5'].id}&compare=G2&compare=G1")
    assert [x["code"] for x in both["cases"]] == ["G1", "G2"]
    assert {n["id"]: n for n in both["nodes"]}[f"event:{g['e5'].id}"]["cases"] == ["G1", "G2"]
    # The causal relation is eligible in G1 only, so it is tagged G1.
    assert next(e for e in both["edges"] if e["id"] == f"rel:{g['rel'].id}")["cases"] == ["G1"]


def test_graph_party_sides_follow_comparison_scope(g):
    root = f"party:{g['party'].id}"
    for query, expected in (("", ["opposing"]), ("&compare=G2", ["opposing", "ours"]),
                            ("&compare=G2&mode=strict", ["opposing"])):
        payload = graph(g["client"], "G1", f"root={root}{query}")
        assert next(n for n in payload["nodes"] if n["id"] == root)["party_sides"] == expected


def test_use_interpretation_only_for_its_own_proceeding(g):
    c, shared = g["client"], f"anchor:{g['shared'].id}"
    own = graph(c, "G1", f"root={shared}")
    use = next(n for n in own["nodes"] if n["kind"] == "use")
    assert use["detail"]["explanation"] == "G1 reading of the passage" and use["cases"] == ["G1"]
    g2_alone = graph(c, "G2", f"root={shared}&depth=2")
    assert not any(n["kind"] in ("use", "claim") for n in g2_alone["nodes"])
    g2_cmp = graph(c, "G2", f"root={shared}&compare=G1&depth=2")
    assert "G1 reading" not in json.dumps(g2_cmp)
    assert any(n["kind"] == "use" and n["cases"] == ["G1"] for n in g2_cmp["nodes"])


def test_review_and_rejected_filters(g):
    c, e5 = g["client"], f"event:{g['e5'].id}"
    rel_id = f"rel:{g['rel'].id}"
    assert rel_id in {e["id"] for e in graph(c, "G1", f"root={e5}")["edges"]}
    assert rel_id not in {e["id"] for e in graph(c, "G1", f"root={e5}&review=reviewed")["edges"]}
    EventRelation.objects.filter(id=g["rel"].id).update(review_status="rejected")
    assert rel_id not in {e["id"] for e in graph(c, "G1", f"root={e5}")["edges"]}
    assert rel_id in {e["id"] for e in graph(c, "G1", f"root={e5}&include_rejected=1")["edges"]}
    # Participation is unaffected by review filters.
    assert f"party:{g['party'].id}" in ids(graph(c, "G1", f"root={e5}&review=reviewed"))


# ------------------------------------------------------------------ guessed ids and input


def test_guessed_and_foreign_ids_answer_generic_404(g):
    c = g["client"]
    for code, root in [
        ("G2", f"incident:{g['inc1'].id}"),  # another proceeding's incident
        ("G2", f"event:{g['e1'].id}"),  # event not linked to G2
        ("G2", f"claim:{g['claim1'].id}"),
        ("G2", f"use:{g['use1'].id}"),
        ("G3", f"anchor:{g['shared'].id}"),  # no grant in G3
        ("G1", "event:999999"),
        ("G1", "party:999999"),
    ]:
        assert graph(c, code, f"root={root}", status=404) == GENERIC, (code, root)
    assert graph(c, "G9", f"root=event:{g['e1'].id}", status=404) == GENERIC
    assert graph(c, "G1", f"root=event:{g['e1'].id}&compare=ZZ", status=404) == GENERIC
    assert paths(c, "G2", {"from": f"incident:{g['inc1'].id}", "to": f"incident:{g['inc2'].id}"}, 404) == GENERIC
    assert paths(c, "G1", {"from": f"incident:{g['inc1'].id}", "to": "incident:999999"}, 404) == GENERIC
    # Malformed references and a missing root are input errors, not lookups.
    graph(c, "G1", "root=event:abc", status=400)
    graph(c, "G1", "root=secret:1", status=400)
    graph(c, "G1", "", status=400)
    paths(c, "G1", {"from": "event:1"}, status=400)
    anon = APIClient()
    assert anon.get(f"/api/proceedings/G1/analysis/graph?root=event:{g['e1'].id}").status_code in (401, 403)


def test_paths_caps_and_ordering(g):
    user, g1 = g["user"], g["g1"]
    a, b = _event(user, "Start", [g1]), _event(user, "End", [g1])
    # Seven parallel two-hop routes plus one direct relation: shortest first, at most five.
    for i in range(7):
        mid = _event(user, f"Middle {i}", [g1])
        EventRelation.objects.create(from_event=a, to_event=mid, kind="precedes", created_by=user)
        EventRelation.objects.create(from_event=b, to_event=mid, kind="precedes", created_by=user)
    EventRelation.objects.create(from_event=a, to_event=b, kind="precedes", created_by=user)
    body = {"from": f"event:{a.id}", "to": f"event:{b.id}", "max_paths": 50, "max_depth": 9}
    out = paths(g["client"], "G1", body)
    assert [p["length"] for p in out["paths"]] == [1, 2, 2, 2, 2]
    assert out["paths"][1]["hops"][1]["reversed"] is True  # End → Middle walked backwards
    assert out == paths(g["client"], "G1", body), "deterministic"
    assert paths(g["client"], "G1", {**body, "families": ["causal"]})["message"] == NO_PATH


# ------------------------------------------------------------------ saved views


def test_saved_view_supplies_request_and_positions(g):
    pytest.importorskip("caseorg_legal.analysis.services.graph_views")
    c, root = g["client"], f"incident:{g['inc1'].id}"
    view = GraphView.objects.create(owner=g["user"], proceeding=g["g1"], name="Stoppage",
                                    config={"roots": [root], "compare": ["G2"], "depth": 3, "mode": "union"})
    GraphLayoutPosition.objects.create(view=view, node_id=root, x=1.5, y=-2, pinned=True)
    GraphLayoutPosition.objects.create(view=view, node_id=f"anchor:{g['bridge'].id}", x=9, y=9)
    out = graph(c, "G1", f"view={view.id}")
    assert f"event:{g['e2'].id}" in ids(out) and [x["code"] for x in out["cases"]] == ["G1", "G2"]
    assert out["positions"] == {root: {"x": 1.5, "y": -2.0, "pinned": True}}
    # Query parameters override the stored request.
    assert f"event:{g['e2'].id}" not in ids(graph(c, "G1", f"view={view.id}&depth=1"))
    other = get_user_model().objects.create_user("someone", password=PASSWORD)
    theirs = GraphView.objects.create(owner=other, proceeding=g["g1"], name="Theirs", config={"roots": [root]})
    assert graph(c, "G1", f"view={theirs.id}", status=404)["detail"]
    assert graph(c, "G2", f"view={view.id}", status=404)["detail"]

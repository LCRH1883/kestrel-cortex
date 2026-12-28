"""Relationship-map writes: event relations, incidents and saved graph views."""

import json

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.services import visible_uses
from caseorg_core.cases.models import Party, ProceedingParty
from caseorg_core.chronology.models import Event, EventLink, EventRelation, RelationSource
from caseorg_core.chronology.seed import ev0043_anchor
from caseorg_core.documents.models import UseGrant

from .models import GraphLayoutPosition, GraphView, Incident
from .services import graph_views
from .services.common import AnalysisError
from .services.incidents import search_provider as incident_search

REL = "/api/proceedings/{code}/analysis/event-relations"
INC = "/api/proceedings/{code}/analysis/incidents"
VIEWS = "/api/proceedings/{code}/analysis/graph-views"


def ev(needle: str) -> Event:
    return Event.objects.get(description__contains=needle)


def party_of(proceeding) -> Party:
    return ProceedingParty.objects.filter(proceeding=proceeding).exclude(role="witness").first().party


def outsider(world) -> Party:
    return Party.objects.create(name="Unrelated Synthetic Person", kind=Party.Kind.PERSON)


def c1_anchor_shared_with_c2(world):
    """A passage of an item (EV-0042) that C1 owns and C2 may use too, as before evidence was per case."""
    use = next(u for u in visible_uses(world["C1"]) if u.anchor.version.evidence_item.label == "EV-0042")
    for acq in use.anchor.version.evidence_item.acquisitions.all():
        UseGrant.objects.get_or_create(acquisition=acq, proceeding=world["C2"], status=UseGrant.Status.APPROVED)
    return use.anchor


def post(client, url, body):
    return client.post(url, body, format="json")


def patch(client, url, body):
    return client.patch(url, body, format="json")


# ------------------------------------------------------------------ event relations


def test_create_relation_with_sources_and_read_back(world):
    client = world["client"]
    use = visible_uses(world["C1"])[0]
    anchor = ev0043_anchor()
    northgate = party_of(world["C1"])
    body = {
        "from_event": ev("still pending").id, "to_event": ev("stop work").id, "kind": "contributed_to",
        "explanation": "Lee says the pending approval led to the stop-work instruction.",
        "proponent_id": northgate.id,
        "sources": [{"evidence_use_id": use.id, "direction": "supports", "explanation": "Email."},
                    {"anchor_id": anchor.id, "direction": "qualifies"}],
    }
    resp = post(client, REL.format(code="C1"), body)
    assert resp.status_code == 201, resp.content
    rel = resp.json()
    assert rel["kind"] == "contributed_to" and rel["family"] == "causal" and rel["kind_label"] == "Contributed to"
    assert rel["this_case_only"] is True and rel["revision"] == 1
    assert rel["proponent"]["id"] == northgate.id
    assert rel["review_status"] == "proposed" and rel["dispute_state"] == "unknown"
    assert [s["direction"] for s in rel["sources"]] == ["supports", "qualifies"]
    assert rel["sources"][0]["evidence_use_id"] == use.id and rel["sources"][0]["use"]["id"] == use.id
    assert rel["sources"][1]["anchor_id"] == anchor.id and rel["sources"][1]["label"] == "EV-0043"
    assert rel["from_event"]["date_label"] == "May 3, 2024"
    got = client.get(f"{REL.format(code='C1')}/{rel['id']}")
    assert got.status_code == 200 and got.json()["sources"] == rel["sources"]
    listed = client.get(REL.format(code="C1") + f"?event={ev('stop work').id}").json()
    assert rel["id"] in [r["id"] for r in listed]
    assert EventRelation.objects.get(id=rel["id"]).proceeding == world["C1"]


def test_precedes_needs_no_attribution_but_causal_does(world):
    client = world["client"]
    base = {"from_event": ev("still pending").id, "to_event": ev("stop work").id}
    assert post(client, REL.format(code="C1"), {**base, "kind": "precedes"}).status_code == 201
    assert post(client, REL.format(code="C1"), {**base, "kind": "depends_on"}).status_code == 201
    for kind in ("causes", "contributed_to", "resulted_in", "alternative_explanation"):
        resp = post(client, REL.format(code="C1"), {**base, "kind": kind})
        assert resp.status_code == 400 and "never inferred from dates" in resp.json()["detail"], kind
    # Same event at both ends is refused.
    assert post(client, REL.format(code="C1"), {**base, "to_event": base["from_event"],
                                                "kind": "precedes"}).status_code == 400
    # Turning a precedes into causes without attribution is refused too.
    rel = post(client, REL.format(code="C1"), {**base, "kind": "precedes"}).json()
    resp = patch(client, f"{REL.format(code='C1')}/{rel['id']}", {"kind": "causes", "revision": rel["revision"]})
    assert resp.status_code == 400


def test_challenges_source_sets_disputed(world):
    client = world["client"]
    northgate = party_of(world["C1"])
    rel = post(client, REL.format(code="C1"), {
        "from_event": ev("still pending").id, "to_event": ev("stop work").id, "kind": "causes",
        "proponent_id": northgate.id, "dispute_state": "undisputed",
    }).json()
    assert rel["dispute_state"] == "undisputed"
    resp = post(client, f"{REL.format(code='C1')}/{rel['id']}/sources",
                {"anchor_id": ev0043_anchor().id, "direction": "challenges", "explanation": "Receipt says later."})
    assert resp.status_code == 201, resp.content
    out = resp.json()
    assert out["dispute_state"] == "disputed" and out["revision"] == rel["revision"] + 1
    assert out["sources"][0]["direction"] == "challenges"
    # Created with a challenging source: disputed from the start.
    rel2 = post(client, REL.format(code="C1"), {
        "from_event": ev("still pending").id, "to_event": ev("stop work").id, "kind": "precedes",
        "sources": [{"anchor_id": ev0043_anchor().id, "direction": "challenges"}],
    }).json()
    assert rel2["dispute_state"] == "disputed"


def test_removing_last_support_of_unattributed_causal_relation_is_refused(world):
    client = world["client"]
    rel = post(client, REL.format(code="C1"), {
        "from_event": ev("still pending").id, "to_event": ev("stop work").id, "kind": "resulted_in",
        "sources": [{"anchor_id": ev0043_anchor().id}],
    }).json()
    src_id = rel["sources"][0]["id"]
    url = f"{REL.format(code='C1')}/{rel['id']}/sources/{src_id}"
    resp = client.delete(url)
    assert resp.status_code == 400 and "only support" in resp.json()["detail"]
    # With a proponent named, the source can go.
    rel = patch(client, f"{REL.format(code='C1')}/{rel['id']}",
                {"proponent_id": party_of(world["C1"]).id, "revision": rel["revision"]}).json()
    resp = client.delete(url)
    assert resp.status_code == 200 and resp.json()["sources"] == []
    assert not RelationSource.objects.filter(id=src_id).exists()
    # Removing the proponent now would leave it unattributed.
    resp = patch(client, f"{REL.format(code='C1')}/{rel['id']}",
                 {"proponent_id": None, "revision": resp.json()["revision"]})
    assert resp.status_code == 400


def test_cross_proceeding_references_are_refused(world):
    client = world["client"]
    pending, stop = ev("still pending"), ev("stop work")
    # C2 cannot relate an event it cannot see (stop work is C1 only).
    resp = post(client, REL.format(code="C2"), {"from_event": pending.id, "to_event": stop.id, "kind": "precedes"})
    assert resp.status_code == 404
    assert "stop work" not in resp.content.decode()
    # A C1 evidence use cannot be cited from C2, nor a C1-only passage.
    c2_event = Event.objects.create(description="Synthetic C2 follow-up", precision="unknown",
                                    created_by=world["user"])
    EventLink.objects.create(event=c2_event, proceeding=world["C2"])
    base = {"from_event": pending.id, "to_event": c2_event.id, "kind": "precedes"}
    c1_use = visible_uses(world["C1"])[0]
    assert post(client, REL.format(code="C2"), {**base, "sources": [{"evidence_use_id": c1_use.id}]}).status_code == 404
    assert post(client, REL.format(code="C2"), {**base, "sources": [{"anchor_id": ev0043_anchor().id}]}).status_code == 404
    # Both or neither on a source: invalid.
    shared = c1_anchor_shared_with_c2(world)
    assert post(client, REL.format(code="C2"),
                {**base, "sources": [{"anchor_id": shared.id, "evidence_use_id": c1_use.id}]}).status_code == 400
    assert post(client, REL.format(code="C2"), {**base, "sources": [{"direction": "supports"}]}).status_code == 400
    # Proponent must be a party of this proceeding.
    resp = post(client, REL.format(code="C2"), {**base, "kind": "causes", "proponent_id": outsider(world).id})
    assert resp.status_code == 400
    # A passage permitted in C2 works.
    resp = post(client, REL.format(code="C2"), {**base, "sources": [{"anchor_id": shared.id}]})
    assert resp.status_code == 201, resp.content
    assert "use" not in resp.json()["sources"][0], "C1's interpretation of the passage stays in C1"
    assert not EventRelation.objects.filter(proceeding=world["C2"]).exclude(id=resp.json()["id"]).exists()


def test_stale_revision_and_other_proceedings_relation(world):
    client = world["client"]
    rel = post(client, REL.format(code="C1"), {
        "from_event": ev("still pending").id, "to_event": ev("stop work").id, "kind": "precedes",
    }).json()
    url = f"{REL.format(code='C1')}/{rel['id']}"
    ok = patch(client, url, {"review_status": "reviewed", "revision": rel["revision"]})
    assert ok.status_code == 200 and ok.json()["revision"] == rel["revision"] + 1
    stale = patch(client, url, {"review_status": "rejected", "revision": rel["revision"]})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"
    assert patch(client, url, {"review_status": "rejected"}).status_code == 400
    # Another proceeding: 404 like a missing record, for every verb.
    c2_url = f"{REL.format(code='C2')}/{rel['id']}"
    missing = client.get(f"{REL.format(code='C2')}/999999")
    for resp in (client.get(c2_url), patch(client, c2_url, {"revision": 2, "kind": "precedes"}),
                 client.delete(c2_url), post(client, f"{c2_url}/sources", {"anchor_id": ev0043_anchor().id})):
        assert resp.status_code == 404 and resp.json() == missing.json()
    assert EventRelation.objects.filter(id=rel["id"]).exists()
    assert client.delete(url).status_code == 204
    assert not EventRelation.objects.filter(id=rel["id"]).exists()


def test_shared_relation_hidden_where_a_source_is_not_permitted(world):
    client = world["client"]
    pending, stop = ev("still pending"), ev("stop work")
    EventLink.objects.get_or_create(event=stop, proceeding=world["C2"])
    rel = post(client, REL.format(code="C1"), {
        "from_event": pending.id, "to_event": stop.id, "kind": "precedes", "this_case_only": False,
        "sources": [{"anchor_id": c1_anchor_shared_with_c2(world).id}],
    }).json()
    assert rel["this_case_only"] is False
    assert client.get(f"{REL.format(code='C2')}/{rel['id']}").status_code == 200
    # Adding a C1-only passage makes the whole relation invisible in C2.
    post(client, f"{REL.format(code='C1')}/{rel['id']}/sources", {"anchor_id": ev0043_anchor().id})
    resp = client.get(f"{REL.format(code='C2')}/{rel['id']}")
    assert resp.status_code == 404 and "EV-0043" not in resp.content.decode()
    assert rel["id"] not in [r["id"] for r in client.get(REL.format(code="C2")).json()]


# ------------------------------------------------------------------ incidents


def test_incident_crud_membership_and_nesting(world):
    client = world["client"]
    url = INC.format(code="C1")
    a = post(client, url, {"label": "Balcony stop-work", "summary": "Neutral summary."})
    assert a.status_code == 201, a.content
    a = a.json()
    assert a["local_id"] == "INC-1" and a["member_count"] == 0 and a["members"] == [] and a["parent"] is None
    b = post(client, url, {"label": "Approval period", "parent": "INC-1"}).json()
    assert b["local_id"] == "INC-2" and b["parent"]["local_id"] == "INC-1"
    assert post(client, url, {"label": "  "}).status_code == 400
    # Membership: visible event, role, duplicate refused.
    m = post(client, f"{url}/INC-1/events", {"event_id": ev("stop work").id, "role": "core", "note": "The instruction."})
    assert m.status_code == 201, m.content
    assert m.json()["role_label"] == "Core" and m.json()["event"]["date_label"] == "May 8, 2024"
    dup = post(client, f"{url}/INC-1/events", {"event_id": ev("stop work").id, "role": "context"})
    assert dup.status_code == 409
    post(client, f"{url}/INC-1/events", {"event_id": ev("still pending").id, "role": "contributing"})
    # The same event may sit in another incident in a different role.
    assert post(client, f"{url}/INC-2/events", {"event_id": ev("still pending").id, "role": "core"}).status_code == 201
    mid = m.json()["id"]
    upd = patch(client, f"{url}/INC-1/events/{mid}", {"role": "aftermath"})
    assert upd.status_code == 200 and upd.json()["role"] == "aftermath"
    detail = client.get(f"{url}/INC-1").json()
    assert detail["member_count"] == 2 and [c["local_id"] for c in detail["children"]] == ["INC-2"]
    assert [x["event"]["date_label"] for x in detail["members"]] == ["May 3, 2024", "May 8, 2024"]
    listed = {i["local_id"]: i for i in client.get(url).json()}
    assert listed["INC-1"]["member_count"] == 2 and listed["INC-2"]["member_count"] == 1
    # Cycle refused: INC-1 cannot be nested inside its own child, nor itself.
    resp = patch(client, f"{url}/INC-1", {"parent": "INC-2", "revision": detail["revision"]})
    assert resp.status_code == 400
    assert patch(client, f"{url}/INC-1", {"parent": "INC-1", "revision": detail["revision"]}).status_code == 400
    # Stale revision.
    ok = patch(client, f"{url}/INC-1", {"label": "Stop-work", "revision": detail["revision"]})
    assert ok.status_code == 200 and ok.json()["revision"] == detail["revision"] + 1
    stale = patch(client, f"{url}/INC-1", {"label": "x", "revision": detail["revision"]})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"
    # Remove a member, then delete the parent: the child survives without a parent.
    assert client.delete(f"{url}/INC-1/events/{mid}").status_code == 204
    assert client.delete(f"{url}/INC-1").status_code == 204
    assert client.get(f"{url}/INC-2").json()["parent"] is None
    # IDs are never reused.
    assert post(client, url, {"label": "Later"}).json()["local_id"] == "INC-3"


def test_incident_scope(world):
    client = world["client"]
    inc = post(client, INC.format(code="C1"), {"label": "C1 only"}).json()
    # Another proceeding sees nothing.
    assert client.get(f"{INC.format(code='C2')}/{inc['local_id']}").status_code == 404
    assert client.get(INC.format(code="C2")).json() == []
    assert post(client, f"{INC.format(code='C2')}/{inc['local_id']}/events",
                {"event_id": ev("still pending").id}).status_code == 404
    # A parent from another proceeding is refused.
    c2 = post(client, INC.format(code="C2"), {"label": "C2 incident"}).json()
    assert c2["local_id"] == "INC-1", "local IDs are per proceeding"
    assert post(client, INC.format(code="C2"), {"label": "x", "parent": inc["id"]}).status_code == 400
    # An event not linked to this proceeding cannot be added.
    resp = post(client, f"{INC.format(code='C2')}/INC-1/events", {"event_id": ev("stop work").id})
    assert resp.status_code == 404 and "stop work" not in resp.content.decode()
    # A member whose event is later unlinked from the proceeding disappears from the incident.
    shared = ev("still pending")
    m = post(client, f"{INC.format(code='C2')}/INC-1/events", {"event_id": shared.id}).json()
    EventLink.objects.filter(event=shared, proceeding=world["C2"]).delete()
    detail = client.get(f"{INC.format(code='C2')}/INC-1").json()
    assert detail["members"] == [] and detail["member_count"] == 0
    assert client.get(INC.format(code="C2")).json()[0]["member_count"] == 0
    assert patch(client, f"{INC.format(code='C2')}/INC-1/events/{m['id']}", {"role": "context"}).status_code == 404


def test_incident_search_provider_is_scoped(world):
    client = world["client"]
    post(client, INC.format(code="C1"), {"label": "Membrane delivery dispute", "summary": "Synthetic grouping."})
    hits = incident_search(user=world["user"], proceeding=world["C1"], query="membrane", normalized="membrane", limit=20)
    inc = Incident.objects.get(proceeding=world["C1"], local_id="INC-1")
    assert [h["url"] for h in hits] == [f"/c/C1/analysis/map?root=incident:{inc.id}"]
    assert hits[0]["kind"] == "incident" and hits[0]["title"].startswith("INC-1")
    assert incident_search(user=world["user"], proceeding=world["C2"], query="membrane",
                           normalized="membrane", limit=20) == []
    c1 = client.get("/api/proceedings/C1/search?q=membrane delivery dispute").json()
    c2 = client.get("/api/proceedings/C2/search?q=membrane delivery dispute").json()
    assert any(r["kind"] == "incident" for r in c1["results"])
    assert not any(r["kind"] == "incident" for r in c2["results"])


# ------------------------------------------------------------------ saved views


def test_views_are_owner_only_and_positions_replace(world):
    client = world["client"]
    url = VIEWS.format(code="C1")
    stop = ev("stop work")
    resp = post(client, url, {"name": "Stop-work map", "config": {"roots": [f"event:{stop.id}"], "compare": ["C2"],
                                                                  "depth": 2}})
    assert resp.status_code == 201, resp.content
    view = resp.json()
    assert view["config"]["mode"] == "union" and view["config"]["depth"] == 2 and view["positions"] == {}
    assert view["config"]["families"] == list(graph_views.FAMILIES)
    vurl = f"{url}/{view['id']}"
    put = client.put(f"{vurl}/positions", {"positions": [
        {"node_id": f"event:{stop.id}", "x": 10.5, "y": -3, "pinned": True},
        {"node_id": "incident:1", "x": 0, "y": 0, "pinned": False},
    ]}, format="json")
    assert put.status_code == 200, put.content
    assert put.json()["positions"][f"event:{stop.id}"] == {"x": 10.5, "y": -3.0, "pinned": True}
    put = client.put(f"{vurl}/positions", {"positions": [{"node_id": "claim:4", "x": 1, "y": 2}]}, format="json")
    assert put.json()["positions"] == {"claim:4": {"x": 1.0, "y": 2.0, "pinned": True}}
    assert GraphLayoutPosition.objects.filter(view_id=view["id"]).count() == 1
    bad = [{"node_id": "secret:1", "x": 0, "y": 0}], [{"node_id": "event:1", "x": "a", "y": 0}], "nope"
    for positions in bad:
        assert client.put(f"{vurl}/positions", {"positions": positions}, format="json").status_code == 400
    too_many = [{"node_id": f"event:{i}", "x": 0, "y": 0} for i in range(501)]
    assert client.put(f"{vurl}/positions", {"positions": too_many}, format="json").status_code == 400
    # Rename with revision; stale refused.
    ok = patch(client, vurl, {"name": "Renamed", "revision": view["revision"]})
    assert ok.status_code == 200 and ok.json()["name"] == "Renamed"
    assert patch(client, vurl, {"name": "x", "revision": view["revision"]}).status_code == 409
    assert [v["name"] for v in client.get(url).json()] == ["Renamed"]
    # Another proceeding's address: 404.
    assert client.get(f"{VIEWS.format(code='C2')}/{view['id']}").status_code == 404
    assert client.get(VIEWS.format(code="C2")).json() == []
    # Another user: 404, and their list is empty.
    other = get_user_model().objects.create_user(username="other", password="another-long-password")
    other_client = APIClient()
    other_client.force_authenticate(other)
    missing = other_client.get(f"{url}/999999")
    for resp in (other_client.get(vurl), patch(other_client, vurl, {"name": "x", "revision": 2}),
                 other_client.put(f"{vurl}/positions", {"positions": []}, format="json"), other_client.delete(vurl)):
        assert resp.status_code == 404 and resp.json() == missing.json()
    assert other_client.get(url).json() == []
    with pytest.raises(AnalysisError) as exc:
        graph_views.view_for(other, world["C1"], view["id"])
    assert exc.value.status == 404
    assert graph_views.view_for(world["user"], world["C1"], view["id"]).name == "Renamed"
    assert client.delete(vurl).status_code == 204
    assert not GraphView.objects.filter(id=view["id"]).exists()


def test_view_config_validation(world):
    c1 = world["C1"]
    ok = graph_views.clean_config(c1, {"roots": ["claim:1", "claim:1", "pin:3"], "compare": ["C1", "C2"],
                                       "mode": "strict", "depth": 3, "families": ["causal", "timeline"],
                                       "review": "reviewed", "include_rejected": True})
    assert ok == {"roots": ["claim:1", "pin:3"], "compare": ["C2"], "mode": "strict", "depth": 3,
                  "families": ["causal", "timeline"], "review": "reviewed", "include_rejected": True}
    assert graph_views.clean_config(c1, None)["depth"] == 1
    display = {"party": "party:1", "side": "ours", "group": "incident"}
    assert graph_views.clean_config(c1, {"display": display})["display"] == display
    bad = [
        {"nodes": []},
        {"display": {"nodes": []}},
        {"display": {"party": 1}},
        {"roots": "event:1"},
        {"roots": ["event:x"]},
        {"roots": ["case:1"]},
        {"roots": [f"event:{i}" for i in range(51)]},
        {"compare": ["NOPE"]},
        {"mode": "any"},
        {"depth": 0}, {"depth": 4}, {"depth": True}, {"depth": "2"},
        {"families": ["secret"]},
        {"review": "maybe"},
        {"include_rejected": 1},
        ["roots"],
    ]
    for config in bad:
        with pytest.raises(AnalysisError):
            graph_views.clean_config(c1, config)
    client = world["client"]
    resp = post(client, VIEWS.format(code="C1"), {"name": "Bad", "config": {"depth": 9}})
    assert resp.status_code == 400
    assert post(client, VIEWS.format(code="C1"), {"name": "", "config": {}}).status_code == 400
    # It stores a request, never data.
    view = post(client, VIEWS.format(code="C1"), {"name": "Request only", "config": {"roots": ["event:1"]}}).json()
    assert set(GraphView.objects.get(id=view["id"]).config) == set(graph_views.DEFAULTS)
    assert "description" not in json.dumps(view)

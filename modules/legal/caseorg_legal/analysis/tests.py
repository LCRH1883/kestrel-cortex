"""Legal elements, propositions and the claim-element matrix."""

import json

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.authorities.models import AuthorityPinpoint, PinpointUse
from caseorg_core.documents.models import UseGrant

from . import seed as analysis_seed
from .models import ElementProposition, FactualProposition, LegalElement
from .services.propositions import search_provider


@pytest.fixture
def aw(world):  # noqa: F811 - fixture reuse
    analysis_seed.seed(world["user"])
    return world


def matrix(client, code="C1", claim="A12"):
    resp = client.get(f"/api/proceedings/{code}/analysis/issue-matrix?claim={claim}")
    assert resp.status_code == 200, resp.content
    return resp.json()


def _prop_rows(claim_row):
    rows = list(claim_row["propositions"])
    for e in claim_row["elements"]:
        rows += e["propositions"]
    return {r["proposition"]["local_id"]: r for r in rows}


def test_matrix_shows_elements_both_sides_and_paper(aw):
    """Matrix path: C1 A12 → element → P1 → EV-0042 p.5 → leaves 143 and 157."""
    m = matrix(aw["client"])
    a12 = m["claims"][0]
    assert a12["local_id"] == "A12"
    labels = [e["label"] for e in a12["elements"]]
    assert labels[0] == "Northgate gave an instruction to stop work" and len(labels) == 3
    rows = _prop_rows(a12)
    p1 = rows["P1"]["proposition"]
    ev42 = p1["evidence"]["supports"][0]
    assert ev42["label"] == "EV-0042" and ev42["page_start"] == 5 and ev42["proposition"]["local_id"] == "P1"
    assert ev42["claim"] is None
    assert {(p["edition"], p["volume"], p["tab"], p["leaf"]) for p in ev42["paper"]} == {(1, 2, "7", 143), (2, 2, "7", 157)}
    # Both sides: P2 is disputed with contrary material; P3 is Northgate's competing account.
    p2 = rows["P2"]["proposition"]
    assert p2["dispute_state"] == "disputed" and p2["evidence"]["contradicts"][0]["label"] == "EV-0043"
    assert {p["party"]["short_name"]: p["stance"] for p in p2["positions"]} == {"Lee": "alleges", "Northgate": "denies"}
    assert rows["P3"]["role"] == "challenges" and rows["P3"]["proposition"]["advanced_by"]["short_name"] == "Northgate"
    # Zero support is a coverage gap, never a finding.
    p3_gaps = {g["code"] for g in rows["P3"]["proposition"]["gaps"]}
    assert "no_support" in p3_gaps
    # Element authority pinpoint is on the element, not repeated at claim level.
    basis = a12["elements"][1]
    assert basis["authorities"][0]["element"]["id"] == basis["id"]
    assert all(a["element"] is None for a in a12["authorities"])
    # Occurrences vs distinct originals.
    assert p1["counts"]["supports"] == {"uses": 1, "distinct_sources": 1, "origins": 1}


def test_other_proceeding_sees_its_own_explanation_and_paper_only(aw):
    """Switching to C2: same passage, separate C2 explanation, C2 leaf 88."""
    c2 = matrix(aw["client"], "C2", "A8")
    rows = _prop_rows(c2["claims"][0])
    use = rows["P1"]["proposition"]["evidence"]["supports"][0]
    assert use["explanation"].startswith("C2 reading")
    assert {(p["edition"], p["volume"], p["tab"], p["leaf"]) for p in use["paper"]} == {(1, 1, "12", 88)}
    raw = json.dumps(c2)
    for c1_only in ("Northgate's own email", "site manager", "Halvorsen", '"leaf": 143'):
        assert c1_only not in raw
    # C1's proposition cannot be read through C2's address.
    assert aw["client"].get("/api/proceedings/C2/analysis/propositions/P2").status_code == 404


def test_revoked_grant_hides_proposition_evidence_at_read_time(aw):
    use = EvidenceUse.objects.get(proposition__proceeding__code="C1", proposition__local_id="P1")
    UseGrant.objects.filter(acquisition=use.acquisition, proceeding__code="C1").update(status=UseGrant.Status.REVOKED)
    p1 = _prop_rows(matrix(aw["client"])["claims"][0])["P1"]["proposition"]
    assert p1["evidence"]["supports"] == []
    assert "no_support" in {g["code"] for g in p1["gaps"]}
    assert FactualProposition.objects.filter(local_id="P1", proceeding__code="C1").exists(), "hidden, not deleted"


def test_create_proposition_link_and_passage_through_the_api(aw):
    client = aw["client"]
    element = LegalElement.objects.get(claim__local_id="A12", order=2)
    # The next id follows the highest one already seeded in C1 (later seed steps add more propositions).
    highest = max(int(p.local_id[1:]) for p in FactualProposition.objects.filter(proceeding__code="C1"))
    resp = client.post(
        "/api/proceedings/C1/analysis/propositions",
        {"text": "Work stopped for eleven days.", "link": {"claim": "A12", "element_id": element.id, "role": "supports"}},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    new_id = resp.json()["local_id"]
    assert new_id == f"P{highest + 1}"
    anchor_id = EvidenceUse.objects.get(proposition__local_id="P1", proceeding__code="C1").anchor_id
    body = {"proposition": new_id, "anchor_id": anchor_id, "direction": "context", "explanation": "Dates the pause."}
    resp = client.post("/api/proceedings/C1/evidence-uses", body, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.json()["claim"] is None and resp.json()["target"] == new_id
    assert client.post("/api/proceedings/C1/evidence-uses", body, format="json").status_code == 409
    rows = _prop_rows(matrix(client)["claims"][0])
    assert rows[new_id]["proposition"]["evidence"]["context"][0]["explanation"] == "Dates the pause."
    # The reader's per-source list includes the proposition use without breaking claim-only consumers.
    listed = client.get("/api/proceedings/C1/evidence-uses?label=EV-0042").json()
    assert any(u["target"] == new_id and u["claim"] is None for u in listed)
    # Neither target: refused.
    resp = client.post("/api/proceedings/C1/evidence-uses", {"anchor_id": anchor_id, "direction": "supports"}, format="json")
    assert resp.status_code == 400


def test_stale_revision_is_refused(aw):
    client = aw["client"]
    url = "/api/proceedings/C1/analysis/propositions/P2"
    rev = client.get(url).json()["revision"]
    ok = client.patch(url, {"dispute_state": "admitted", "revision": rev}, format="json")
    assert ok.status_code == 200 and ok.json()["revision"] == rev + 1
    stale = client.patch(url, {"dispute_state": "disputed", "revision": rev}, format="json")
    assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"
    assert client.patch(url, {"dispute_state": "disputed"}, format="json").status_code == 400


def test_references_from_another_proceeding_are_refused(aw):
    client = aw["client"]
    c2_party = aw["C2"].parties.first()
    resp = client.post("/api/proceedings/C1/analysis/propositions", {"text": "x", "advanced_by_id": c2_party.id}, format="json")
    assert resp.status_code == 400
    resp = client.post("/api/proceedings/C1/analysis/propositions/P1/links", {"claim": "A8"}, format="json")
    assert resp.status_code in (201, 404)  # C1 has its own A8; it must be C1's
    if resp.status_code == 201:
        assert ElementProposition.objects.get(id=resp.json()["link_id"]).claim.proceeding.code == "C1"
    c2_element = LegalElement.objects.create(claim=aw["C2"].claims.get(local_id="A8"), label="C2 only", created_by=aw["user"])
    resp = client.post("/api/proceedings/C1/analysis/propositions/P1/links",
                       {"claim": "A12", "element_id": c2_element.id}, format="json")
    assert resp.status_code == 400
    assert client.patch(f"/api/proceedings/C1/analysis/elements/{c2_element.id}", {"label": "y", "revision": 1},
                        format="json").status_code == 404
    # A C1 proposition cannot receive a passage through C2's route.
    anchor_id = EvidenceUse.objects.filter(proceeding__code="C2").first().anchor_id
    resp = client.post("/api/proceedings/C2/evidence-uses",
                       {"proposition": "P3", "anchor_id": anchor_id, "direction": "supports"}, format="json")
    assert resp.status_code == 404


def test_element_nesting_cannot_loop(aw):
    client = aw["client"]
    first, second = LegalElement.objects.filter(claim__local_id="A12", claim__proceeding__code="C1")[:2]
    resp = client.patch(f"/api/proceedings/C1/analysis/elements/{second.id}",
                        {"parent_id": first.id, "revision": second.revision}, format="json")
    assert resp.status_code == 200
    first.refresh_from_db()
    resp = client.patch(f"/api/proceedings/C1/analysis/elements/{first.id}",
                        {"parent_id": second.id, "revision": first.revision}, format="json")
    assert resp.status_code == 400


def test_proposition_with_linked_passages_is_not_deleted(aw):
    resp = aw["client"].delete("/api/proceedings/C1/analysis/propositions/P1")
    assert resp.status_code == 409 and resp.json()["code"] == "has_dependents"
    assert aw["client"].delete("/api/proceedings/C1/analysis/propositions/P3").status_code == 204


def test_pinpoint_attaches_to_an_element_through_the_authorities_api(aw):
    client = aw["client"]
    element = LegalElement.objects.get(claim__local_id="A12", order=0)
    pin = AuthorityPinpoint.objects.filter(authority__neutral_citation="2008 SCC 8").first()
    resp = client.post(f"/api/proceedings/C1/pinpoints/{pin.id}/uses",
                       {"element_id": element.id, "role": "limiting"}, format="json")
    assert resp.status_code == 201, resp.content
    assert PinpointUse.objects.get(id=resp.json()["id"]).claim_id == element.claim_id
    a12 = matrix(client)["claims"][0]
    assert [a["pinpoint"]["id"] for a in a12["elements"][0]["authorities"]] == [pin.id]
    # Still part of the claim worksheet's authorities.
    brief = client.get("/api/proceedings/C1/claims/A12/brief").json()
    assert any(a["element"] and a["element"]["id"] == element.id for a in brief["authorities"])
    # Through C2's route the element is not found.
    assert client.post(f"/api/proceedings/C2/pinpoints/{pin.id}/uses", {"element_id": element.id},
                       format="json").status_code == 404


def test_search_finds_propositions_in_their_own_proceeding_only(aw):
    user = aw["user"]
    c1 = search_provider(user=user, proceeding=aw["C1"], query="pending", normalized="pending", limit=10)
    assert [h["title"].split(" · ")[0] for h in c1] == ["P1"]
    c3 = search_provider(user=user, proceeding=aw["C3"], query="pending", normalized="pending", limit=10)
    assert c3 == []


def test_evidence_use_needs_a_target(aw):
    use = EvidenceUse.objects.filter(proceeding__code="C1").first()
    with pytest.raises(IntegrityError), transaction.atomic():
        EvidenceUse.objects.create(
            proceeding=use.proceeding, evidence_item=use.evidence_item, acquisition=use.acquisition,
            anchor=use.anchor, direction="supports", author=aw["user"],
        )


def test_seed_reset_removes_analysis_rows(aw, monkeypatch):
    call_command("seed_demo", "--reset", "--no-files")
    # Recreated idempotently on the fresh synthetic world.
    assert analysis_seed.seed(aw["user"])
    assert FactualProposition.objects.filter(proceeding__code="C1").count() == 3

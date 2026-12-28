from caseorg_core.citations.testing import make_source
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import EvidenceUse

from .models import FactualProposition


def select_passage(world):
    line = "Before: gate closed. Gate closed. After: crew waited."
    text = "Gate closed."
    item, version, _ = make_source(world["user"], world["C1"], "EV-7301", [(line, "embedded")])
    start = line.index(text)
    res = world["client"].post("/api/proceedings/C1/anchors", {
        "label": item.label, "version": version.number, "page": 1,
        "start": start, "end": start + len(text), "reuse": True,
    }, format="json")
    assert res.status_code == 201, res.content
    return item, res.json()


def test_create_proposition_and_link_claim_using_the_exact_same_passage(world):
    _, anchor = select_passage(world)
    client = world["client"]
    resp = client.post("/api/proceedings/C1/analysis/propositions/from-passage", {
        "text": "The site gate was closed.", "anchor_id": anchor["id"],
    }, format="json")
    assert resp.status_code == 201, resp.content
    new = resp.json()
    assert new["use"]["anchor_id"] == anchor["id"]
    assert new["use"]["direction"] == "context"
    assert new["use"]["quote"] == "Gate closed."
    assert new["use"]["segments"] == anchor["segments"]
    assert EvidenceUse.objects.get(id=new["use"]["id"]).proposition.local_id == new["local_id"]
    detail = client.get(f"/api/proceedings/C1/analysis/propositions/{new['local_id']}").json()
    assert detail["links"] == []
    use, = detail["evidence_uses"]
    assert (use["anchor_id"], use["direction"], use["quote"]) == (anchor["id"], "context", "Gate closed.")
    original = client.get(f"/api/proceedings/C1/anchors/{anchor['id']}").json()
    assert original["prefix"] == "Before: gate closed. "
    assert original["suffix"] == " After: crew waited."

    claim = client.post("/api/proceedings/C1/evidence-uses", {
        "claim": "A12", "anchor_id": anchor["id"], "direction": "supports",
    }, format="json")
    assert claim.status_code == 201 and claim.json()["anchor_id"] == anchor["id"]
    event = client.post("/api/proceedings/C1/events", {
        "description": "Gate closed", "precision": "unknown", "source": {"anchor_id": anchor["id"]},
    }, format="json")
    assert event.status_code == 201, event.content
    assert event.json()["accounts"][0]["source"]["anchor_id"] == anchor["id"]


def test_proposition_is_rolled_back_when_evidence_cannot_be_linked(world):
    item, anchor = select_passage(world)
    client = world["client"]
    count = FactualProposition.objects.count()
    body = {"text": "The site gate was closed.", "anchor_id": anchor["id"]}
    assert client.post("/api/proceedings/C2/analysis/propositions/from-passage", body, format="json").status_code == 404
    item.area = "correspondence"
    item.save(update_fields=["area"])
    assert client.post("/api/proceedings/C1/analysis/propositions/from-passage", body, format="json").status_code == 400
    assert FactualProposition.objects.count() == count


def test_a_sealed_passage_cannot_create_a_proposition(world):
    item, anchor = select_passage(world)
    client = world["client"]
    count = FactualProposition.objects.count()
    restriction = client.post("/api/restrictions", {
        "label": item.label, "category": "sealed", "basis": "Synthetic sealing order",
    }, format="json")
    assert restriction.status_code == 201, restriction.content
    resp = client.post("/api/proceedings/C1/analysis/propositions/from-passage", {
        "text": "The site gate was closed.", "anchor_id": anchor["id"],
    }, format="json")
    assert resp.status_code == 404
    assert FactualProposition.objects.count() == count

def test_unlinked_proposition_detail_respects_current_source_access(world):
    item, anchor = select_passage(world)
    client = world["client"]
    url = "/api/proceedings/C1/analysis/propositions"
    prop = client.post(f"{url}/from-passage", {
        "text": "The site gate was closed.", "anchor_id": anchor["id"],
    }, format="json").json()
    detail = f"{url}/{prop['local_id']}"
    assert client.get(detail.replace("/C1/", "/C2/")).status_code == 404
    restriction = client.post("/api/restrictions", {
        "label": item.label, "category": "sealed", "basis": "Synthetic sealing order",
    }, format="json")
    assert restriction.status_code == 201
    assert client.get(detail).json()["evidence_uses"] == []

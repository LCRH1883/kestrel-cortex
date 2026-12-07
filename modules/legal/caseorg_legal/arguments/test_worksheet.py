"""One claim worksheet shows both sides, law, dates and paper location."""

import json

from django.core.management import call_command

from caseorg_legal.authorities.models import Authority, PinpointUse
from caseorg_core.chronology.models import Event, EventAccount
from caseorg_core.documents.models import UseGrant

from .legal_fixtures import seed_layers, world  # noqa: F401 - pytest fixture
from .models import Argument, ArgumentEvidence, EvidenceUse
from .services import argument_search_provider


def brief(client, code="C1", local_id="A12"):
    resp = client.get(f"/api/proceedings/{code}/claims/{local_id}/brief")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_worksheet_shows_both_sides_law_dates_and_paper(world):
    b = brief(world["client"])
    # Each party's response.
    assert {p["party"]["short_name"]: p["stance"] for p in b["positions"]} == {"Lee": "alleges", "Northgate": "not_answered"}
    # Material on both sides.
    directions = {u["label"]: u["direction"] for u in b["evidence_uses"]}
    assert directions == {"EV-0042": "supports", "EV-0043": "contradicts"}
    assert [a["side"] for a in b["arguments"]] == ["ours", "opposing"]
    ours, theirs = b["arguments"]
    assert ours["party"]["short_name"] == "Lee" and theirs["party"]["short_name"] == "Northgate"
    assert {e["role"] for e in ours["evidence"]} == {"supports", "context"}
    assert ours["open_questions"]
    # Law.
    assert len(b["authorities"]) == 3 and ours["authorities"][0]["pinpoint"]["label"] == "paras. 14–16"
    # Dates.
    assert [e["claim_role"] for e in b["events"]] == ["core", "earlier_context", "later_context"]
    # Paper location: EV-0042 p.5 → edition 1 vol 2 tab 7 leaf 143; edition 2 leaf 157.
    ev42 = next(u for u in b["evidence_uses"] if u["label"] == "EV-0042")
    assert {(p["edition"], p["volume"], p["tab"], p["leaf"]) for p in ev42["paper"]} == {(1, 2, "7", 143), (2, 2, "7", 157)}
    assert all(p["source_page"] == 5 for p in ev42["paper"])
    # Paper travels with the evidence inside each argument too.
    assert any(e["use"]["paper"] for e in ours["evidence"])


def test_other_proceedings_paper_and_arguments_do_not_leak(world):
    client = world["client"]
    c2 = brief(client, "C2", "A8")
    assert c2["arguments"] == [] and c2["authorities"] == []
    assert {(p["edition"], p["volume"], p["tab"], p["leaf"]) for p in c2["evidence_uses"][0]["paper"]} == {(1, 1, "12", 88)}
    c3 = brief(client, "C3", "A19")
    assert c3["evidence_uses"][0]["paper"] == [], "C3 has no paper placement"
    raw = json.dumps(c2)
    assert "Halvorsen" not in raw and "site manager" not in raw


def test_revoked_grant_hides_argument_evidence(world):
    ev43 = EvidenceUse.objects.get(claim__local_id="A12", evidence_item__label="EV-0043")
    UseGrant.objects.filter(acquisition=ev43.acquisition).update(status=UseGrant.Status.REVOKED)
    b = brief(world["client"])
    assert [u["label"] for u in b["evidence_uses"]] == ["EV-0042"]
    for arg in b["arguments"]:
        assert all(e["use"]["label"] == "EV-0042" for e in arg["evidence"])
    assert ArgumentEvidence.objects.filter(evidence_use=ev43).count() == 2, "hidden, not deleted"


def test_argument_crud_and_invariants(world):
    client = world["client"]
    c2_party = world["C2"].parties.first()
    resp = client.post("/api/proceedings/C1/claims/A3/arguments",
                       {"title": "T", "party_id": c2_party.id}, format="json")
    assert resp.status_code == 400, "party from another proceeding"
    lee = world["C1"].parties.get(party__short_name="Lee")
    resp = client.post("/api/proceedings/C1/claims/A3/arguments",
                       {"title": "Notice was delivered by hand", "text": "Reasoning", "party_id": lee.id}, format="json")
    assert resp.status_code == 201, resp.content
    arg = resp.json()
    assert (arg["side"], arg["status"], arg["claim"]) == ("ours", "draft", "A3")
    # Evidence from another proceeding (C2's use) is a 404 here.
    c2_use = EvidenceUse.objects.get(proceeding=world["C2"])
    assert client.post(f"/api/proceedings/C1/arguments/{arg['id']}/evidence",
                       {"use_id": c2_use.id, "role": "supports"}, format="json").status_code == 404
    c1_use = EvidenceUse.objects.filter(proceeding=world["C1"]).first()
    resp = client.post(f"/api/proceedings/C1/arguments/{arg['id']}/evidence",
                       {"use_id": c1_use.id, "role": "contradicts"}, format="json")
    assert resp.status_code == 201 and resp.json()["evidence"][0]["role"] == "contradicts"
    assert client.post(f"/api/proceedings/C1/arguments/{arg['id']}/evidence",
                       {"use_id": c1_use.id, "role": "supports"}, format="json").status_code == 409
    # Arguments are addressed through their proceeding.
    assert client.get(f"/api/proceedings/C2/arguments/{arg['id']}").status_code == 404
    resp = client.patch(f"/api/proceedings/C1/arguments/{arg['id']}", {"status": "final"}, format="json")
    assert resp.json()["status"] == "final"
    assert client.delete(f"/api/proceedings/C2/arguments/{arg['id']}").status_code == 404
    assert client.delete(f"/api/proceedings/C1/arguments/{arg['id']}").status_code == 204
    assert not Argument.objects.filter(id=arg["id"]).exists()


def test_argument_search_is_scoped(world):
    c1 = argument_search_provider(user=world["user"], proceeding=world["C1"], query="pending",
                                  normalized="pending", limit=10)
    c2 = argument_search_provider(user=world["user"], proceeding=world["C2"], query="pending",
                                  normalized="pending", limit=10)
    assert c1 and c1[0]["url"] == "/c/C1/claims/A12?tab=arguments" and c2 == []
    hits = world["client"].get("/api/proceedings/C1/search?q=site manager").json()["results"]
    assert {"argument", "event"} <= {h["kind"] for h in hits}


def _counts():
    return (Argument.objects.count(), ArgumentEvidence.objects.count(), EvidenceUse.objects.count(),
            Authority.objects.count(), PinpointUse.objects.count(), Event.objects.count(),
            EventAccount.objects.count())


def test_seed_is_idempotent_and_reset_safe(world):
    before = _counts()
    seed_layers(world["user"])
    assert _counts() == before
    # A user-made account citing a synthetic use must not block the reset (PROTECT).
    use = EvidenceUse.objects.filter(proceeding=world["C1"], claim__local_id="A2").first()
    shared = Event.objects.get(description__contains="still pending")
    world["client"].post(f"/api/proceedings/C1/events/{shared.id}/accounts",
                         {"relation": "later_account", "use_id": use.id}, format="json")
    call_command("seed_demo", "--reset", "--no-files")
    assert (Argument.objects.count(), Authority.objects.count(), Event.objects.count(), PinpointUse.objects.count()) == (0, 0, 0, 0)
    seed_layers(world["user"])
    assert _counts() == before

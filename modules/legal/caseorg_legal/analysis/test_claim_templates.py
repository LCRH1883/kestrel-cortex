"""CF6 claim templates: built-in checklists, preview tree, apply (and asking before a second copy), save as."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_legal.analysis.models import ClaimTemplate, LegalElement

PASSWORD = "a-long-test-password"


@pytest.fixture
def api(db):
    get_user_model().objects.create_user("tester", password=PASSWORD)
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture
def case(db):
    return Proceeding.objects.create(label="Harbourline v. Calder", code="HV")


def _template(api, name):
    return next(t for t in api.get("/api/analysis/claim-templates").json() if t["name"] == name)


def test_built_in_library_is_sourced_and_marked_not_advice(api):
    rows = api.get("/api/analysis/claim-templates").json()
    assert [r["name"] for r in rows] == ["Breach of contract", "Conversion", "Negligence", "Negligent misrepresentation"]
    for row in rows:
        assert row["built_in"] and row["jurisdiction"] == "BC" and row["reviewed_on"]
        assert "not legal advice" in row["source_note"]
    contract = rows[0]
    assert contract["elements"][0] == {"text": "A contract existed", "children": [
        {"text": "Offer and acceptance", "children": []}, {"text": "Consideration", "children": []},
        {"text": "Terms certain enough to enforce", "children": []}]}
    assert contract["element_count"] == 8
    # Listing again does not seed twice.
    api.get("/api/analysis/claim-templates")
    assert ClaimTemplate.objects.count() == 4


def test_apply_adds_a_claim_with_elements_to_review_and_asks_before_a_second_copy(api, case):
    ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Existing", order=1)
    tid = _template(api, "Breach of contract")["id"]
    res = api.post(f"/api/proceedings/HV/analysis/claim-templates/{tid}/apply", {}, format="json")
    assert res.status_code == 201, res.content
    assert res.json() == {"local_id": "A2", "title": "Breach of contract", "elements": 8}
    claim = ClaimIssue.objects.get(proceeding=case, local_id="A2")
    assert claim.order == 2
    elements = list(claim.elements.order_by("id"))
    assert {e.review_status for e in elements} == {"proposed"}
    assert {e.template_source for e in elements} == {"Breach of contract"}
    top = [e.label for e in elements if e.parent_id is None]
    assert top == ["A contract existed", "Its terms", "Breach of a term", "Loss caused by the breach", "Amount of loss"]
    assert [e.label for e in elements if e.parent and e.parent.label == "A contract existed"] == [
        "Offer and acceptance", "Consideration", "Terms certain enough to enforce"]

    again = api.post(f"/api/proceedings/HV/analysis/claim-templates/{tid}/apply", {}, format="json")
    assert again.status_code == 409 and again.json()["code"] == "already_applied"
    assert "A2" in again.json()["detail"]
    assert ClaimIssue.objects.filter(proceeding=case).count() == 2
    confirmed = api.post(f"/api/proceedings/HV/analysis/claim-templates/{tid}/apply", {"confirm": True}, format="json")
    assert confirmed.status_code == 201 and confirmed.json()["local_id"] == "A3"


def test_save_as_template_and_add_to_every_new_case(api, case):
    tid = _template(api, "Conversion")["id"]
    api.post(f"/api/proceedings/HV/analysis/claim-templates/{tid}/apply", {"title": "Containers kept"}, format="json")
    claim = ClaimIssue.objects.get(proceeding=case, local_id="A1")
    assert claim.title == "Containers kept"
    extra = claim.elements.first()
    LegalElement.objects.create(claim=claim, parent=extra, label="Bill of lading names us", order=0,
                                created_by=extra.created_by)

    res = api.post("/api/proceedings/HV/claims/A1/save-as-template",
                   {"name": "Carrier kept goods", "add_to_new_cases": True}, format="json")
    assert res.status_code == 201, res.content
    mine = res.json()
    assert (mine["built_in"], mine["add_to_new_cases"], mine["element_count"]) == (False, True, 4)
    assert mine["elements"][0]["children"] == [{"text": "Bill of lading names us", "children": []}]
    assert api.post("/api/proceedings/HV/claims/A1/save-as-template", {"name": "carrier kept goods"},
                    format="json").status_code == 409
    empty = ClaimIssue.objects.create(proceeding=case, local_id="A9", title="Empty", order=9)
    assert api.post(f"/api/proceedings/HV/claims/{empty.local_id}/save-as-template", {"name": "X"},
                    format="json").status_code == 400

    # A case started now gets the template as its first claim.
    started = api.post("/api/proceedings", {"label": "Tern Marine"}, format="json")
    assert started.status_code == 201, started.content
    new_claims = ClaimIssue.objects.filter(proceeding__code=started.json()["code"])
    assert [(c.local_id, c.title) for c in new_claims] == [("A1", "Carrier kept goods")]
    assert new_claims[0].elements.count() == 4

    # Built-ins cannot be deleted or renamed; the user's own can be switched off and deleted.
    assert api.delete(f"/api/analysis/claim-templates/{tid}").status_code == 400
    assert api.patch(f"/api/analysis/claim-templates/{tid}", {"name": "X"}, format="json").status_code == 400
    assert api.patch(f"/api/analysis/claim-templates/{mine['id']}", {"add_to_new_cases": False},
                     format="json").json()["add_to_new_cases"] is False
    assert api.delete(f"/api/analysis/claim-templates/{mine['id']}").status_code == 204


def test_a_proposed_template_element_is_accepted_at_its_revision(api, case):
    tid = _template(api, "Conversion")["id"]
    assert api.post(f"/api/proceedings/HV/analysis/claim-templates/{tid}/apply", {}, format="json").status_code == 201
    rows = api.get("/api/proceedings/HV/claims/A1/elements").json()
    first = rows[0]
    assert first["review_status"] == "proposed"
    url = f"/api/proceedings/HV/analysis/elements/{first['id']}"
    res = api.patch(url, {"revision": first["revision"], "review_status": "reviewed"}, format="json")
    assert res.status_code == 200, res.content
    assert res.json()["review_status"] == "reviewed"
    assert LegalElement.objects.get(id=first["id"]).review_status == "reviewed"
    # Accepting from an older copy is refused, not applied twice.
    stale = api.patch(url, {"revision": first["revision"], "review_status": "reviewed"}, format="json")
    assert stale.status_code == 409

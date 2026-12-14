import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import grant, make_source
from caseorg_core.documents.models import UseGrant

from .models import EvidenceUse

PASSWORD = "a-long-test-password"
PAGE = "To confirm the current position:\nThe approval request is still pending.\nRegards"


@pytest.fixture
def user(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture
def procs(user):
    return {p.code: p for p in Proceeding.objects.all()}


@pytest.fixture
def source(user, procs):
    """EV-8001 visible in C1 and C2 (separate acquisitions of the same bytes), not in C3."""
    item, version, acq_c1 = make_source(user, procs["C1"], "EV-8001", [(PAGE, "embedded")])
    acq_c2 = grant(user, procs["C2"], item, version.blob)
    return item, version, acq_c1, acq_c2


def anchor(client, code="C1"):
    start = PAGE.index("The approval")
    resp = client.post(f"/api/proceedings/{code}/anchors",
                       {"label": "EV-8001", "version": 1, "page": 1, "start": start, "end": start + 38}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()["id"]


def link(client, code="C1", **body):
    return client.post(f"/api/proceedings/{code}/evidence-uses", body, format="json")


def test_link_passage_to_claim_appears_in_brief_and_counts(client, source):
    a = anchor(client)
    resp = link(client, claim="A2", anchor_id=a, direction="supports", explanation="Still pending on May 3")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["quote"] == "The approval request is still pending."
    assert body["acquisition_id"] == source[2].id, "defaults to the earliest permitted copy"

    brief = client.get("/api/proceedings/C1/claims/A2/brief").json()
    use = brief["evidence_uses"][0]
    for key in ("id", "direction", "explanation", "quote", "label", "version", "page_start", "anchor_id", "origin"):
        assert key in use
    assert (use["label"], use["version"], use["page_start"], use["origin"]) == ("EV-8001", 1, 1, "embedded")
    assert "No evidence linked yet" not in brief["gaps"]

    claims = {c["local_id"]: c for c in client.get("/api/proceedings/C1/claims").json()}
    assert claims["A2"]["evidence"]["supports"] == 1 and claims["A2"]["evidence"]["contradicts"] == 0
    assert claims["A3"]["evidence"]["supports"] == 0

    listed = client.get("/api/proceedings/C1/claims/A2/evidence-uses").json()
    assert [u["id"] for u in listed] == [body["id"]]
    by_source = client.get("/api/proceedings/C1/evidence-uses?label=EV-8001&v=1").json()
    assert [u["id"] for u in by_source] == [body["id"]]


def test_duplicate_link_is_409(client, source):
    a = anchor(client)
    assert link(client, claim="A2", anchor_id=a, direction="supports").status_code == 201
    assert link(client, claim="A2", anchor_id=a, direction="contradicts").status_code == 409


def test_reselecting_a_passage_does_not_duplicate_its_link(client, source):
    first, again = anchor(client), anchor(client)
    assert first != again
    assert link(client, claim="A2", anchor_id=first, direction="supports").status_code == 201
    assert link(client, claim="A2", anchor_id=again, direction="context").status_code == 409
    assert link(client, claim="A3", anchor_id=again, direction="supports").status_code == 201
    other = client.post("/api/proceedings/C1/anchors", {
        "label": "EV-8001", "version": 1, "page": 1, "start": 0, "end": 10,
    }, format="json").json()["id"]
    assert link(client, claim="A2", anchor_id=other, direction="context").status_code == 201


def test_region_links_distinguish_different_observations(client, source):
    def link_region(description):
        region = client.post("/api/proceedings/C1/anchors", {
            "label": "EV-8001", "version": 1, "page": 1, "rect": [0, 0, 0.5, 0.5], "description": description,
        }, format="json").json()
        return link(client, claim="A2", anchor_id=region["id"], direction="context").status_code

    assert link_region("Dated stamp") == 201
    assert link_region("Dated stamp") == 409
    assert link_region("Signature") == 201


def test_same_anchor_used_in_another_permitted_proceeding(client, source):
    a = anchor(client)
    resp = link(client, "C2", claim="A8", anchor_id=a, direction="context")
    assert resp.status_code == 201, resp.content
    assert resp.json()["acquisition_id"] == source[3].id, "C2 relies on its own copy"


def test_rejects_claim_from_other_proceeding_and_unknown_claim(client, source):
    a = anchor(client)
    # A45 exists only in C1 (50 claims); C2 has 20.
    assert link(client, "C2", claim="A45", anchor_id=a, direction="supports").status_code == 404
    assert link(client, claim="A999", anchor_id=a, direction="supports").status_code == 404


def test_rejects_source_not_permitted_in_proceeding(client, source):
    a = anchor(client)
    assert link(client, "C3", claim="A19", anchor_id=a, direction="context").status_code == 404
    assert EvidenceUse.objects.count() == 0


def test_rejects_acquisition_from_other_proceeding_or_other_bytes(client, source, user, procs):
    a = anchor(client)
    # C2's copy is not permitted in C1.
    resp = link(client, claim="A2", anchor_id=a, direction="supports", acquisition_id=source[3].id)
    assert resp.status_code == 400
    # A copy of different bytes on another item.
    _, _, other = make_source(user, procs["C1"], "EV-8002", [("Other", "embedded")])
    resp = link(client, claim="A2", anchor_id=a, direction="supports", acquisition_id=other.id)
    assert resp.status_code == 400
    # A pending (unreviewed) grant is not enough either.
    pending = grant(user, procs["C1"], source[0], source[1].blob, status=UseGrant.Status.PENDING)
    resp = link(client, claim="A2", anchor_id=a, direction="supports", acquisition_id=pending.id)
    assert resp.status_code == 400
    assert EvidenceUse.objects.count() == 0


def test_revoked_grant_hides_use_everywhere(client, source):
    a = anchor(client)
    use_id = link(client, claim="A2", anchor_id=a, direction="contradicts").json()["id"]
    UseGrant.objects.filter(acquisition=source[2]).update(status=UseGrant.Status.REVOKED)
    assert client.get("/api/proceedings/C1/claims/A2/brief").json()["evidence_uses"] == []
    assert client.get("/api/proceedings/C1/claims/A2/evidence-uses").json() == []
    assert client.get("/api/proceedings/C1/evidence-uses?label=EV-8001").json() == []
    claims = {c["local_id"]: c for c in client.get("/api/proceedings/C1/claims").json()}
    assert claims["A2"]["evidence"]["contradicts"] == 0
    assert client.delete(f"/api/proceedings/C1/evidence-uses/{use_id}").status_code == 404
    # Re-approval restores it (the row was never deleted).
    UseGrant.objects.filter(acquisition=source[2]).update(status=UseGrant.Status.APPROVED)
    assert len(client.get("/api/proceedings/C1/claims/A2/evidence-uses").json()) == 1


def test_delete_own_use_only(client, source, user):
    a = anchor(client)
    use_id = link(client, claim="A2", anchor_id=a, direction="supports").json()["id"]
    other = get_user_model().objects.create_user("someone", password=PASSWORD)
    c2 = APIClient()
    c2.login(username="someone", password=PASSWORD)
    assert c2.delete(f"/api/proceedings/C1/evidence-uses/{use_id}").status_code == 403
    assert client.delete(f"/api/proceedings/C2/evidence-uses/{use_id}").status_code == 404
    assert client.delete(f"/api/proceedings/C1/evidence-uses/{use_id}").status_code == 204
    assert not EvidenceUse.objects.exists()
    assert other  # silence unused


def test_bad_direction_and_missing_anchor(client, source):
    a = anchor(client)
    assert link(client, claim="A2", anchor_id=a, direction="maybe").status_code == 400
    assert link(client, claim="A2", anchor_id=999999, direction="supports").status_code == 404


@pytest.mark.parametrize("area", ["correspondence", "court_documents"])
def test_only_evidence_supports_a_claim(client, source, area):
    """A letter or a court document is not evidence: it is converted (a separate EV copy) before it is linked."""
    from caseorg_core.documents.models import EvidenceItem

    a = anchor(client)
    EvidenceItem.objects.filter(pk=source[0].pk).update(area=area)
    resp = link(client, claim="A2", anchor_id=a, direction="supports")
    assert resp.status_code == 400 and "Convert it to evidence" in resp.json()["detail"]
    assert EvidenceUse.objects.count() == 0

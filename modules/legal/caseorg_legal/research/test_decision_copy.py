"""Getting the text of a saved decision. No live request: A2AJ is a stand-in, and any real connection fails."""

import json

import pytest

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.citations.testing import make_source
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.authorities.models import Authority

from .models import ResearchRequestLog
from .tests import enabled, fake, fetch_payload, no_real_network  # noqa: F401 - pytest fixtures

TEXT = "Ames v. Birch\n\n[1] The lease began in the spring.\n\n[2] No answer was sent.\n"


@pytest.fixture
def ames(enabled):  # noqa: F811
    return Authority.objects.create(style_of_cause="Bhasin v. Hrynew", neutral_citation="2014 SCC 71",
                                    notes="PRIVATE NOTE", created_by=enabled["user"])


def press(world, authority, code="C1"):  # noqa: F811
    return world["client"].post(f"/api/proceedings/{code}/research/authorities/{authority.id}/copy")


def test_off_means_no_request(world, fake):  # noqa: F811
    authority = Authority.objects.create(style_of_cause="x", neutral_citation="2014 SCC 71", created_by=world["user"])
    resp = press(world, authority)
    assert resp.status_code == 403 and resp.json()["code"] == "research_disabled" and fake.urls == []


def test_only_the_citation_is_sent_once(enabled, ames, fake):  # noqa: F811
    fake.routes["/fetch"] = fetch_payload(TEXT)
    resp = press(enabled, ames)
    assert resp.status_code == 200, resp.content
    assert fake.paths() == ["/fetch"]
    assert fake.query() == {"citation": "2014 SCC 71", "doc_type": "cases", "output_language": "en"}
    request = fake.requests[0]
    sent = json.dumps([request.full_url, dict(request.header_items()), str(request.data)])
    assert not any(word in sent for word in ("PRIVATE", "Bhasin", "C1", "tester"))
    assert ResearchRequestLog.objects.count() == 1
    body = resp.json()
    assert body["result"] == "saved" and body["authority"]["copy"]["label"] and body["authority"]["copy_fetched"]
    ames.refresh_from_db()
    assert ames.evidence_item.proceeding.code == "C1"
    assert ames.style_of_cause == "Bhasin v. Hrynew" and ames.notes == "PRIVATE NOTE"


def test_the_same_text_saves_nothing_and_a_new_one_is_a_new_version(enabled, ames, fake):  # noqa: F811
    fake.routes["/fetch"] = fetch_payload(TEXT)
    press(enabled, ames)
    ames.refresh_from_db()
    item = ames.evidence_item
    first = item.versions.get()
    assert press(enabled, ames).json()["result"] == "same" and item.versions.count() == 1
    fake.routes["/fetch"] = fetch_payload(TEXT.replace("No answer", "A late answer"))
    resp = press(enabled, ames)
    assert resp.json()["result"] == "newer", resp.content
    ames.refresh_from_db()
    newest = item.versions.order_by("-number").first()
    assert ames.evidence_item_id == item.id and (newest.number, newest.parent_id) == (2, first.id)
    assert b"No answer" in first.blob.path.read_bytes()  # the earlier copy is untouched
    event = AuditEvent.objects.get(action=actions.EVIDENCE_REPLACED)
    assert event.detail["version"] == 2


def test_a_file_of_your_own_is_never_replaced(enabled, ames, fake):  # noqa: F811
    item, *_ = make_source(enabled["user"], enabled["C1"], "EV-9400", [("[1] Mine.", "embedded")])
    item.versions.update(kind="markdown")
    Authority.objects.filter(id=ames.id).update(evidence_item=item, source=Authority.Source.A2AJ)
    ames.refresh_from_db()
    resp = press(enabled, ames)
    assert resp.status_code == 409 and "your own file" in resp.json()["detail"]
    assert fake.urls == [] and item.versions.count() == 1


def test_a_copy_hidden_here_is_refused_before_any_request(enabled, ames, fake):  # noqa: F811
    fake.routes["/fetch"] = fetch_payload(TEXT)
    press(enabled, ames)
    label = Authority.objects.get(id=ames.id).evidence_item.label
    asked = len(fake.urls)
    resp = press(enabled, ames, code="C2")
    assert resp.status_code == 409 and label not in resp.content.decode() and len(fake.urls) == asked


def test_another_decision_is_not_saved(enabled, ames, fake):  # noqa: F811
    payload = fetch_payload(TEXT, citation="1999 SCC 1")
    payload["results"][0].update(citation2_en="[1999] 1 SCR 1", url_en="https://example.ca/other")
    fake.routes["/fetch"] = payload
    resp = press(enabled, ames)
    assert resp.status_code == 409 and "different decision" in resp.json()["detail"]
    ames.refresh_from_db()
    assert ames.evidence_item_id is None


@pytest.mark.parametrize("answer", [{"results": []}, fetch_payload(" ")])
def test_not_covered(enabled, ames, fake, answer):  # noqa: F811
    fake.routes["/fetch"] = answer
    resp = press(enabled, ames)
    assert resp.status_code == 404
    ames.refresh_from_db()
    assert ames.evidence_item_id is None


def test_no_citation(enabled, fake):  # noqa: F811
    authority = Authority.objects.create(style_of_cause="Unnamed", created_by=enabled["user"])
    assert press(enabled, authority).status_code == 400 and fake.urls == []


def test_the_service_being_down_changes_nothing(enabled, ames, fake):  # noqa: F811
    fake.error = OSError("down")
    resp = press(enabled, ames)
    assert resp.status_code in (502, 503, 504)
    ames.refresh_from_db()
    assert ames.evidence_item_id is None

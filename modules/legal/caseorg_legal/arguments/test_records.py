from caseorg_core.cases.models import ClaimIssue
from caseorg_core.chronology.models import ClaimEvent, Event, EventLink
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.tests.test_numbers import ingest
from caseorg_core.documents.models import UseGrant
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.tasks.models import Task
from caseorg_legal.analysis.models import FactualProposition

from .models import RecordLink
from .records import KINDS
from .test_overview import user  # noqa: F401
from .tests import anchor, client, link, procs, source  # noqa: F401

URL = "/api/proceedings/C1/record-links?source="
CLAIM = "claim:A2"
ITEM = "evidence:EV-8001"


def destinations(client, key):
    response = client.get(URL + key)
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    return {d.get("key", d["url"]): d for d in response.json()["links"]}


def test_manual_pair_reversed_duplicate_and_removal_leave_citation(client, source):
    assert link(client, claim="A2", anchor_id=anchor(client), direction="supports").status_code == 201
    assert client.post(URL + CLAIM, {"target": ITEM}, format="json").json()["changed"]
    assert not client.post(URL + ITEM, {"target": CLAIM}, format="json").json()["changed"]
    assert RecordLink.objects.count() == 1
    assert destinations(client, CLAIM)[ITEM]["manual"]
    assert destinations(client, ITEM)[CLAIM]["title"] == "Approval pending"
    assert client.delete(URL + ITEM, {"target": CLAIM}, format="json").json()["changed"]
    assert not RecordLink.objects.exists()
    assert not destinations(client, CLAIM)[ITEM].get("manual")


def test_disallowed_links_hidden_on_both_sides_and_picker(client, source, user, procs):
    assert client.post(URL + ITEM, {"target": ITEM}, format="json").status_code == 400
    assert client.post(URL + CLAIM, {"target": "https://example.org"}, format="json").status_code == 404
    foreign = Task.objects.create(proceeding=procs["C2"], title="Other case", created_by=user)
    assert client.post(URL + CLAIM, {"target": f"task:{foreign.pk}"}, format="json").status_code == 404
    assert client.post(URL + ITEM, {"target": CLAIM}, format="json").json()["changed"]
    UseGrant.objects.filter(acquisition=source[2]).update(status=UseGrant.Status.REVOKED)
    assert ITEM not in destinations(client, CLAIM)
    assert client.get(URL + CLAIM + "&kind=evidence&q=8001").json() == []
    assert client.get(URL + ITEM).status_code == 404
    assert client.delete(URL + CLAIM, {"target": ITEM}, format="json").status_code == 404


def test_automatic_links_picker_and_mail(client, user, procs, source):
    case = procs["C1"]
    claim = ClaimIssue.objects.get(proceeding=case, local_id="A2")
    task = Task.objects.create(proceeding=case, title="Check schedule", created_by=user, claim_local_id="A2")
    event = Event.objects.create(description="Planning meeting", precision="unknown", created_by=user)
    EventLink.objects.create(event=event, proceeding=case)
    ClaimEvent.objects.create(event=event, claim=claim)
    links = destinations(client, CLAIM)
    assert links[f"task:{task.id}"]["title"] == task.title
    assert links[f"event:{event.id}"]["title"] == event.description
    assert CLAIM in destinations(client, f"event:{event.id}")
    assert CLAIM in destinations(client, f"task:{task.id}")
    mail = ingest(user, fixtures.email_a())
    destinations(client, f"mail:{mail.label}")
    doc = WorkingDocument.objects.create(proceeding=case, created_by=user, title="Planning notes")
    destinations(client, f"draft:{doc.pk}")
    for kind in KINDS:
        assert client.get(URL + CLAIM + "&kind=" + kind).status_code == 200


def test_proposition_points_back_to_argument_only_while_its_citation_is_visible(client, user, procs, source):
    prop = FactualProposition.objects.create(
        proceeding=procs["C1"], local_id="P9001", text="The fictional approval was pending.", created_by=user,
    )
    prop_key = f"proposition:{prop.local_id}"
    response = link(client, proposition=prop.local_id, anchor_id=anchor(client), direction="supports")
    assert response.status_code == 201, response.content
    use_id = response.json()["id"]
    response = client.post("/api/proceedings/C1/claims/A2/arguments", {"title": "Fictional argument"}, format="json")
    assert response.status_code == 201, response.content
    argument_id = response.json()["id"]
    argument_key = f"argument:{argument_id}"

    assert argument_key not in destinations(client, prop_key)
    path = f"/api/proceedings/C1/arguments/{argument_id}/evidence"
    response = client.post(path, {"use_id": use_id, "role": "supports"}, format="json")
    assert response.status_code == 201, response.content
    assert destinations(client, prop_key)[argument_key]["url"] == (
        f"/c/C1/authorities?tab=arguments&arg={argument_id}"
    )
    assert prop_key in destinations(client, argument_key)

    UseGrant.objects.filter(acquisition=source[2]).update(status=UseGrant.Status.REVOKED)
    assert argument_key not in destinations(client, prop_key)
    assert prop_key not in destinations(client, argument_key)


def test_private_import_and_its_links_stay_local_to_owner(client, user, procs, source):
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient

    from caseorg_core.chats.models import ChatReview, ChatReviewBookmark, ChatReviewLink

    review = ChatReview.objects.create(proceeding=procs["C1"], name="Private schedule", owner=user,
                                       rows=[{"sender": "Sam", "seq": 1}], original=b"sample")
    address = f"review:{review.pk}"
    ChatReviewBookmark.objects.create(review=review, version=source[1], first_seq=1, message_count=1)
    assert client.post(URL + CLAIM, {"target": address}, format="json").json()["changed"]
    assert not RecordLink.objects.exists()
    assert ChatReviewLink.objects.count() == 1
    assert destinations(client, address)[CLAIM]["manual"]
    assert destinations(client, CLAIM)[address]["title"] == review.name
    assert any(d["title"] == review.name for d in destinations(client, ITEM).values())
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user(username="another"))
    assert other.get(URL + address).status_code == 404
    assert address not in destinations(other, CLAIM)
    assert other.get(URL + CLAIM + "&kind=review").json() == []
    assert all(d["title"] != review.name for d in destinations(other, ITEM).values())
    assert other.delete(URL + CLAIM, {"target": address}, format="json").status_code == 404
    assert client.delete(URL + address, {"target": CLAIM}, format="json").json()["changed"]


def test_private_restriction_hides_link_and_title(client, user, source):
    from caseorg_core.review.models import Restriction

    assert client.post(URL + CLAIM, {"target": ITEM}, format="json").json()["changed"]
    Restriction.objects.create(item=source[0], category="private", created_by=user)
    assert client.get(URL + ITEM).status_code == 404
    assert ITEM not in destinations(client, CLAIM)
    assert client.get(URL + CLAIM + "&kind=evidence").json() == []

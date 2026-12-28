"""A person's own order in a saved view: portable, limited to what the case may see, and kept through sync."""

import io
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology import services as chronology
from caseorg_core.chronology.models import EventLink, Precision
from caseorg_core.documents import fixtures, view_order
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import EvidenceItem, SavedEvidenceView
from caseorg_core.sync import hooks
from caseorg_core.sync.identity import uuid_for

pytestmark = pytest.mark.django_db
FILES = "/api/proceedings/OR1/evidence-views"
EVENTS = "/api/proceedings/OR1/views/events"


@pytest.fixture
def desk():
    user = get_user_model().objects.create_superuser("orderer", password="a-long-test-password")
    case = Proceeding.objects.create(code="OR1", court_file_number="F-OR1", court="Test court", title="Order")
    items = [import_file(user=user, stream=io.BytesIO(fixtures.text_pdf([[f"Letter {n}"]])), filename=f"{n}.pdf",
                         proceeding=case, request_id=uuid.uuid4().hex, synthetic=True).version.evidence_item
             for n in range(4)]
    events = [chronology.create_event(proceeding=case, user=user, description=f"Event {n}",
                                      dates={"precision": Precision.UNKNOWN}) for n in range(3)]
    api = APIClient()
    api.force_authenticate(user)
    return {"user": user, "case": case, "items": items, "labels": [i.label for i in items], "events": events,
            "api": api}


def save(desk, order, name="Mine", url=FILES, **extra):
    return desk["api"].post(url, {"name": name, "definition": {"sort": "custom", "order": order, **extra}},
                            format="json")


def test_an_evidence_order_is_kept_by_portable_id_and_read_back_by_label(desk):
    a, b, c, _d = desk["labels"]
    made = save(desk, [c, a, b, a, "EV-NOPE"])
    assert made.status_code == 201, made.content
    assert made.json()["definition"] == {"side": "court", "sort": "custom", "order": [c, a, b]}
    stored = SavedEvidenceView.objects.get().definition["order"]
    assert stored == [str(uuid_for(desk["items"][n])) for n in (2, 0, 1)]
    assert desk["api"].get(FILES).json()[0]["definition"]["order"] == [c, a, b]
    # The same rows in another order are another view; the very same order is not.
    assert save(desk, [a, b, c], name="Other").status_code == 201
    assert save(desk, [c, a, b], name="Again").status_code == 409


def test_an_order_needs_rows_of_this_case_and_has_a_limit(desk):
    for bad in ([], ["EV-NOPE"], "EV-1", None, [True], [f"EV-{n}" for n in range(view_order.MAX_ORDER + 1)]):
        assert save(desk, bad).status_code == 400, bad
    other = Proceeding.objects.create(code="OR2", court_file_number="F-OR2", court="Test court", title="Other")
    foreign = chronology.create_event(proceeding=other, user=desk["user"], description="Not ours",
                                      dates={"precision": Precision.UNKNOWN})
    assert save(desk, [foreign.pk], url=EVENTS).status_code == 400
    # An order is kept only with the sort that uses it.
    plain = desk["api"].post(FILES, {"name": "By title", "definition": {"sort": "title", "order": desk["labels"]}},
                             format="json").json()
    assert "order" not in plain["definition"]


def test_a_hidden_item_is_never_named_and_keeps_its_place(desk):
    a, b, c, d = desk["labels"]
    view = save(desk, [a, b, c, d]).json()
    EvidenceItem.objects.filter(pk=desk["items"][1].pk).update(trashed_at=timezone.now())
    seen = desk["api"].get(FILES).json()[0]
    assert seen["definition"]["order"] == [a, c, d]
    changed = desk["api"].patch(f"{FILES}/{view['id']}", {
        "revision": view["revision"], "definition": {"side": "court", "sort": "custom", "order": [d, a, c]},
    }, format="json")
    assert changed.status_code == 200 and changed.json()["definition"]["order"] == [d, a, c]
    EvidenceItem.objects.filter(pk=desk["items"][1].pk).update(trashed_at=None)
    assert desk["api"].get(FILES).json()[0]["definition"]["order"] == [d, a, b, c]


def test_a_chronology_order_and_starring_it(desk):
    one, two, three = (e.pk for e in desk["events"])
    made = save(desk, [three, one, two], url=EVENTS)
    assert made.status_code == 201, made.content
    view = made.json()
    assert view["definition"] == {"surface": "events", "sort": "custom", "order": [three, one, two]}
    EventLink.objects.filter(event_id=one).delete()
    starred = desk["api"].patch(f"{EVENTS}/{view['id']}", {
        "revision": 1, "definition": {**desk["api"].get(EVENTS).json()[0]["definition"], "starred": True}}, format="json")
    assert starred.json()["definition"]["order"] == [three, two]
    EventLink.objects.create(event_id=one, proceeding=desk["case"])
    assert desk["api"].get(EVENTS).json()[0]["definition"]["order"] == [three, one, two]


def test_the_timeline_reads_in_that_order_with_the_rest_after(desk):
    one, two, three = (e.pk for e in desk["events"])
    rows = chronology.timeline(desk["case"], sort="custom", own_order=[three, one])["events"]
    assert [e["id"] for e in rows] == [three, one, two]


def test_an_older_copy_is_not_sent_an_own_order(desk):
    save(desk, desk["labels"][:2])
    change = {"model": "documents.SavedEvidenceView", "fields": {"definition": SavedEvidenceView.objects.get().definition}}
    old = {"evidence-views-v1", "saved-views-surface-v1"}
    assert not hooks.supports_batch([change], old)
    assert hooks.supports_batch([change], old | {view_order.CAPABILITY})
    assert hooks.supports_batch([{**change, "fields": {"definition": {"side": "all"}}}], old)

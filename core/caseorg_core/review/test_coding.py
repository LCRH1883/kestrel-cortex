"""Tags and relevance for a case's evidence list, singly and in bulk. Synthetic data only."""

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.documents.tests import client, upload  # noqa: F401
from caseorg_core.review import services
from caseorg_core.review.models import ItemTag, Restriction, ReviewDecision, Tag

pytestmark = pytest.mark.django_db
URL = "/api/proceedings/C1/evidence-coding"


def _item(client, text):  # noqa: F811
    result = upload(client, fixtures.text_pdf([[text]]))
    assert result.status_code == 201, result.content
    return EvidenceItem.objects.get(label=result.json()["label"])


def _apply(client, labels, **change):  # noqa: F811
    return client.post(URL, {"labels": labels, **change}, format="json")


def test_bulk_tag_and_untag_is_safe_to_repeat(client):  # noqa: F811
    a, b = _item(client, "Synthetic invoice one"), _item(client, "Synthetic invoice two")
    first = _apply(client, [a.label, b.label], add_tag="Invoices")
    assert first.status_code == 200, first.content
    assert sorted(first.json()["changed"]) == sorted([a.label, b.label])
    again = _apply(client, [a.label, b.label], add_tag="invoices")  # same tag, any case
    assert again.json()["changed"] == [] and Tag.objects.count() == 1 and ItemTag.objects.count() == 2

    listed = client.get(URL).json()
    assert listed["tags"] == [{"name": "Invoices", "color": ""}]
    assert listed["items"][a.label] == {"tags": ["Invoices"], "relevance": "unreviewed"}

    removed = _apply(client, [a.label], remove_tag="Invoices")
    assert removed.json()["changed"] == [a.label]
    assert client.get(URL).json()["items"][a.label]["tags"] == []
    assert AuditEvent.objects.filter(action=actions.EVIDENCE_CODED).count() == 2  # no row for the no-op


def test_bulk_relevance_records_one_decision_per_change(client):  # noqa: F811
    a, b = _item(client, "Synthetic letter"), _item(client, "Synthetic memo")
    services.record_decision(item=a, user=a.created_by, relevance="relevant",
                             proceeding=Proceeding.objects.get(code="C1"))
    result = _apply(client, [a.label, b.label], relevance="relevant")
    assert result.json()["changed"] == [b.label] and result.json()["unchanged"] == [a.label]
    assert ReviewDecision.objects.count() == 2
    items = client.get(URL).json()["items"]
    assert items[a.label]["relevance"] == items[b.label]["relevance"] == "relevant"
    # A later call supersedes the earlier one; history stays.
    _apply(client, [a.label], relevance="not_relevant")
    assert client.get(URL).json()["items"][a.label]["relevance"] == "not_relevant"
    assert ReviewDecision.objects.filter(item=a).count() == 2


def test_a_case_call_wins_over_a_call_made_outside_any_case(client):  # noqa: F811
    a = _item(client, "Synthetic photo")
    services.record_decision(item=a, user=a.created_by, relevance="potentially_relevant")
    assert client.get(URL).json()["items"][a.label]["relevance"] == "potentially_relevant"
    _apply(client, [a.label], relevance="not_relevant")
    assert client.get(URL).json()["items"][a.label]["relevance"] == "not_relevant"


@pytest.mark.parametrize("reason", ["sealed", "revoked", "trashed"])
def test_items_the_case_cannot_show_are_never_read_or_changed(client, reason):  # noqa: F811
    shown, hidden = _item(client, "Synthetic open file"), _item(client, "Synthetic hidden file")
    _apply(client, [hidden.label], add_tag="Before")
    if reason == "sealed":
        Restriction.objects.create(item=hidden, category=Restriction.Category.SEALED, created_by=hidden.created_by)
    elif reason == "revoked":
        UseGrant.objects.filter(acquisition__evidence_item=hidden).update(status=UseGrant.Status.REVOKED)
    else:
        assert client.post(f"/api/proceedings/C1/evidence/{hidden.label}/trash", {}, format="json").status_code == 200
    listed = client.get(URL).json()
    assert hidden.label not in listed["items"] and listed["tags"] == []
    result = _apply(client, [shown.label, hidden.label, "EV-9999"], add_tag="After")
    assert result.json() == {"changed": [shown.label], "unchanged": [], "missing": [hidden.label, "EV-9999"]}
    assert not ItemTag.objects.filter(item=hidden, tag__name="After").exists()
    assert not _apply(client, [hidden.label], relevance="relevant").json()["changed"]
    assert not ReviewDecision.objects.filter(item=hidden).exists()


def test_tags_for_another_case_stay_out_of_this_one(client):  # noqa: F811
    a = _item(client, "Synthetic shared file")
    other = Proceeding.objects.create(code="C9", court_file_number="F-C9", court="Test court", title="Other case")
    tag = Tag.objects.create(name="Other case only")
    ItemTag.objects.create(item=a, tag=tag, proceeding=other, added_by=a.created_by)
    listed = client.get(URL).json()
    assert listed["tags"] == [] and listed["items"][a.label]["tags"] == []
    assert _apply(client, [a.label], remove_tag="Other case only").json()["changed"] == []
    assert ItemTag.objects.filter(proceeding=other).exists()


def test_a_change_reports_what_an_undo_needs(client):  # noqa: F811
    a, b = _item(client, "Synthetic statement"), _item(client, "Synthetic schedule")
    case = Proceeding.objects.get(code="C1")
    services.record_decision(item=a, user=a.created_by, relevance="not_relevant", proceeding=case)
    marked = _apply(client, [a.label, b.label], relevance="relevant").json()
    assert marked["before"] == {a.label: "not_relevant", b.label: "unreviewed"}

    tag = Tag.objects.create(name="Schedules")
    ItemTag.objects.create(item=a, tag=tag, proceeding=None, added_by=a.created_by)
    ItemTag.objects.create(item=a, tag=tag, proceeding=case, added_by=a.created_by)
    ItemTag.objects.create(item=b, tag=tag, proceeding=case, added_by=b.created_by)
    removed = _apply(client, [a.label, b.label], remove_tag="Schedules").json()
    assert removed["scopes"] == {a.label: ["case", "everywhere"], b.label: ["case"]}

    # Undo: everywhere first, then this case only; each scope comes back as it was.
    assert _apply(client, [a.label], add_tag="Schedules").json()["changed"] == [a.label]
    assert _apply(client, [a.label, b.label], add_tag="Schedules", case_only=True).json()["changed"] == [a.label, b.label]
    assert set(ItemTag.objects.filter(tag=tag).values_list("item__label", "proceeding__code")) == {
        (a.label, None), (a.label, "C1"), (b.label, "C1")}
    assert _apply(client, [b.label], add_tag="Schedules", case_only=True).json()["changed"] == []


@pytest.mark.parametrize("body, message", [
    ({"labels": []}, "Choose at least one item."),
    ({"labels": ["EV-0001"]}, "Choose one change"),
    ({"labels": ["EV-0001"], "add_tag": "A", "relevance": "relevant"}, "Choose one change"),
    ({"labels": ["EV-0001"], "relevance": "maybe"}, "Choose a relevance"),
    ({"labels": ["EV-0001"], "add_tag": "x" * 61}, "at most 60"),
    ({"labels": [f"EV-{n:04d}" for n in range(501)], "add_tag": "A"}, "at most 500"),
])
def test_unclear_requests_change_nothing(client, body, message):  # noqa: F811
    _item(client, "Synthetic file")
    result = client.post(URL, body, format="json")
    assert result.status_code == 400 and message in result.json()["detail"]
    assert not ItemTag.objects.exists() and not ReviewDecision.objects.exists()


def test_another_signed_in_person_sees_the_same_case_coding(client):  # noqa: F811
    from rest_framework.test import APIClient

    a = _item(client, "Synthetic shared note")
    _apply(client, [a.label], add_tag="Shared")
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("colleague", password="a-long-test-password"))
    assert other.get(URL).json()["items"][a.label]["tags"] == ["Shared"]


def test_loading_coding_takes_the_same_queries_for_any_number_of_items(client):  # noqa: F811
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    def queries():
        with CaptureQueriesContext(connection) as seen:
            assert client.get(URL).status_code == 200
        return len(seen.captured_queries)

    first = [_item(client, f"Synthetic page {n}") for n in range(2)]
    _apply(client, [i.label for i in first], add_tag="Pages")
    _apply(client, [first[0].label], relevance="relevant")
    few = queries()
    more = [_item(client, f"Synthetic sheet {n}") for n in range(4)]
    _apply(client, [i.label for i in more], add_tag="Sheets")
    _apply(client, [i.label for i in more], relevance="not_relevant")
    assert queries() == few

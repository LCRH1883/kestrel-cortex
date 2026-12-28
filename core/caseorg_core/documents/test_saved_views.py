"""Saved evidence views: personal, per case, kept in the database, re-checked on every read. Synthetic data only."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures
from caseorg_core.documents.models import EvidenceItem, LabelAlias, SavedEvidenceView, UseGrant
from caseorg_core.documents.tests import client, upload  # noqa: F401
from caseorg_core.review.models import Restriction

pytestmark = pytest.mark.django_db
VIEWS = "/api/proceedings/C1/evidence-views"


def _item(client, text):  # noqa: F811
    result = upload(client, fixtures.text_pdf([[text]]))
    assert result.status_code == 201, result.content
    return EvidenceItem.objects.get(label=result.json()["label"])


def _save(client, name, **definition):  # noqa: F811
    return client.post(VIEWS, {"name": name, "definition": {"side": "all", **definition}}, format="json")


def _names(client, url=VIEWS):  # noqa: F811
    return [v["name"] for v in client.get(url).json()]


def _other_user():
    other = get_user_model().objects.create_user("colleague", password="a-long-test-password")
    api = APIClient()
    api.force_authenticate(other)
    return api


def test_save_rename_update_and_delete_a_view(client):  # noqa: F811
    created = _save(client, "Invoices", q="invoice", kind="pdf")
    assert created.status_code == 201, created.content
    view = created.json()
    assert view["definition"] == {"side": "all", "q": "invoice", "kind": "pdf"}
    assert view["revision"] == 1 and view["unavailable"] == []

    renamed = client.patch(f"{VIEWS}/{view['id']}", {"name": "Supplier invoices", "revision": 1}, format="json")
    assert renamed.status_code == 200 and renamed.json()["revision"] == 2
    updated = client.patch(f"{VIEWS}/{view['id']}", {"definition": {"side": "court", "linked": True}, "revision": 2},
                           format="json")
    assert updated.json()["definition"] == {"side": "court", "linked": True}
    assert _names(client) == ["Supplier invoices"]

    for _ in range(2):  # deleting twice (or from two devices) is harmless
        assert client.delete(f"{VIEWS}/{view['id']}").status_code == 204
    assert _names(client) == []
    assert client.patch(f"{VIEWS}/{view['id']}", {"name": "Back", "revision": 3}, format="json").status_code == 404
    row = SavedEvidenceView.objects.get()
    assert row.deleted_at is not None  # kept as a tombstone so sync never brings it back
    logged = list(AuditEvent.objects.filter(action__startswith="evidence.view").values_list("action", flat=True))
    assert logged.count(actions.EVIDENCE_VIEW_SAVED) == 1
    assert logged.count(actions.EVIDENCE_VIEW_CHANGED) == 2
    assert logged.count(actions.EVIDENCE_VIEW_DELETED) == 1


def test_views_are_personal_and_per_case(client):  # noqa: F811
    view = _save(client, "Mine", q="letter").json()
    Proceeding.objects.create(code="C9", court_file_number="F-C9", court="Test court", title="Other case")
    assert _names(client, "/api/proceedings/C9/evidence-views") == []
    other = _other_user()
    assert _names(other) == []
    assert other.patch(f"{VIEWS}/{view['id']}", {"name": "Taken", "revision": 1}, format="json").status_code == 404
    assert other.delete(f"{VIEWS}/{view['id']}").status_code == 204  # nothing to delete for them
    assert _names(client) == ["Mine"]
    # Each person may use the same name and filters.
    assert other.post(VIEWS, {"name": "Mine", "definition": {"side": "all", "q": "letter"}}, format="json").status_code == 201


def test_duplicates_and_retries_never_make_two_views(client):  # noqa: F811
    first = client.post(VIEWS, {"name": "Letters", "definition": {"q": "letter"}, "client_key": "retry-key-0001"},
                        format="json")
    again = client.post(VIEWS, {"name": "Letters", "definition": {"q": "letter"}, "client_key": "retry-key-0001"},
                        format="json")
    assert first.status_code == 201 and again.status_code == 200 and again.json()["id"] == first.json()["id"]
    same_name = client.post(VIEWS, {"name": "letters", "definition": {"q": "other"}}, format="json")
    assert same_name.status_code == 409 and same_name.json()["view"]["name"] == "Letters"
    same_filters = client.post(VIEWS, {"name": "Post", "definition": {"q": "letter"}}, format="json")
    assert same_filters.status_code == 409 and "already saved as “Letters”" in same_filters.json()["detail"]
    assert SavedEvidenceView.objects.count() == 1


def test_a_stale_edit_is_refused_with_the_current_view(client):  # noqa: F811
    view = _save(client, "Drafts").json()
    assert client.patch(f"{VIEWS}/{view['id']}", {"name": "Tab one", "revision": 1}, format="json").status_code == 200
    stale = client.patch(f"{VIEWS}/{view['id']}", {"name": "Tab two", "revision": 1}, format="json")
    assert stale.status_code == 409 and stale.json()["view"]["name"] == "Tab one"


@pytest.mark.parametrize("definition", [
    {"side": "everything"}, {"page": "2"}, {"tab": "text"}, {"selected": ["EV-1"]}, {"kind": "<script>"},
    {"q": "x" * 201}, {"related": "not a label!"}, {"tag": "x" * 61}, {"tag": ["a"]}, {"relevance": "maybe"},
    {"sort": "random"}, {"reading": "done"}, {"undated": "yes"}, {"upload": "x"}, {"upload": -1},
])
def test_only_list_filters_are_kept(client, definition):  # noqa: F811
    assert client.post(VIEWS, {"name": "Bad", "definition": definition}, format="json").status_code == 400


def test_tag_relevance_and_order_are_kept_with_the_view(client):  # noqa: F811
    from caseorg_core.documents.saved_views import RELEVANCE
    from caseorg_core.review.models import ReviewDecision

    assert set(RELEVANCE) == set(ReviewDecision.Relevance.values)
    view = _save(client, "Relevant invoices", tag=" Invoices ", relevance="relevant", sort="received").json()
    assert view["definition"] == {"side": "all", "tag": "Invoices", "relevance": "relevant", "sort": "received"}
    # The default order is not stored, so a view saved before sorting existed stays the same view.
    plain = _save(client, "By label", q="memo", sort="label").json()
    assert plain["definition"] == {"side": "all", "q": "memo"}


def test_view_tab_filters_are_kept_with_the_view(client):  # noqa: F811
    view = _save(client, "Unread upload", reading="part_read", undated=True, upload="12").json()
    assert view["definition"] == {"side": "all", "reading": "part_read", "undated": True, "upload": 12}
    plain = _save(client, "Plain", reading="", undated=False, upload="").json()
    assert plain["definition"] == {"side": "all"}


@pytest.mark.parametrize("reason", ["sealed", "revoked", "trashed"])
def test_a_group_item_the_case_can_no_longer_see_is_never_named(client, reason):  # noqa: F811
    anchor = _item(client, "Synthetic contract")
    view = _save(client, "Contract group", related=anchor.label).json()
    assert view["definition"]["related"] == anchor.label
    if reason == "sealed":
        Restriction.objects.create(item=anchor, category=Restriction.Category.SEALED, created_by=anchor.created_by)
    elif reason == "revoked":
        UseGrant.objects.filter(acquisition__evidence_item=anchor).update(status=UseGrant.Status.REVOKED)
    else:
        assert client.post(f"/api/proceedings/C1/evidence/{anchor.label}/trash", {}, format="json").status_code == 200
    [listed] = client.get(VIEWS).json()
    assert "related" not in listed["definition"] and listed["unavailable"] == ["related"]
    assert anchor.label not in str(listed)
    # A new view cannot name it either.
    assert _save(client, "Again", related=anchor.label).status_code == 400


def test_a_group_follows_its_item_after_a_new_label(client):  # noqa: F811
    anchor = _item(client, "Synthetic statement")
    _save(client, "Statement group", related=anchor.label)
    old = anchor.label
    LabelAlias.objects.create(label=old, evidence_item=anchor)
    EvidenceItem.objects.filter(pk=anchor.pk).update(label="CD-0099")
    [listed] = client.get(VIEWS).json()
    assert listed["definition"]["related"] == "CD-0099" and listed["unavailable"] == []


def test_importing_browser_views_is_safe_to_repeat(client):  # noqa: F811
    _save(client, "Letters", q="other")
    browser = [
        {"name": "Letters", "filters": "view=all&q=letter&page=3&tab=text"},
        {"name": "Flagged", "filters": "view=court&flag=restricted"},
        {"name": "Copy of flagged", "filters": "view=court&flag=restricted"},
        {"name": "", "filters": "view=all"},
        {"name": "Broken", "filters": "view=nowhere"},
    ]
    first = client.post(f"{VIEWS}/import", {"views": browser}, format="json").json()
    assert (first["imported"], first["skipped"], first["invalid"]) == (2, 1, 2)
    names = {v["name"]: v["definition"] for v in first["views"]}
    assert names["Letters (2)"] == {"side": "all", "q": "letter"}  # page and tab are not kept
    assert names["Flagged"] == {"side": "court", "flag": "restricted"}

    # The same browser (or another one with the same views) imports again: nothing changes.
    again = client.post(f"{VIEWS}/import", {"views": browser}, format="json").json()
    assert again["imported"] == 0 and len(again["views"]) == 3

    # A deleted import stays deleted.
    flagged = next(v for v in again["views"] if v["name"] == "Flagged")
    assert client.delete(f"{VIEWS}/{flagged['id']}").status_code == 204
    third = client.post(f"{VIEWS}/import", {"views": browser}, format="json").json()
    assert third["imported"] == 0 and "Flagged" not in {v["name"] for v in third["views"]}
    assert AuditEvent.objects.filter(action=actions.EVIDENCE_VIEWS_IMPORTED).count() == 1


def test_saving_the_same_view_after_deleting_it_makes_a_new_one(client):  # noqa: F811
    view = _save(client, "Photos", kind="image").json()
    client.delete(f"{VIEWS}/{view['id']}")
    again = _save(client, "Photos", kind="image")
    assert again.status_code == 201 and again.json()["id"] != view["id"]
    keys = list(SavedEvidenceView.objects.values_list("client_key", flat=True))
    assert len(set(keys)) == 2  # the new view does not share the deleted one's sync key

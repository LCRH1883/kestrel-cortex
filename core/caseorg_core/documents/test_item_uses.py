"""Where a file is used, asked of core alone and of a provider that fails. Made-up data only."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.review.models import Restriction

from . import item_uses

pytestmark = pytest.mark.django_db
URL = "/api/proceedings/U1/evidence/EV-7001/overview"


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="uses", password="a-long-synthetic-password")


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="uses", password="a-long-synthetic-password")
    return c


@pytest.fixture
def item(user, isolated_vault):
    case = Proceeding.objects.create(code="U1", label="Uses")
    return make_source(user, case, "EV-7001", [("Synthetic page text", "embedded")])[0]


@pytest.fixture
def registry(monkeypatch):
    """Only the core apps, as if no product were installed."""
    core = {name: p for name, p in item_uses._REGISTRY.items() if p.shown.__module__.startswith("caseorg_core.")}
    monkeypatch.setattr(item_uses, "_REGISTRY", core)
    return core


def row(record, **more):
    return item_uses.use("thing", item_uses.RECORDS, f"Thing {record}", f"/thing/{record}", record=record, **more)


def test_core_answers_without_any_product(client, item, registry):
    assert set(registry) == {"drafts", "events", "email"}
    assert client.get(URL).json() == []
    assert client.get(URL + "?v=2").json() == {"groups": [], "total": 0, "incomplete": False}


def test_the_new_list_counts_a_record_once_and_groups_in_screen_order(client, item, registry):
    item_uses.register("later", lambda u, c, v: {k: [row(1, locked=True), row(1), row(2)] for k in v}, order=1)
    item_uses.register("claims", lambda u, c, v: {k: [item_uses.use(
        "claim", item_uses.CLAIMS, "Claim", "/claim", record=1, reference="A1", heading="Old heading",
        old_title="Old words")] for k in v}, order=2)
    body = client.get(URL + "?v=2").json()
    assert (body["total"], body["incomplete"]) == (3, False)
    assert [(g["group"], len(g["links"])) for g in body["groups"]] == [("claims", 1), ("records", 2)]
    assert body["groups"][1]["links"][0] == {
        "kind": "thing", "reference": "", "title": "Thing 1", "url": "/thing/1", "detail": "", "locked": True}
    # The older list keeps its own words and leaves the new kinds out.
    (old,) = client.get(URL).json()
    assert old["heading"] == "Old heading" and [link["title"] for link in old["links"]] == ["Old words"]


def test_a_provider_that_fails_is_said_never_shown_as_nothing(client, item, registry):
    item_uses.register("fine", lambda u, c, v: {k: [row(1)] for k in v}, order=1)
    item_uses.register("broken", lambda u, c, v: 1 / 0, order=2)
    body = client.get(URL + "?v=2").json()
    assert body["incomplete"] is True and body["total"] == 1
    client.raise_request_exception = False
    assert client.get(URL).status_code == 500  # the older list cannot say so


def test_providers_are_asked_about_visible_versions_only(user, client, item, registry):
    asked = []
    item_uses.register("asks", lambda u, c, v: asked.append(v) or {}, order=1)
    case = Proceeding.objects.get(code="U1")
    second = make_source(user, case, "EV-7001", [("Another page", "embedded")], blob_seed="second")
    Restriction.objects.create(acquisition=second[2], category="sealed", created_by=user)
    assert client.get(URL + "?v=2").status_code == 200
    assert asked == [{item.pk: set(item.versions.exclude(pk=second[1].pk).values_list("pk", flat=True))}]
    Restriction.objects.create(item=item, category="sealed", created_by=user)
    assert client.get(URL + "?v=2").status_code == 404
    assert item_uses.shown(user, case, [item]).uses == {} and len(asked) == 1


def test_only_known_groups(registry):
    with pytest.raises(ValueError):
        item_uses.use("x", "other", "T", "/t", record=1)
    with pytest.raises(ValueError):
        item_uses.name_group("other", "Other")
    with pytest.raises(TypeError):
        item_uses.register("x", None, order=1)

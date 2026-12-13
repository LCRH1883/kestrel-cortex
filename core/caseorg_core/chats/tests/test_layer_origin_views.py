"""Saved timeline views keep the translation shown per chat, and an imported layer records its file (chats 0013).
Every chat and file here is synthetic."""

import hashlib

import pytest

from caseorg_core.chats.models import ChatTimelineView, TranslationLayer
from caseorg_core.documents.models import DocumentVersion

from .test_api import client, user  # noqa: F401  (fixtures)
from .test_timeline import P
from .test_translation_columns import NAME, TRANS, bring, layer, teams, two  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def test_an_import_records_its_file_on_the_layer(client, teams):
    out = bring(client, teams).json()
    made = TranslationLayer.objects.get(id=out["layer"]["id"])
    version = DocumentVersion.objects.get(evidence_item__label=out["file"]["label"], number=out["file"]["version"])
    sha = hashlib.sha256(TRANS.encode()).hexdigest()
    assert made.imported_version_id == version.id
    assert made.origin["name"] == NAME and made.origin["sha256"] == sha and made.origin["unmatched_count"] == 2
    assert made.origin["evidence"] == f"{version.evidence_item.label} v{version.number}"
    assert [u["message_id"] for u in made.origin["unmatched"]] == ["1728820000000", "1728899000000"]
    shown = out["layer"]["imported_from"]
    assert (shown["name"], shown["sha256"], shown["unmatched_count"]) == (NAME, sha, 2)

    # A layer imported before chats 0013 has no origin: it is still read from its rows, as before.
    TranslationLayer.objects.filter(id=made.id).update(origin={}, imported_version=None)
    listed = client.get(f"/api/proceedings/C1/chats/{teams}/translations").json()["layers"][0]["imported_from"]
    assert (listed["name"], listed["evidence"], listed["sha256"]) == (NAME, made.origin["evidence"], sha)


def test_a_saved_view_keeps_the_translation_of_each_chat(client, two):
    a, b = two
    la, lb = layer(client, a), layer(client, b)
    url = f"{P}/views"
    resp = client.post(url, {"title": "Translated", "columns": [a, b], "translations": {a: la}}, format="json")
    assert resp.status_code == 201, resp.content
    view = resp.json()
    assert view["translations"] == {a: la}
    assert client.get(url).json()["views"][0]["translations"] == {a: la}
    one = f"{url}/{view['id']}"
    assert client.patch(one, {"translations": {a: la, b: lb}}, format="json").json()["translations"] == {a: la, b: lb}

    # Only a layer of that chat in this case, and only for a chat among the columns.
    for bad in ({a: lb}, {"EV-9999": la}, {a: 999999}):
        assert client.patch(one, {"translations": bad}, format="json").status_code == 400, bad
    assert client.post(url, {"title": "x", "columns": [a], "translations": {b: lb}}, format="json").status_code == 400

    # A chat taken out of the view, or a layer put away, is no longer offered.
    assert client.patch(one, {"columns": [a]}, format="json").json()["translations"] == {a: la}
    TranslationLayer.objects.filter(id=la).update(status=TranslationLayer.Status.ARCHIVED)
    assert client.get(one).json()["translations"] == {}
    assert ChatTimelineView.objects.get(id=view["id"]).translations == {a: la, b: lb}  # stored as saved

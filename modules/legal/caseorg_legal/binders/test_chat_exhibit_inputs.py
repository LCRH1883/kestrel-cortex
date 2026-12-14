"""Case access to chat inputs can change while a fixed exhibit PDF stays the same."""

import pytest

from caseorg_core.chats.models import TranslationLayer
from caseorg_core.chats.tests import media_samples as M
from caseorg_core.chats.tests.test_api import chat_base, client, user  # noqa: F401
from caseorg_core.chats.tests.test_linked_evidence import folder_chat, revoke  # noqa: F401
from caseorg_core.chats.tests.test_media_api import add, media
from caseorg_core.chats.tests.test_translation_columns import NAME, bring, teams  # noqa: F401
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review import grants

from . import chat_exhibit_links as links
from .models import ChatExhibit
from .test_chat_exhibit import URL, make, media_chat, pages, stored  # noqa: F401
from .test_chat_exhibit_changes import grants as item_grants, lift, restrict, use_in, warnings
from .test_chat_exhibit_links import of

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("legacy", [False, True])
def test_imported_translation_is_a_source_of_the_exhibit(client, user, teams, legacy):
    imported = bring(client, teams).json()
    layer, label = imported["layer"]["id"], imported["file"]["label"]
    if legacy:
        TranslationLayer.objects.filter(id=layer).update(origin={}, imported_version=None)
    options = {"label": teams, "from_seq": 1, "to_seq": 2, "translations": True, "layers": {teams: layer}}
    result = make(client, **options)
    assert result.status_code == 201, result.content
    copy = result.json()["label"]
    original = stored(copy)
    assert "Merci" in " ".join(pages(original))
    assert warnings(client, copy) == []
    record = ChatExhibit.objects.get(evidence_item__label=copy)
    if legacy:
        # Simulate the metadata of a copy saved before translation file references were retained.
        record.facts.pop("translation_files", None)
        ChatExhibit.objects.filter(pk=record.pk).update(facts=record.facts)
    else:
        assert record.facts["translation_files"] == [{"evidence": f"{label} v1", "sha256": imported["file"]["sha256"]}]
    use_in(copy)
    held = restrict(label, user)
    count = EvidenceItem.objects.count()
    refused = make(client, **options)
    assert refused.status_code == 400
    assert [p["code"] for p in refused.json()["refused"]] == ["restricted"]
    assert EvidenceItem.objects.count() == count
    assert [w["code"] for w in warnings(client, copy)] == ["restricted"]
    assert links.court_problem(record.proceeding, record.version)
    other = of(client, copy, code="C2").json()["copy"]
    assert other["warnings"][0]["code"] == "source_changed"
    assert label not in str(other) and NAME not in str(other) and teams not in str(other)
    lift(held)
    assert warnings(client, copy) == []
    grant = revoke(label, user)
    assert make(client, **options).status_code == 404
    assert make(client, label=teams, from_seq=1, to_seq=2).status_code == 201
    assert warnings(client, copy) and label not in str(warnings(client, copy))
    assert stored(copy) == original
    grants.approve(grant, reason="Restore access", user=user)
    assert warnings(client, copy) == []


def test_folder_file_requires_its_own_grant_for_an_exhibit(client, folder_chat, user):
    photo = media(folder_chat, M.PHOTO)
    run = {"label": folder_chat, "from_seq": 2, "to_seq": 2}
    made = make(client, **run)
    assert made.status_code == 201
    copy = made.json()["label"]
    revoke(photo.added_item.label, user)
    count = EvidenceItem.objects.count()
    refused = make(client, **run)
    assert refused.status_code == 400
    assert photo.added_item.label not in str(refused.json()) and M.PHOTO not in str(refused.json())
    assert EvidenceItem.objects.count() == count
    assert warnings(client, copy)
    assert make(client, label=folder_chat, from_seq=1, to_seq=1).status_code == 201


def test_printed_attachment_follows_the_confirmed_match_at_creation(client, media_chat, user):
    photo = media(media_chat, "IMG-20241014-WA0003.jpg")
    link = photo.links.get(match="numbering")
    url = f"{chat_base(media_chat)}/media/links/{link.id}"
    run = {"label": media_chat, "from_seq": link.seq, "to_seq": link.seq}

    def decide(status):
        assert client.post(url, {"decision": status}, format="json").status_code == 200

    before = make(client, **run).json()["label"]
    decide("confirmed")
    made = make(client, **run).json()
    assert made["files"] == 1
    copy = made["label"]
    original = stored(copy)
    decide("rejected")
    assert warnings(client, before) == []
    assert [w["code"] for w in warnings(client, copy)] == ["source_changed"]
    assert make(client, **run).json()["files"] == 0
    decide("confirmed")
    assert warnings(client, copy) == []
    assert add(client, media_chat, [photo.pk]).status_code == 200
    photo.refresh_from_db()
    held = restrict(photo.added_item.label, user)
    assert [w["code"] for w in warnings(client, copy)] == ["restricted"]
    assert warnings(client, before) == []
    lift(held)
    assert warnings(client, copy) == []
    assert stored(copy) == original


def test_other_case_with_chat_but_no_file_grant_gets_only_a_generic_warning(client, media_chat, user):
    photo = media(media_chat, M.PHOTO)
    assert add(client, media_chat, [photo.pk]).status_code == 200
    photo.refresh_from_db()
    copy = make(client, label=media_chat, from_seq=2, to_seq=2).json()["label"]
    use_in(copy)
    use_in(media_chat)
    assert warnings(client, copy, code="C2") == []
    held = restrict(photo.added_item.label, user, "sealed")
    found = warnings(client, copy, code="C2")
    assert [w["code"] for w in found] == ["source_changed"]
    assert photo.added_item.label not in str(found) and M.PHOTO not in str(found)
    lift(held)
    assert warnings(client, copy, code="C2") == []
    use_in(photo.added_item.label)
    grants.revoke(item_grants(photo.added_item.label, "C2").get(), reason="End access", user=user)
    found = warnings(client, copy, code="C2")
    assert [w["code"] for w in found] == ["source_changed"]
    assert photo.added_item.label not in str(found) and M.PHOTO not in str(found)


def test_hidden_exhibit_is_omitted_from_lists_and_counts(client, teams, user):
    made = make(client, label=teams, from_seq=1, to_seq=2)
    label = made.json()["label"]
    assert client.get(URL).json()["count"] == 1
    revoke(label, user)
    listing = client.get(URL).json()
    assert listing["count"] == 0 and listing["exhibits"] == []
    assert of(client, teams).json()["copies"] == []


def test_excerpt_heading_keeps_the_exact_utc_bounds(client, folder_chat):
    response = client.post("/api/proceedings/C1/chats/excerpts", {
        "sources": [folder_chat], "start": "2024-10-13T07:06:59.125Z", "end": "2024-10-13T07:07:45.250Z"},
        format="json")
    assert response.status_code == 201, response.content
    result = make(client, excerpt=response.json()["id"])
    assert result.status_code == 201, result.content
    text = " ".join(pages(stored(result.json()["label"])))
    assert "07:06:59.125" in text and "07:07:45.250" in text

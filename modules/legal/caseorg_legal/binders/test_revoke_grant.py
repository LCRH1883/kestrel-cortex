"""Revoking use of an item in a case through the grant service: exhibit copies made from it warn, and frozen
editions that hold it are reported and stay as they are. Synthetic chats only."""

import pytest

from caseorg_core.chats.tests.test_api import VAN, client, user  # noqa: F401
from caseorg_core.chats.tests.test_translations import CHAT
from caseorg_core.documents.models import UseGrant

from .models import BinderEdition
from .test_chat_exhibit import make, text_chat
from .test_chat_exhibit_links import leaf, of, shareable_edition

pytestmark = pytest.mark.django_db
SINCE = "Since this copy was made, "


def the_grant(label) -> UseGrant:
    return UseGrant.objects.get(acquisition__evidence_item__label=label, proceeding__code="C1")


def change(client, label, action, reason="Synthetic reason"):  # noqa: F811
    resp = client.post(f"/api/proceedings/C1/grants/{the_grant(label).id}/{action}", {"reason": reason},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_revoking_the_chat_warns_on_its_copies_and_lists_them(client):  # noqa: F811
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()["label"]
    assert of(client, copy).json()["copy"]["warnings"] == []

    result = change(client, chat, "revoke", "Taken out by the reviewer")
    assert result["still_in_case"] is False
    assert [(k["kind"], k["label"]) for k in result["kept"]] == [("exhibit_copy", copy)]
    assert of(client, copy).json()["copy"]["warnings"] == [
        {"code": "no_grant", "label": chat, "detail": f"{SINCE}{chat} (the chat) was taken out of this case."}]
    row = next(r for r in client.get("/api/proceedings/C1/evidence").json() if r["label"] == copy)
    assert "source_changed" in [f["code"] for f in row["flags"]]

    change(client, chat, "approve", "Back in")
    assert of(client, copy).json()["copy"]["warnings"] == []


def test_a_frozen_edition_holding_the_item_is_reported_and_kept(client):  # noqa: F811
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()["label"]
    own = shareable_edition(client, "private")
    assert client.post(f"{own}/leaves", leaf(copy), format="json").status_code == 201
    assert client.post(f"{own}/freeze").status_code == 200
    edition = BinderEdition.objects.get(pk=int(own.rsplit("/", 1)[1]))
    leaves = list(edition.leaves.values_list("id", "version_id"))

    result = change(client, copy, "revoke")
    kept = [k for k in result["kept"] if k["kind"] == "frozen_binder_edition"]
    assert kept and kept[0]["label"] == f"{edition.binder.title}, edition {edition.number}"
    assert copy in kept[0]["detail"]
    edition.refresh_from_db()
    assert edition.is_frozen and list(edition.leaves.values_list("id", "version_id")) == leaves
    assert of(client, copy).status_code == 404  # out of this case's lists

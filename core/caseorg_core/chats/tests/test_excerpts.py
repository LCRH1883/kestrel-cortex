"""Excerpts: a time slice across chats kept as one anchor per chat, with the clock offset used, and scope."""

import pytest

from caseorg_core.chats.models import ChatExcerpt, ChatMessage
from caseorg_core.citations.models import Anchor

from .test_api import client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_timeline import CHAT_A, CHAT_B, P, _chat, hidden, two  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
URL = f"{P}/excerpts"


def keep(client, sources, start, end, **extra):
    return client.post(URL, {"sources": list(sources), "start": start, "end": end, **extra}, format="json")


def test_slice_makes_one_anchor_per_chat_with_messages_in_it(client, two):
    a, b = two
    resp = keep(client, [a, b], "2024-10-13T10:00:00Z", "2024-10-13T10:30:00Z", title="Budget morning",
                display_tz="America/Vancouver")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["title"] == "Budget morning" and body["display_tz"] == "America/Vancouver"
    assert body["start_at"] == "2024-10-13T10:00:00Z" and body["hidden_parts"] == 0
    pa, pb = body["parts"]
    assert (pa["label"], pa["from_seq"], pa["to_seq"], pa["messages"]) == (a, 1, 3, 3)
    assert (pb["label"], pb["from_seq"], pb["to_seq"]) == (b, 1, 1)
    anchor = Anchor.objects.get(id=pa["anchor_id"])
    assert [s["block_key"] for s in anchor.segments] == ["m1", "m2", "m3"]
    # The same messages give the same anchor as selecting them in the chat.
    same = client.post(f"{P}/{a}/anchor", {"from_seq": 1, "to_seq": 3}, format="json")
    assert same.status_code == 200 and same.json()["id"] == pa["anchor_id"]
    # A chat with nothing in the slice has no part; nothing at all is refused.
    late = keep(client, [a, b], "2024-10-15T23:00:00Z", "2024-10-15T23:59:00Z").json()
    assert [p["label"] for p in late["parts"]] == [b]
    empty = keep(client, [a, b], "2023-01-01T00:00:00Z", "2023-01-02T00:00:00Z")
    assert empty.status_code == 400 and ChatExcerpt.objects.count() == 2


def test_untimed_messages_inside_the_slice_are_kept(client, two):
    a, _ = two
    ChatMessage.objects.filter(run=source_for(a).current_run, seq=2).update(sent_at=None)
    (part,) = keep(client, [a], "2024-10-13T10:00:00Z", "2024-10-13T10:10:00Z").json()["parts"]
    assert (part["from_seq"], part["to_seq"]) == (1, 3)


def test_clock_offset_is_applied_and_kept(client, two):
    a, b = two
    client.post(f"{P}/{b}/clock", {"offset_seconds": -7200, "reason": "Phone two hours fast"}, format="json")
    body = keep(client, [a, b], "2024-10-13T08:00:00Z", "2024-10-13T09:30:00Z").json()
    (part,) = body["parts"]
    assert (part["label"], part["from_seq"], part["to_seq"], part["offset_seconds"]) == (b, 1, 2, -7200)
    # A later correction doesn't change what the excerpt holds.
    client.post(f"{P}/{b}/clock", {"offset_seconds": 0, "reason": "Back to the device clock"}, format="json")
    again = client.get(f"{URL}/{body['id']}").json()
    assert again["parts"][0]["to_seq"] == 2 and again["parts"][0]["offset_seconds"] == -7200


def test_validation(client, two):
    a, b = two
    assert keep(client, [a], "2024-10-14T00:00:00Z", "2024-10-13T00:00:00Z").status_code == 400
    assert keep(client, [a], "2024-01-01T00:00:00Z", "2024-03-01T00:00:00Z").status_code == 400
    assert keep(client, [a, a], "2024-10-13T00:00:00Z", "2024-10-14T00:00:00Z").status_code == 400
    assert keep(client, [], "2024-10-13T00:00:00Z", "2024-10-14T00:00:00Z").status_code == 400


def test_list_edit_and_delete_keeps_the_anchors(client, two):
    a, b = two
    made = keep(client, [a, b], "2024-10-13T10:00:00Z", "2024-10-13T11:00:00Z").json()
    listed = client.get(URL).json()
    assert [e["id"] for e in listed] == [made["id"]]
    resp = client.patch(f"{URL}/{made['id']}", {"title": " Budget ", "note": "Both sides agree"}, format="json")
    assert resp.status_code == 200 and resp.json()["title"] == "Budget" and resp.json()["note"] == "Both sides agree"
    anchors = [p["anchor_id"] for p in made["parts"]]
    assert client.delete(f"{URL}/{made['id']}").status_code == 204
    assert client.get(URL).json() == [] and Anchor.objects.filter(id__in=anchors).count() == 2


def test_hidden_chats_are_404_and_excerpts_stay_in_their_case(client, two, hidden):
    a, b = two
    for label in hidden:
        resp = keep(client, [a, label], "2024-10-13T00:00:00Z", "2024-10-14T00:00:00Z")
        assert resp.status_code == 404 and label not in resp.content.decode()
    assert ChatExcerpt.objects.count() == 0
    made = keep(client, [a, b], "2024-10-13T00:00:00Z", "2024-10-14T00:00:00Z").json()
    assert client.get(f"/api/proceedings/C2/chats/excerpts").json() == []
    assert client.get(f"/api/proceedings/C2/chats/excerpts/{made['id']}").status_code == 404
    assert client.delete(f"/api/proceedings/C2/chats/excerpts/{made['id']}").status_code == 404

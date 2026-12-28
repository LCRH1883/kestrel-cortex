"""Named Confidential / Ignored sections of a private import: folded bars in the side-by-side timeline, kept out of
search, renamed and removed with a log, and listed with evidence tags in the chat timeline list."""

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.chats.models import ChatReviewSectionLog

from .test_api import client, user  # noqa: F401  (fixtures)
from .test_timeline import CHAT_A, P, _review, ids, tl


def _detail(r: str) -> str:
    return f"{P}/reviews/{r.split(':')[1]}"


def _change(client, r, action, selection, **extra):
    revision = client.get(_detail(r)).json()["revision"]
    resp = client.post(_detail(r), {"revision": revision, "action": action, "selection": selection, **extra},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp


def test_sections_fold_reveal_and_stay_out_of_search(client):
    r = _review(client, CHAT_A)
    _change(client, r, "confidential", [2, 3], name="Budget talk")
    section = client.get(_detail(r)).json()["sections"][0]
    assert (section["name"], section["label"], section["count"], section["ranges"]) == (
        "Budget talk", "Budget talk", 2, [[2, 3]])
    # Folded: one bar at the time of its first message instead of the two messages.
    data = tl(client, [r]).json()
    assert [m["id"] for m in data["messages"]] == ["0:1", "0:2", "0:4"]
    bar = data["messages"][1]
    assert bar["kind"] == "section" and bar["body"] == "Budget talk"
    assert bar["section"] == {"id": section["id"], "status": "confidential", "label": "Budget talk", "count": 2,
                              "total": 2, "open": False}
    assert data["columns"][0]["message_count"] == 2
    # Going to a folded message lands on its section's bar.
    assert tl(client, [r], around_msg="0:3").json()["anchor"] == "0:2"
    # Opened: the messages themselves, each naming its section.
    shown = tl(client, [r], reveal=str(section["id"])).json()["messages"]
    assert [m["id"] for m in shown] == ["0:1", "0:2", "0:3", "0:4"]
    assert [m.get("section", {}).get("open") for m in shown] == [None, True, True, None]
    # Never searched or counted, folded or open.
    for reveal in ("", str(section["id"])):
        found = client.get(f"{P}/timeline/search", {"sources": r, "q": "budget", "reveal": reveal}).json()
        assert found["total"] == 0
    days = client.get(f"{P}/density", {"sources": r, "tz": "UTC"}).json()["buckets"]
    assert days == [{"start": "2024-10-13", "counts": [1]}, {"start": "2024-10-14", "counts": [1]}]


def test_section_with_stretches_apart_folds_each_where_it_is(client):
    r = _review(client, CHAT_A)
    _change(client, r, "confidential", [1, 4], name="Advice")
    section = client.get(_detail(r)).json()["sections"][0]
    assert section["ranges"] == [[1, 1], [4, 4]]
    # Two bars, each at its own time; message 4 is not pulled back to 13 Oct.
    msgs = tl(client, [r]).json()["messages"]
    assert [(m["id"], m["kind"], m.get("section", {}).get("count"), m.get("section", {}).get("total")) for m in msgs] == [
        ("0:1", "section", 1, 2), ("0:2", "text", None, None), ("0:3", "text", None, None), ("0:4", "section", 1, 2)]


def test_unnamed_section_is_named_by_status_and_dates(client):
    r = _review(client, CHAT_A)
    _change(client, r, "ignore", [1, 2])
    section = client.get(_detail(r)).json()["sections"][0]
    assert section["name"] == "" and section["label"] == "Ignored · 13 Oct 2024 10:00 – 10:05"


def test_rename_restore_and_log(client):
    r = _review(client, CHAT_A)
    _change(client, r, "confidential", [2, 3, 4])
    sid = client.get(_detail(r)).json()["sections"][0]["id"]
    url = f"{_detail(r)}/sections/{sid}"
    assert client.patch(url, {"name": "Privileged advice"}, format="json").json()["label"] == "Privileged advice"
    _change(client, r, "restore", [3])
    data = client.get(_detail(r)).json()
    assert data["sections"][0]["ranges"] == [[2, 2], [4, 4]] and data["marks"] == {"2": "confidential",
                                                                                   "4": "confidential"}
    assert client.delete(url).status_code == 200
    data = client.get(_detail(r)).json()
    assert data["sections"] == [] and data["marks"] == {}
    log = ChatReviewSectionLog.objects.filter(section_id_at=sid).values_list("action", "name", "ranges")
    assert list(log) == [("set", "", [[2, 4]]), ("renamed", "Privileged advice", [[2, 4]]),
                         ("changed", "Privileged advice", [[2, 2], [4, 4]]),
                         ("removed", "Privileged advice", [[2, 2], [4, 4]])]
    # Only the owner.
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user(username="someone-else"))
    _change(client, r, "ignore", [1])
    sid = client.get(_detail(r)).json()["sections"][0]["id"]
    assert other.patch(f"{_detail(r)}/sections/{sid}", {"name": "x"}, format="json").status_code == 404
    assert other.get(f"{P}/index").json() == {"entries": []}


def test_index_lists_sections_and_evidence_in_time_order(client):
    r = _review(client, CHAT_A)
    _change(client, r, "ignore", [4], name="Small talk")
    revision = client.get(_detail(r)).json()["revision"]
    filed = client.post(_detail(r), {"action": "file", "selection": [2, 3], "revision": revision,
                                     "title": "Budget messages"}, format="json")
    assert filed.status_code == 200, filed.content
    entries = client.get(f"{P}/index").json()["entries"]
    assert [(e["kind"], e["label"], e["msg"], e["start"]) for e in entries] == [
        ("evidence", "Budget messages", 2, "2024-10-13T10:05:00Z"),
        ("ignore", "Small talk", 4, "2024-10-14T09:00:00Z"),
    ]
    assert entries[0]["evidence"] == filed.json()["label"] and entries[0]["review"] == int(r.split(":")[1])


def test_existing_marks_become_sections_and_restricted_is_confidential(client):
    import importlib

    from django.apps import apps

    from caseorg_core.chats.models import ChatReview, ChatReviewSection

    r = _review(client, CHAT_A)
    pk = int(r.split(":")[1])
    ChatReview.objects.filter(pk=pk).update(marks={"1": "restricted", "2": "confidential", "4": "ignore", "x": "ignore"})
    importlib.import_module("caseorg_core.chats.migrations.0026_review_sections").group_marks(apps, None)
    assert ChatReview.objects.get(pk=pk).marks == {"1": "confidential", "2": "confidential", "4": "ignore", "x": "ignore"}
    assert list(ChatReviewSection.objects.filter(review_id=pk).values_list("status", "ranges", "name")) == [
        ("confidential", [[1, 2]], ""), ("ignore", [[4, 4]], "")]
    assert ids(tl(client, [r])) == ["0:1", "0:3", "0:4"]  # 1 and 4 are folded bars

"""Case scope windows: Included / Excluded time across every chat of a case. Out-of-scope stretches fold in the
side-by-side timeline and stay out of timeline search, the day strip, search across chats, case search and AI."""

from datetime import UTC, datetime

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatMessage, ChatScope, ChatScopeLog
from caseorg_core.chats.services import case_scope

from .test_api import chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_timeline import CHAT_A, CHAT_B, P, _chat, _review, ids, tl, two  # noqa: F401


def _add(client, **body):
    resp = client.post(f"{P}/scopes", body, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


def _at(day, hour=0, minute=0):
    return datetime(2024, 10, day, hour, minute, tzinfo=UTC)


def _folds(*windows):
    return [(f.key, f.status, f.scope.name if f.scope else None)
            for f in case_scope.CaseScope([ChatScope(id=i, mode=m, start=s, end=e, name=n, enabled=True)
                                           for i, (m, s, e, n) in enumerate(windows, 1)]).folds]


def test_folds_from_included_and_excluded_windows():
    ms = lambda d: str(int(d.timestamp() * 1000))  # noqa: E731
    # Included 13 Oct–15 Oct, excluding the 14th: before, the 14th and after are out of scope.
    folds = _folds(("include", _at(13), _at(15), "Dispute"), ("exclude", _at(14), _at(15), "Holiday"))
    assert folds == [(f"_{ms(_at(13))}", "not_included", None),
                     (f"{ms(_at(14))}_{ms(_at(15))}", "excluded", "Holiday"),
                     (f"{ms(_at(15))}_", "not_included", None)]
    # Excluded before a date only.
    assert _folds(("exclude", None, _at(13), "Before")) == [(f"_{ms(_at(13))}", "excluded", "Before")]
    # Switched off or removed windows do not count.
    off = case_scope.CaseScope([ChatScope(id=1, mode="exclude", end=_at(13), enabled=False)])
    assert not off and off.fold_at(_at(1)) is None


def test_api_add_change_switch_remove_and_log(client):
    s = _add(client, mode="exclude", end="2024-10-14T00:00:00Z", name="Before the deal")
    assert (s["mode"], s["start"], s["end"], s["enabled"]) == ("exclude", None, "2024-10-14T00:00:00Z", True)
    url = f"{P}/scopes/{s['id']}"
    assert client.patch(url, {"enabled": False}, format="json").json()["enabled"] is False
    assert client.patch(url, {"name": "Before the agreement"}, format="json").status_code == 200
    bad = client.patch(url, {"start": "2024-10-15T00:00:00Z"}, format="json")
    assert bad.status_code == 400  # after its end
    assert client.post(f"{P}/scopes", {"mode": "include"}, format="json").status_code == 400  # no bounds
    assert client.delete(url).status_code == 204
    data = client.get(f"{P}/scopes").json()
    assert data["scopes"] == []
    assert [e["action"] for e in data["log"]] == ["removed", "changed", "off", "added"]
    assert ChatScope.objects.get(pk=s["id"]).removed_at is not None
    entry = ChatScopeLog.objects.first()
    try:
        entry.save()
    except ValueError:
        pass
    else:
        raise AssertionError("the log must be append-only")


def test_timeline_folds_out_of_scope_and_keeps_it_out_of_search(client, two):
    a, b = two
    s = _add(client, mode="exclude", start="2024-10-13T10:01:00Z", end="2024-10-14T00:00:00Z", name="Budget day")
    data = tl(client, [a, b]).json()
    assert [m["id"] for m in data["messages"]] == ["0:1", "0:4", "1:3"]
    [fold] = data["folds"]
    assert (fold["status"], fold["name"], fold["scope"], fold["counts"], fold["open"]) == (
        "excluded", "Budget day", s["id"], [2, 2], False)
    # Opened: its messages, each tagged with the fold.
    shown = tl(client, [a, b], scope_open=fold["key"]).json()
    assert ids_of(shown) == ["0:1", "0:2", "0:3", "1:1", "1:2", "0:4", "1:3"]
    assert [m.get("fold") for m in shown["messages"]] == [None, *[fold["key"]] * 4, None, None]
    # Never searched or counted, folded or open.
    for opened in ("", fold["key"]):
        found = client.get(f"{P}/timeline/search", {"sources": f"{a},{b}", "q": "budget", "scope_open": opened})
        assert found.json()["total"] == 0
    days = client.get(f"{P}/density", {"sources": f"{a},{b}", "tz": "UTC"}).json()["buckets"]
    assert days == [{"start": "2024-10-13", "counts": [1, 0]}, {"start": "2024-10-14", "counts": [1, 0]},
                    {"start": "2024-10-15", "counts": [0, 1]}]
    # Going to a folded message opens the window next to the fold.
    assert tl(client, [a, b], around_msg="0:3").json()["anchor"] == "0:4"
    # Switched off: everything is back.
    client.patch(f"{P}/scopes/{s['id']}", {"enabled": False}, format="json")
    assert ids(tl(client, [a, b])) == ["0:1", "0:2", "0:3", "1:1", "1:2", "0:4", "1:3"]
    assert client.get(f"{P}/timeline/search", {"sources": f"{a},{b}", "q": "budget"}).json()["total"] == 3


def ids_of(data):
    return [m["id"] for m in data["messages"]]


def test_included_window_and_private_import(client, two):
    a, _ = two
    r = _review(client, CHAT_A)
    _add(client, mode="include", start="2024-10-14T00:00:00Z", name="After the call")
    data = tl(client, [a, r]).json()
    assert ids_of(data) == ["0:4", "1:4"]
    [fold] = data["folds"]
    assert (fold["status"], fold["start"], fold["counts"]) == ("not_included", None, [3, 3])
    assert client.get(f"{P}/timeline/search", {"sources": r, "q": "budget"}).json()["total"] == 0
    # A private message folded out of scope still has a place to go to.
    assert tl(client, [r], around_msg="0:2").json()["anchor"] == "0:4"


def test_search_across_chats_case_search_and_ai_leave_it_out(client, two):
    a, _ = two
    case = Proceeding.objects.get(code="C1")
    across = lambda: client.post(f"{P}/across", {"q": "budget"}, format="json").json()["total"]  # noqa: E731
    search = lambda: [r["label"] for r in client.get("/api/proceedings/C1/search", {"q": "budget"}).json()["results"]  # noqa: E731
                      if r["kind"] == "evidence_passage"]
    assert across() == 3 and len(search()) == 3
    budget = set(ChatMessage.objects.filter(body_text__icontains="budget").values_list("block_id", flat=True))
    assert ai_scope.out_of_case_scope(case, budget) == set() and ai_scope.out_of_case_scope_query(case) is None
    _add(client, mode="exclude", start="2024-10-13T10:01:00Z", end="2024-10-14T00:00:00Z")
    assert across() == 0 and search() == []
    assert ai_scope.out_of_case_scope(case, budget) == budget
    assert set(ai_scope.out_of_case_scope_query(case).values_list("block_id", flat=True)) > budget  # and "Thanks"


def test_chat_timeline_list_shows_windows(client):
    _add(client, mode="exclude", end="2024-10-13T00:00:00Z", name="Before")
    _add(client, mode="include", start="2024-10-14T00:00:00Z", name="Hearing", enabled=False)
    entries = client.get(f"{P}/index").json()["entries"]
    assert [(e["kind"], e["name"], e["mode"], e["enabled"]) for e in entries] == [
        ("scope", "Before", "exclude", True), ("scope", "Hearing", "include", False)]


def test_single_chat_marks_out_of_scope_and_search_leaves_it_out(client, two):
    a, _ = two
    _add(client, mode="exclude", start="2024-10-13T10:01:00Z", end="2024-10-14T00:00:00Z", name="Budget day")
    base = chat_base(a)
    msgs = client.get(f"{base}/messages").json()["messages"]
    assert [(m["seq"], m.get("scope", {}).get("name")) for m in msgs] == [
        (1, None), (2, "Budget day"), (3, "Budget day"), (4, None)]
    assert msgs[1]["scope"]["status"] == "excluded"
    assert client.get(f"{base}/messages", {"q": "budget"}).json()["total"] == 0
    assert client.get(f"{base}/messages", {"q": "done"}).json()["total"] == 1


def test_private_section_across_the_edge_of_an_out_of_scope_stretch(client):
    from .test_review_sections import _change

    r = _review(client, CHAT_A)
    _change(client, r, "confidential", [1, 2, 3], name="Advice")
    # 10:00 is out of scope, 10:05 (messages 2 and 3) is not: the section's bar moves to message 2.
    _add(client, mode="exclude", end="2024-10-13T10:01:00Z")
    msgs = tl(client, [r]).json()["messages"]
    assert [(m["id"], m["kind"]) for m in msgs] == [("0:2", "section"), ("0:4", "text")]
    assert tl(client, [r], around_msg="0:3").json()["anchor"] == "0:2"
    assert tl(client, [r], around_msg="0:1").json()["anchor"] == "0:2"

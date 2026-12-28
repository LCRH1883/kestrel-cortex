"""Side-by-side timeline API: merged order, keyset pages, offsets, density, search, views, clock and scope."""

import pytest

from caseorg_core.chats.models import ChatMessage, ChatTimelineView, ClockCorrection
from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.models import ExtractionRun

from .test_api import client, process, source_for, upload, user  # noqa: F401  (fixtures)

# Seconds precision, UTC device clock; every day is above 12 so the date order is settled.
CHAT_A = (
    "[13/10/2024, 10:00:00] Ana Park: Morning plan\n"
    "[13/10/2024, 10:05:00] Ben Ortiz: Budget draft attached\n"
    "[13/10/2024, 10:05:00] Ana Park: see budget\n"
    "[14/10/2024, 09:00:00] Ben Ortiz: Done\n"
)
CHAT_B = (
    "[13/10/2024, 10:05:00] Cy Moreau: Budget approved\n"
    "[13/10/2024, 11:00:00] Dee Novak: Thanks\n"
    "[15/10/2024, 23:30:00] Cy Moreau: Late note\n"
)
ALL_AB = ["0:1", "0:2", "0:3", "1:1", "1:2", "0:4", "1:3"]


def _chat(client, text, name, proceeding="C1"):
    result = upload(client, text, name=name, proceeding=proceeding, timezone="UTC", timezone_confirmed="true")
    run = process(source_for(result["label"], proceeding=proceeding))
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    return result["label"]


@pytest.fixture
def two(client):
    return _chat(client, CHAT_A, "WhatsApp Chat with Ana Park.txt"), _chat(client, CHAT_B, "WhatsApp Chat - Cy.txt")


P = "/api/proceedings/C1/chats"


def tl(client, sources, code="C1", **params):
    return client.get(f"/api/proceedings/{code}/chats/timeline", {"sources": ",".join(sources), **params})


def ids(resp):
    assert resp.status_code == 200, resp.content
    return [m["id"] for m in resp.json()["messages"]]


# ------------------------------------------------------------------ order and pages


def test_merge_order_with_ties_and_columns(client, two):
    a, b = two
    resp = tl(client, [a, b])
    assert ids(resp) == ALL_AB
    data = resp.json()
    assert data["has_before"] is False and data["has_after"] is False and data["anchor"] is None
    first = data["messages"][0]
    assert first["at"] == first["sent_at"] == "2024-10-13T10:00:00Z"
    assert first["sender"] == "Ana Park" and first["body"] == "Morning plan" and first["lines"] == [1, 1]
    col_a, col_b = data["columns"]
    assert (col_a["col"], col_a["label"], col_b["col"], col_b["label"]) == (0, a, 1, b)
    assert col_a["message_count"] == 4 and col_a["untimed_count"] == 0 and col_a["precision"] == "second"
    assert col_a["coverage_start"] == "2024-10-13T10:00:00Z" and col_a["coverage_end"] == "2024-10-14T09:00:00Z"
    assert col_a["timezone"] == "UTC" and col_a["timezone_confirmed"] is True and col_a["offset_seconds"] == 0
    assert col_a["platform"] == "whatsapp" and col_a["generation"] == 1 and col_a["flags"] == []
    assert data["before_cursor"] == "20241013T100000.000000Z~0~1"
    assert data["after_cursor"] == "20241015T233000.000000Z~1~3"
    # Column order decides ties: with B first, its 10:05 message comes before A's.
    assert ids(tl(client, [b, a])) == ["1:1", "0:1", "1:2", "1:3", "0:2", "1:4", "0:3"]


def test_keyset_pages_cover_every_message_once_both_ways(client, two):
    a, b = two
    seen, cursor = [], None
    while True:
        data = tl(client, [a, b], limit=2, **({"after": cursor} if cursor else {})).json()
        seen += [m["id"] for m in data["messages"]]
        assert data["has_before"] is (cursor is not None)
        if not data["has_after"]:
            break
        cursor = data["after_cursor"]
    assert seen == ALL_AB
    back, cursor = [], data["after_cursor"]
    back += [m["id"] for m in tl(client, [a, b], before=cursor, limit=1000).json()["messages"]]
    assert back + ["1:3"] == ALL_AB
    back, cursor = [], "20241016T000000.000000Z~0~1"
    while True:
        data = tl(client, [a, b], limit=3, before=cursor).json()
        back = [m["id"] for m in data["messages"]] + back
        if not data["has_before"]:
            break
        cursor = data["before_cursor"]
    assert back == ALL_AB


def test_around_time_and_message_set_anchor(client, two):
    a, b = two
    data = tl(client, [a, b], around="2024-10-13T10:05:00Z", limit=4).json()
    assert [m["id"] for m in data["messages"]] == ["0:1", "0:2", "0:3", "1:1"]
    assert data["anchor"] == "0:2" and data["has_before"] is False and data["has_after"] is True
    data = tl(client, [a, b], around_msg="1:1", limit=2).json()
    assert [m["id"] for m in data["messages"]] == ["0:3", "1:1"]
    assert data["anchor"] == "1:1" and data["has_before"] is True and data["has_after"] is True
    data = tl(client, [a, b], around="2030-01-01T00:00:00+00:00", limit=4).json()
    assert data["anchor"] is None and [m["id"] for m in data["messages"]] == ["0:4", "1:3"]
    assert tl(client, [a, b], around_msg="1:99").status_code == 404


@pytest.mark.parametrize("params", [
    {"after": "garbage"}, {"before": "20241013T100000Z~0~1"}, {"after": "20241013T100000.000000Z~5~1"},
    {"after": "20241013T100000.000000Z~0~1", "before": "20241013T100000.000000Z~0~1"},
    {"around": "not a date"}, {"around_msg": "x"}, {"around_msg": "7:1"},
])
def test_bad_page_parameters_are_400(client, two, params):
    assert tl(client, list(two), **params).status_code == 400


def test_bad_sources_are_400(client, two):
    a, _ = two
    assert client.get(f"{P}/timeline").status_code == 400
    assert tl(client, [a, a]).status_code == 400
    assert tl(client, [a] + [f"EV-{i}" for i in range(8)]).status_code == 400


def test_offset_shifts_order_and_coverage(client, two):
    a, b = two
    resp = client.post(f"{P}/{b}/clock", {"offset_seconds": -7200, "reason": "Phone clock two hours fast"},
                       format="json")
    assert resp.status_code == 200, resp.content
    data = tl(client, [a, b]).json()
    assert [m["id"] for m in data["messages"]][:3] == ["1:1", "1:2", "0:1"]
    moved = data["messages"][0]
    assert moved["at"] == "2024-10-13T08:05:00Z" and moved["sent_at"] == "2024-10-13T10:05:00Z"
    col_b = data["columns"][1]
    assert col_b["offset_seconds"] == -7200
    assert col_b["coverage_start"] == "2024-10-13T08:05:00Z" and col_b["coverage_end"] == "2024-10-15T21:30:00Z"
    # Keyset across an offset column still visits everything once.
    first = tl(client, [a, b], limit=3).json()
    rest = tl(client, [a, b], after=first["after_cursor"]).json()
    assert [m["id"] for m in first["messages"] + rest["messages"]] == [m["id"] for m in data["messages"]]
    summary = {s["label"]: s for s in client.get(P).json()["sources"]}
    assert summary[b]["offset_seconds"] == -7200 and summary[a]["offset_seconds"] == 0


def test_untimed_messages_are_counted_not_streamed(client, two):
    a, b = two
    ChatMessage.objects.filter(run=source_for(a).current_run, seq=4).update(sent_at=None)
    data = tl(client, [a, b]).json()
    assert "0:4" not in [m["id"] for m in data["messages"]]
    col_a = data["columns"][0]
    assert col_a["untimed_count"] == 1 and col_a["message_count"] == 4
    assert col_a["coverage_end"] == "2024-10-13T10:05:00Z"


# ------------------------------------------------------------------ density and search


def test_density_per_day_in_zone_with_offset(client, two):
    a, b = two
    url = f"{P}/density"
    data = client.get(url, {"sources": f"{a},{b}", "tz": "America/Toronto"}).json()
    assert data["tz"] == "America/Toronto" and data["bucket"] == "day" and len(data["columns"]) == 2
    assert data["buckets"] == [{"start": "2024-10-13", "counts": [3, 2]}, {"start": "2024-10-14", "counts": [1, 0]},
                               {"start": "2024-10-15", "counts": [0, 1]}]
    client.post(f"{P}/{b}/clock", {"offset_seconds": 5 * 3600, "reason": "Clock five hours slow"}, format="json")
    data = client.get(url, {"sources": f"{a},{b}", "tz": "America/Toronto"}).json()
    assert data["buckets"][-1] == {"start": "2024-10-16", "counts": [0, 1]}
    hours = client.get(url, {"sources": f"{a},{b}", "tz": "UTC", "bucket": "hour"}).json()["buckets"]
    assert hours[0] == {"start": "2024-10-13T10:00", "counts": [3, 0]}
    assert hours[1] == {"start": "2024-10-13T15:00", "counts": [0, 1]}
    assert client.get(url, {"sources": a, "tz": "Mars/Base"}).status_code == 400
    assert client.get(url, {"sources": a, "bucket": "week"}).status_code == 400


def test_search_across_columns(client, two):
    a, b = two
    url = f"{P}/timeline/search"
    data = client.get(url, {"sources": f"{a},{b}", "q": "budget"}).json()
    assert [h["id"] for h in data["hits"]] == ["0:2", "0:3", "1:1"] and data["total"] == 3
    assert data["hits"][2] == {"id": "1:1", "col": 1, "seq": 1, "at": "2024-10-13T10:05:00Z",
                               "sender": "Cy Moreau", "name": "Cy Moreau", "body": "Budget approved",
                               "duplicate_of": None}
    limited = client.get(url, {"sources": f"{a},{b}", "q": "budget", "limit": 2}).json()
    assert len(limited["hits"]) == 2 and limited["total"] == 3
    assert [h["id"] for h in client.get(url, {"sources": f"{a},{b}", "q": "Dee"}).json()["hits"]] == ["1:2"]
    assert client.get(url, {"sources": a, "q": "b"}).status_code == 400


# ------------------------------------------------------------------ saved views


def test_views_crud_and_validation(client, two):
    a, b = two
    url = f"{P}/views"
    resp = client.post(url, {"title": "Both chats", "columns": [b, a], "grouping": "hour", "gap_minutes": 60,
                             "display_tz": "Europe/Paris"}, format="json")
    assert resp.status_code == 201, resp.content
    view = resp.json()
    assert view["columns"] == [b, a] and view["hidden_columns"] == 0
    assert (view["grouping"], view["gap_minutes"], view["display_tz"]) == ("hour", 60, "Europe/Paris")
    assert [v["id"] for v in client.get(url).json()["views"]] == [view["id"]]
    one = f"{url}/{view['id']}"
    patched = client.patch(one, {"title": "Renamed", "columns": [a]}, format="json").json()
    assert patched["title"] == "Renamed" and patched["columns"] == [a] and patched["grouping"] == "hour"
    assert client.get(one).json()["title"] == "Renamed"
    for bad in ({"title": "", "columns": [a]}, {"title": "x", "columns": []}, {"title": "x", "columns": [a, a]},
                {"title": "x", "columns": [a], "grouping": "week"}, {"title": "x", "columns": [a], "gap_minutes": 5},
                {"title": "x", "columns": [a], "gap_minutes": 43201}, {"title": "x", "columns": [a] * 9},
                {"title": "x", "columns": [a], "display_tz": "Nowhere/City"}, {"title": "x", "columns": ["EV-9999"]}):
        assert client.post(url, bad, format="json").status_code == 400, bad
    assert client.get(f"/api/proceedings/C2/chats/views/{view['id']}").status_code == 404
    assert client.patch(f"/api/proceedings/C2/chats/views/{view['id']}", {"title": "x"}, format="json").status_code \
        == 404
    assert client.delete(f"/api/proceedings/C2/chats/views/{view['id']}").status_code == 404
    assert client.get("/api/proceedings/C2/chats/views").json()["views"] == []
    assert client.delete(one).status_code == 204
    assert client.get(one).status_code == 404


# ------------------------------------------------------------------ clock correction


def test_clock_correction_log_and_validation(client, two):
    a, _ = two
    url = f"{P}/{a}/clock"
    assert client.get(url).json() == {"offset_seconds": 0, "history": []}
    before = list(ChatMessage.objects.filter(run=source_for(a).current_run).values_list("seq", "sent_at"))
    client.post(url, {"offset_seconds": 90, "reason": "Off by ninety seconds"}, format="json")
    data = client.post(url, {"offset_seconds": -30, "reason": "Measured again"}, format="json").json()
    assert data["offset_seconds"] == -30
    assert [(h["offset_seconds"], h["previous_offset_seconds"], h["reason"]) for h in data["history"]] == \
        [(-30, 90, "Measured again"), (90, 0, "Off by ninety seconds")]
    assert data["history"][0]["created_by"] == "tester" and data["history"][0]["created_at"]
    assert client.get(url).json() == data
    for bad in ({"offset_seconds": 10}, {"offset_seconds": 10, "reason": "   "}, {"reason": "x"},
                {"offset_seconds": 7 * 86400 + 1, "reason": "x"}, {"offset_seconds": True, "reason": "x"},
                {"offset_seconds": "soon", "reason": "x"}):
        assert client.post(url, bad, format="json").status_code == 400, bad
    source = source_for(a)
    assert source.clock_offset_seconds == -30
    assert source.version.extraction_runs.count() == 1  # no new parse
    assert list(ChatMessage.objects.filter(run=source.current_run).values_list("seq", "sent_at")) == before
    with pytest.raises(ValueError):
        ClockCorrection.objects.first().save()
    with pytest.raises(ValueError):
        ClockCorrection.objects.first().delete()


# ------------------------------------------------------------------ scope


@pytest.fixture
def hidden(client, two):
    """A chat in the Inbox and one in proceeding C2: neither is visible in C1."""
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.documents import numbering

    # Advance inbox and C2 per-case counters past C1's labels so their labels are absent from C1.
    c2 = Proceeding.objects.get(code="C2")
    for _ in range(2):
        numbering.next_label("", proceeding=None)
        numbering.next_label("", proceeding=c2)
    inbox = _chat(client, CHAT_B.replace("Thanks", "Thank you"), "WhatsApp Chat - Inbox.txt", proceeding="")
    other = _chat(client, CHAT_A.replace("Morning", "Evening"), "WhatsApp Chat - Other.txt", proceeding="C2")
    return inbox, other


def test_hidden_chats_are_404_everywhere(client, two, hidden):
    a, b = two
    for label in [*hidden, "EV-99999"]:
        sources = f"{a},{label},{b}"
        for url, extra in ((f"{P}/timeline", {}), (f"{P}/density", {}), (f"{P}/timeline/search", {"q": "budget"})):
            resp = client.get(url, {"sources": sources, **extra})
            assert resp.status_code == 404, (url, label)
            assert label not in resp.content.decode() and "count" not in resp.content.decode()
        resp = client.post(f"{P}/views", {"title": "x", "columns": [a, label]}, format="json")
        assert resp.status_code == 400 and label not in resp.content.decode()
        assert client.get(f"{P}/{label}/clock").status_code == 404
        assert client.post(f"{P}/{label}/clock", {"offset_seconds": 5, "reason": "x"}, format="json") \
            .status_code == 404
    assert ClockCorrection.objects.count() == 0
    # A C1 chat is just as hidden from C2.
    assert tl(client, [a], code="C2").status_code == 404
    assert tl(client, [hidden[1]], code="C2").status_code == 200


def test_counts_never_include_hidden_chats(client, two, hidden):
    a, b = two
    inbox, other = hidden
    data = tl(client, [a, b]).json()
    assert len(data["messages"]) == 7 and [c["label"] for c in data["columns"]] == [a, b]
    assert client.get(f"{P}/timeline/search", {"sources": f"{a},{b}", "q": "Evening"}).json() == \
        {"hits": [], "total": 0, "transcript_hits": []}
    density = client.get(f"{P}/density", {"sources": f"{a},{b}"}).json()["buckets"]
    assert sum(sum(row["counts"]) for row in density) == 7
    # A saved view keeps labels that later stop being visible, but only reports how many.
    view = ChatTimelineView.objects.create(proceeding=Proceeding.objects.get(code="C1"), title="Old",
                                           columns=[a, inbox, other])
    listed = client.get(f"{P}/views").json()["views"]
    assert listed == [client.get(f"{P}/views/{view.id}").json()]
    assert listed[0]["columns"] == [a] and listed[0]["hidden_columns"] == 2
    body = client.get(f"{P}/views").content.decode()
    assert inbox not in body and other not in body


# ------------------------------------------------------------------ private imports


def _review(client, text, name="Private.txt"):
    from django.core.files.uploadedfile import SimpleUploadedFile

    resp = client.post(f"{P}/reviews", {"file": SimpleUploadedFile(name, text.encode())}, format="multipart")
    assert resp.status_code == 201, resp.content
    return f"review:{resp.data['id']}"


def test_private_imports_side_by_side_with_filed_chat(client, two):
    a, _ = two
    r = _review(client, CHAT_B)
    resp = tl(client, [a, r])
    assert ids(resp) == ALL_AB
    data = resp.json()
    assert data["columns"][1]["private"] is True and data["columns"][1]["platform_label"] == "Private import"
    assert data["columns"][1]["message_count"] == 3
    assert data["messages"][3]["at"] == "2024-10-13T10:05:00Z" and data["messages"][3]["name"] == "Cy Moreau"
    # Colour keys match the import's People & colours: every private sender is listed, each message names one.
    keys = {s["key"] for s in data["columns"][1]["senders"]}
    private = [m for m in data["messages"] if m["col"] == 1 and m["kind"] != "system"]
    assert private and all(m["sender_key"] in keys for m in private)
    assert all("sender_key" not in m for m in data["messages"] if m["col"] == 0)
    # Keyset pages and jumps work the same way.
    first = tl(client, [a, r], limit=3).json()
    rest = tl(client, [a, r], after=first["after_cursor"]).json()
    assert [m["id"] for m in first["messages"] + rest["messages"]] == ALL_AB
    assert tl(client, [a, r], around_msg="1:2", limit=2).json()["anchor"] == "1:2"
    found = client.get(f"{P}/timeline/search", {"sources": f"{a},{r}", "q": "budget"}).json()
    assert [h["id"] for h in found["hits"]] == ["0:2", "0:3", "1:1"] and found["total"] == 3
    days = client.get(f"{P}/density", {"sources": r, "tz": "UTC"}).json()["buckets"]
    assert days == [{"start": "2024-10-13", "counts": [2]}, {"start": "2024-10-15", "counts": [1]}]


def test_private_import_hides_blocked_messages_and_other_owners(client):
    from django.contrib.auth import get_user_model

    from caseorg_core.chats.models import ChatReview

    r = _review(client, CHAT_A)
    pk = int(r.split(":")[1])
    ChatReview.objects.filter(pk=pk).update(marks={"2": "restricted"})
    assert ids(tl(client, [r])) == ["0:1", "0:3", "0:4"]
    ChatReview.objects.filter(pk=pk).update(owner=get_user_model().objects.create_user(username="someone-else"))
    assert tl(client, [r]).status_code == 404
    assert tl(client, ["review:x"]).status_code == 404

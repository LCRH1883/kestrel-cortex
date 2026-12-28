"""Teams: sender identity (email / Entra ID), names by identity, and one message held in several files."""

import pytest

from caseorg_core.chats.models import ChatParticipant, ParticipantMapping
from caseorg_core.extraction.models import ExtractionRun

from . import samples as S
from .test_api import chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_parsers import run
from .test_timeline import CHAT_A, tl

ALEX = "alex.doe@example.test"


def _chat(client, text, name, proceeding="C1"):
    result = upload(client, text, name=name, proceeding=proceeding)
    parsed = process(source_for(result["label"], proceeding=proceeding))
    assert parsed.status == ExtractionRun.Status.READY, (parsed.failed_step, parsed.error)
    return result["label"]


@pytest.fixture
def two(client):
    """Two transcript files of one chat in C1: the second repeats messages 2 and 3 of the first and adds one."""
    return _chat(client, S.TEAMS_TRANSCRIPT, "Chat 1.html"), _chat(client, S.TEAMS_TRANSCRIPT_LATER, "Chat 2.html")


def _marks(resp):
    assert resp.status_code == 200, resp.content
    return {m["id"]: m["duplicate_of"] for m in resp.json()["messages"]}


# ------------------------------------------------------------------ parser


def test_teams_sender_identity_is_the_email_then_the_entra_id():
    first, second, third = run(S.TEAMS_TRANSCRIPT.encode(), "teams-purview").messages
    assert (first.handle, first.user_id) == (ALEX, S.ALEX_ID)
    assert (second.handle, second.user_id) == ("sam.lee@example.test", S.SAM_ID)
    assert (third.handle, third.user_id) == (ALEX, "")  # no id in its JSON: the email is enough
    later = run(S.TEAMS_TRANSCRIPT_LATER.encode(), "teams-purview").messages
    assert [(m.sender, m.handle) for m in later[1:]] == [("Alexandra Doe-Roy", ALEX)] * 2  # lower-cased
    # No email in the visible author: the id from the JSON is the identity, whatever the keys' case.
    bare = S.TEAMS_TRANSCRIPT.replace(S.ALEX, "Alex Doe").replace('"From"', '"from"')
    assert run(bare.encode(), "teams-purview").messages[0].handle == S.ALEX_ID
    flat = S.TEAMS_TRANSCRIPT.replace(S.ALEX, "Alex Doe").replace('"From": {"user": {"id": "' + S.ALEX_ID + '"',
                                                                  '"SenderObjectId": "ID-7", "x": {"y": {"z": "'
                                                                  + S.ALEX_ID + '"')
    assert run(flat.encode(), "teams-purview").messages[0].handle == "id-7"


def test_teams_one_name_for_two_accounts_gets_no_identity():
    html = S.TEAMS_TRANSCRIPT.replace("Sam Lee &lt;sam.lee@example.test&gt;", "Alex Doe &lt;other@example.test&gt;")
    result = run(html.encode(), "teams-purview")
    assert [m.handle for m in result.messages] == ["", "", ""]
    assert "teams_name_shared" in [w["code"] for w in result.warnings]
    assert "teams_name_shared" not in [w["code"] for w in run(S.TEAMS_TRANSCRIPT.encode(), "teams-purview").warnings]


def test_identity_is_stored_on_participants(client, two):
    a, b = two
    people = {p.name: p.handle for p in ChatParticipant.objects.filter(run=source_for(b).current_run)}
    assert people == {"Sam Lee": "sam.lee@example.test", "Alexandra Doe-Roy": ALEX}
    detail = client.get(chat_base(a)).json()
    assert {p["name"]: p["handle"] for p in detail["participants"]} == {"Alex Doe": ALEX,
                                                                        "Sam Lee": "sam.lee@example.test"}


# ------------------------------------------------------------------ names by identity


def test_a_name_follows_the_account_across_chats_and_display_names(client, two):
    a, b = two
    resp = client.put(f"{chat_base(a)}/people", {"name": "Alex Doe", "display_name": "A. Doe (CFO)"}, format="json")
    assert resp.status_code == 200, resp.content
    assert ParticipantMapping.objects.get().handle == ALEX
    # The other file knows the account under another display name: it reads under the same name.
    msgs = client.get(f"{chat_base(b)}/messages").json()["messages"]
    assert {(m["sender"], m["name"]) for m in msgs} == {("Sam Lee", "Sam Lee"), ("Alexandra Doe-Roy", "A. Doe (CFO)")}
    rows = {p["name"]: p for p in client.get(f"{chat_base(b)}/people").json()["people"]}
    assert rows["Alexandra Doe-Roy"]["shown"] == "A. Doe (CFO)" and rows["Alexandra Doe-Roy"]["inherited"] is True
    assert rows["Alexandra Doe-Roy"]["handle"] == ALEX and rows["Alexandra Doe-Roy"]["display_name"] == ""
    assert rows["Sam Lee"]["inherited"] is False and rows["Sam Lee"]["shown"] == "Sam Lee"
    line = tl(client, [a, b]).json()["messages"]
    assert {m["name"] for m in line if m["sender"] != "Sam Lee"} == {"A. Doe (CFO)"}
    hits = client.get("/api/proceedings/C1/chats/timeline/search", {"sources": f"{a},{b}", "q": "Final"}).json()["hits"]
    assert [(h["sender"], h["name"]) for h in hits] == [("Alexandra Doe-Roy", "A. Doe (CFO)")]
    # A name given in the chat itself wins there, and changes nothing in the first chat.
    client.put(f"{chat_base(b)}/people", {"name": "Alexandra Doe-Roy", "display_name": "Alexandra"}, format="json")
    rows = {p["name"]: p for p in client.get(f"{chat_base(b)}/people").json()["people"]}
    assert rows["Alexandra Doe-Roy"]["shown"] == "Alexandra" and rows["Alexandra Doe-Roy"]["inherited"] is False
    own = {p["name"]: p["shown"] for p in client.get(f"{chat_base(a)}/people").json()["people"]}
    assert own["Alex Doe"] == "A. Doe (CFO)"


def test_a_mapping_saved_before_identities_applies_by_the_current_reading(client, two):
    a, b = two
    client.put(f"{chat_base(a)}/people", {"name": "Alex Doe", "display_name": "Alex D."}, format="json")
    ParticipantMapping.objects.update(handle="")  # as saved before migration 0006
    msgs = client.get(f"{chat_base(b)}/messages").json()["messages"]
    assert {m["name"] for m in msgs if m["sender"] == "Alexandra Doe-Roy"} == {"Alex D."}


# ------------------------------------------------------------------ duplicates


def test_timeline_marks_a_message_already_in_an_earlier_column(client, two):
    a, b = two
    resp = tl(client, [a, b])
    assert _marks(resp) == {"0:1": None, "0:2": None, "1:1": {"col": 0, "seq": 2}, "0:3": None,
                            "1:2": {"col": 0, "seq": 3}, "1:3": None}
    assert list(_marks(resp)) == ["0:1", "0:2", "1:1", "0:3", "1:2", "1:3"]  # every occurrence keeps its place
    # Column order decides which copy is the first one.
    assert _marks(tl(client, [b, a])) == {"1:1": None, "0:1": None, "1:2": {"col": 0, "seq": 1}, "0:2": None,
                                          "1:3": {"col": 0, "seq": 2}, "0:3": None}
    assert set(_marks(tl(client, [b])).values()) == {None}


def test_duplicates_are_marked_on_every_page(client, two):
    a, b = two
    first = tl(client, [a, b], limit=2).json()
    assert [m["id"] for m in first["messages"]] == ["0:1", "0:2"]
    # The earlier copy (0:2) is on the page before; the mark does not depend on it being loaded.
    assert _marks(tl(client, [a, b], limit=2, after=first["after_cursor"])) == {"1:1": {"col": 0, "seq": 2}, "0:3": None}
    assert _marks(tl(client, [a, b], limit=2, around_msg="1:2")) == {"0:3": None, "1:2": {"col": 0, "seq": 3}}


def test_search_across_chats_marks_duplicates(client, two):
    a, b = two
    data = client.get("/api/proceedings/C1/chats/timeline/search", {"sources": f"{a},{b}", "q": "edited"}).json()
    assert [(h["id"], h["duplicate_of"]) for h in data["hits"]] == [("0:3", None), ("1:2", {"col": 0, "seq": 3})]
    assert data["total"] == 2
    data = client.get("/api/proceedings/C1/chats/timeline/search", {"sources": f"{a},{b}", "q": "Final"}).json()
    assert [(h["id"], h["duplicate_of"]) for h in data["hits"]] == [("1:3", None)]


def test_single_chat_says_how_many_messages_are_also_elsewhere(client, two):
    a, b = two
    title_b = source_for(b).title
    assert client.get(chat_base(a)).json()["also_in"] == {"count": 2, "chats": [{"label": b, "title": title_b,
                                                                               "count": 2}]}
    c = _chat(client, S.TEAMS_TRANSCRIPT_LATER.replace("(2)", "(3)").replace("edited later", "edited again"),
              "Chat 3.html")
    also = client.get(chat_base(a)).json()["also_in"]
    assert also["count"] == 2 and [(x["label"], x["count"]) for x in also["chats"]] == [(b, 2), (c, 1)]  # changed text is a conflict
    hits = client.get("/api/proceedings/C1/chats/timeline/search", {"sources": f"{a},{c}", "q": "edited again"})
    (changed,) = hits.json()["hits"]
    assert changed["conflict"] and changed["duplicate_of"] is None
    assert client.get(chat_base(b)).json()["also_in"]["count"] == 3  # its new message is in the third file too


# ------------------------------------------------------------------ scope


def test_a_chat_the_proceeding_cannot_see_is_never_named_counted_or_used(client):
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.documents import numbering

    a = _chat(client, S.TEAMS_TRANSCRIPT, "Chat 1.html")
    # Advance C2's per-case counter past C1's labels so `hidden` has a label absent from C1.
    c2 = Proceeding.objects.get(code="C2")
    for _ in range(3):
        numbering.next_label("", proceeding=c2)
    hidden = _chat(client, S.TEAMS_TRANSCRIPT_LATER, "Chat 2.html", proceeding="C2")
    assert client.get(chat_base(hidden)).status_code == 404
    client.put(f"{chat_base(hidden, 'C2')}/people", {"name": "Alexandra Doe-Roy", "display_name": "Named in C2"},
               format="json")
    detail = client.get(chat_base(a))
    assert detail.json()["also_in"] == {"count": 0, "chats": []}
    assert hidden not in detail.content.decode() and "Named in C2" not in detail.content.decode()
    assert tl(client, [a, hidden]).status_code == 404
    assert set(_marks(tl(client, [a])).values()) == {None}
    for path in ("messages", "people"):
        body = client.get(f"{chat_base(a)}/{path}").content.decode()
        assert "Named in C2" not in body and hidden not in body
    assert "Named in C2" not in tl(client, [a]).content.decode()
    # From C2, where only the second file is visible, the first is equally unknown.
    assert client.get(chat_base(hidden, "C2")).json()["also_in"] == {"count": 0, "chats": []}
    # A visible copy is counted; the hidden one still is not.
    c = _chat(client, S.TEAMS_TRANSCRIPT_LATER.replace("(2)", "(3)"), "Chat 3.html")
    also = client.get(chat_base(a)).json()["also_in"]
    assert also["count"] == 2 and [x["label"] for x in also["chats"]] == [c]


# ------------------------------------------------------------------ other platforms


def test_whatsapp_and_sms_are_unaffected(client):
    one = _chat(client, CHAT_A, "WhatsApp Chat with Ana Park.txt")
    same = _chat(client, CHAT_A + "[14/10/2024, 09:30:00] Ben Ortiz: One more\n", "WhatsApp Chat with Ana Park 2.txt")
    sms = _chat(client, S.SMS_EXPORTER, "sms.txt")
    assert set(_marks(tl(client, [one, same, sms])).values()) == {None}
    hits = client.get("/api/proceedings/C1/chats/timeline/search", {"sources": f"{one},{same}", "q": "Budget"})
    assert [h["duplicate_of"] for h in hits.json()["hits"]] == [None] * 4
    for label in (one, sms):
        detail = client.get(chat_base(label)).json()
        assert detail["also_in"] == {"count": 0, "chats": []}
        assert {p["handle"] for p in detail["participants"]} == {""}
    # A name given in one WhatsApp chat stays in that chat: there is no account to recognise the sender by.
    client.put(f"{chat_base(one)}/people", {"name": "Ana Park", "display_name": "Ana P."}, format="json")
    assert ParticipantMapping.objects.get().handle == ""
    assert {m["name"] for m in client.get(f"{chat_base(one)}/messages").json()["messages"]} == {"Ana P.", "Ben Ortiz"}
    assert {m["name"] for m in client.get(f"{chat_base(same)}/messages").json()["messages"]} == {"Ana Park", "Ben Ortiz"}
    rows = client.get(f"{chat_base(same)}/people").json()["people"]
    assert {(p["shown"], p["inherited"], p["handle"]) for p in rows} == {("Ana Park", False, ""), ("Ben Ortiz", False, "")}
    # A Teams chat beside a WhatsApp chat marks nothing either.
    teams = _chat(client, S.TEAMS_TRANSCRIPT, "Chat 1.html")
    assert set(_marks(tl(client, [teams, one])).values()) == {None}

"""Names of the case's people found in chat text (P2, plan §10.3 stage 2): local matching, review, scope."""

import pytest

from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding, ProceedingParty

from ..models import ChatMention, ChatMentionDecision
from ..services.name_scan import compared
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
NB = " "
CHAT = (
    f"2024-10-13, 9:00{NB}a.m. - Alex Doe: Did you call Robin Park about the lease?\n"
    f"2024-10-13, 9:01{NB}a.m. - Sam Lee: robin   park said no. Robinson came by later.\n"
    f"2024-10-13, 9:02{NB}a.m. - Alex Doe: 서연씨가 어제 왔어요. 김서연 말고 서연 언니요\n"
    f"2024-10-13, 9:03{NB}a.m. - Sam Lee: Ask Jo or Mr. Kim\n"
)
BASE = "/api/proceedings/C1/chats/mentions"


def person(name, code="C1", short=""):
    party = Party.objects.create(name=name, kind=Party.Kind.PERSON, short_name=short)
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code=code), party=party,
                                   role=ProceedingParty.Role.WITNESS)
    return party


@pytest.fixture
def chat(client):
    result = upload(client, CHAT, timezone=VAN)
    process(source_for(result["label"]))
    return result["label"]


def scan(client, code="C1"):
    resp = client.post(f"/api/proceedings/{code}/chats/mentions/scan")
    assert resp.status_code == 200, resp.content
    return resp.json()


def groups(client, **params):
    return {(g["party"] or {}).get("name"): g for g in client.get(BASE, params).json()["groups"]}


def test_compared_takes_off_honorifics_and_titles():
    assert compared("서연씨") == "서연" and compared("김서연 선생님") == "김서연" and compared("님") == "님"
    assert compared("Mr. Robin  PARK") == "robin park" and compared("Dr Kim") == "kim"


def test_recorded_names_and_aliases_are_found(client, chat):
    robin = person("Robin Park")
    seoyeon = person("Kim Seoyeon")
    PartyIdentifier.objects.create(party=seoyeon, kind="alias", value="서연씨")
    PartyIdentifier.objects.create(party=person("Jo Bloggs"), kind="alias", value="Jo")  # too short: left out
    result = scan(client)
    assert result["new"] == 4 and result["chats"] == 1
    g = groups(client)
    rows = g["Robin Park"]["mentions"]
    assert [(r["seq"], r["raw_name"]) for r in rows] == [(1, "Robin Park"), (2, "robin   park")]  # not Robinson
    assert rows[0]["text"]["name"] == "Robin Park" and rows[0]["text"]["before"].endswith("call ")
    assert rows[0]["generation"] == 1
    assert rows[0]["sender"] == "Alex Doe" and rows[0]["status"] == "candidate"
    korean = g["Kim Seoyeon"]["mentions"]
    # 서연씨가 and 서연 언니 are found; 서연 inside 김서연 is not.
    assert [r["text"]["name"] for r in korean] == ["서연", "서연"] and all(r["seq"] == 3 for r in korean)
    assert g["Kim Seoyeon"]["counts"]["candidate"] == 2 and robin.id == g["Robin Park"]["party"]["id"]
    # Scanning again adds nothing.
    assert scan(client)["new"] == 0


def test_a_name_of_two_people_waits_for_a_choice(client, chat):
    a, b = person("Robin Park"), person("Robin Park (senior)")
    PartyIdentifier.objects.create(party=b, kind="alias", value="Robin Park")
    scan(client)
    unresolved = groups(client)[None]
    assert {r["raw_name"] for r in unresolved["mentions"]} == {"Robin Park", "robin   park"}
    ids = [r["id"] for r in unresolved["mentions"]]
    assert sorted(unresolved["mentions"][0]["possible"]) == sorted([a.id, b.id])
    resp = client.post(f"{BASE}/decide", {"ids": ids, "status": "confirmed"}, format="json")
    assert resp.status_code == 400 and "more than one person" in resp.json()["detail"]
    resp = client.post(f"{BASE}/decide", {"ids": ids, "status": "confirmed", "party": b.id}, format="json")
    assert resp.status_code == 200 and resp.json() == {"decided": 2}
    assert groups(client)["Robin Park (senior)"]["counts"]["confirmed"] == 2
    assert ChatMentionDecision.objects.filter(party=b, status="confirmed").count() == 2


def test_rejected_names_are_not_proposed_again(client, chat):
    person("Robin Park")
    scan(client)
    ids = list(ChatMention.objects.values_list("id", flat=True))
    client.post(f"{BASE}/decide", {"ids": ids, "status": "rejected"}, format="json")
    assert scan(client)["new"] == 0
    assert groups(client, status="candidate")["Robin Park"]["mentions"] == []
    assert groups(client)["Robin Park"]["counts"]["rejected"] == 2


def test_scope_other_cases_and_parties(client, chat):
    person("Robin Park", code="C2")  # a person of another case is not looked for here
    scan(client)
    assert not ChatMention.objects.filter(term="robin park").exists()
    other = person("Robin Park")
    scan(client)
    ids = list(ChatMention.objects.filter(term="robin park").values_list("id", flat=True))
    assert len(ids) == 2
    # C2 can't see the chat: nothing is listed there and its mentions can't be decided from there.
    assert client.get("/api/proceedings/C2/chats/mentions").json()["groups"] == []
    resp = client.post("/api/proceedings/C2/chats/mentions/decide", {"ids": ids, "status": "rejected"}, format="json")
    assert resp.status_code == 400
    elsewhere = Party.objects.create(name="Not in the case")
    resp = client.post(f"{BASE}/decide", {"ids": ids, "status": "confirmed", "party": elsewhere.id}, format="json")
    assert resp.status_code == 400 and other.id


def test_merging_two_records_moves_their_mentions(client, chat):
    from caseorg_core.cases import merge

    kept, dup = person("Robin Park"), person("R. Park (duplicate)")
    PartyIdentifier.objects.create(party=dup, kind="alias", value="Robin Park")  # the name fits both: no choice
    scan(client)
    ids = list(ChatMention.objects.values_list("id", flat=True))
    client.post(f"{BASE}/decide", {"ids": ids, "status": "confirmed", "party": dup.id}, format="json")
    out = merge.merge(merged=dup, kept=kept)
    assert "chats.ChatMention" in {r["model"] for r in out["moved"]}
    assert {"model": "chats.ChatMentionDecision", "what": "chat mention decision", "count": 2,
            "why": "a record that is never edited"} in out["left"]  # the decision log keeps what was decided
    assert set(ChatMention.objects.values_list("party_id", flat=True)) == {kept.id}
    assert groups(client)["Robin Park"]["counts"]["confirmed"] == 2

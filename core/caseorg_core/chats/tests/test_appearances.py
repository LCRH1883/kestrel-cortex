"""Where a person appears in the chats of each case (plan §10.4): senders, names in text, and scope."""

import pytest

from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding, ProceedingParty

from ..models import ChatMention
from . import samples as S
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_mentions import CHAT

pytestmark = pytest.mark.django_db


def person(name, *codes):
    party = Party.objects.create(name=name, kind=Party.Kind.PERSON)
    for code in codes or ("C1",):
        ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code=code), party=party,
                                       role=ProceedingParty.Role.WITNESS, side="neutral")
    return party


def chat(client, text=S.SMS_EXPORTER, name="sms.txt", proceeding="C1"):
    result = upload(client, text, name=name, proceeding=proceeding, timezone=VAN)
    process(source_for(result["label"]))
    return result["label"]


def cases(client, party):
    resp = client.get(f"/api/people/{party.id}/chat-appearances")
    assert resp.status_code == 200, resp.content
    return {c["code"]: c for c in resp.json()["cases"]}


def test_sender_with_a_verified_number_counts_for_that_person(client):
    label = chat(client)
    alex = person("Alexandra Doe")
    PartyIdentifier.objects.create(party=alex, kind="phone", value="(555) 010-0000", verified=False)
    assert cases(client, alex)["C1"]["chats"] == []  # an unverified number only suggests
    PartyIdentifier.objects.filter(party=alex).update(verified=True)
    c1 = cases(client, alex)["C1"]
    (row,) = c1["chats"]
    assert (row["label"], row["messages"], c1["messages"], c1["role"]) == (label, 2, 2, "Witness (non-party)")
    assert row["first_at"] < row["last_at"] and row["first_at"].startswith("2024-10-25")
    assert row["months"] == [{"month": "2024-10", "messages": 2}]
    assert [(s["name"], s["messages"], s["by"]) for s in row["senders"]] == [("Alex Doe", 2, "phone")]
    assert row["mentions"] == {"confirmed": 0, "candidate": 0}
    # A name of your own for that sender, without choosing a person, wins over the number.
    client.put(f"{chat_base(label)}/people", {"name": "Alex Doe", "phone": "+15550100000", "display_name": "AD"},
               format="json")
    assert cases(client, alex)["C1"]["chats"] == []


def test_sender_you_linked_to_the_person_counts(client):
    label = chat(client, S.WHATSAPP_ANDROID_CA, name="WhatsApp Chat with Sam Lee.txt")
    alex, sam = person("Alexandra Doe"), person("Samuel Lee")
    assert cases(client, alex)["C1"]["chats"] == []  # nothing links the sender "Alex Doe" to them yet
    resp = client.put(f"{chat_base(label)}/people", {"name": "Alex Doe", "phone": "", "party": alex.id}, format="json")
    assert resp.status_code == 200, resp.content
    (row,) = cases(client, alex)["C1"]["chats"]
    assert row["messages"] == 3 and row["senders"][0]["by"] == "mapping"
    assert cases(client, sam)["C1"]["chats"] == []
    assert client.get("/api/people/999999/chat-appearances").status_code == 404


def test_cases_that_cannot_see_the_chat_and_inbox_chats_are_never_counted(client):
    label = chat(client)
    inbox = chat(client, S.SMS_EXPORTER.replace("Last", "Another one"), name="later.txt", proceeding="")
    both = person("Alexandra Doe", "C1", "C2")
    PartyIdentifier.objects.create(party=both, kind="phone", value="+15550100000", verified=True)
    found = cases(client, both)
    assert [c["label"] for c in found["C1"]["chats"]] == [label]
    assert found["C2"]["chats"] == [] and found["C2"]["messages"] == 0  # the case is listed, with nothing in it
    assert inbox not in str(found)
    # A person of no case is in no case's list, whatever their number.
    nobody = Party.objects.create(name="No Case", kind="person")
    PartyIdentifier.objects.create(party=nobody, kind="phone", value="+15550100000", verified=True)
    assert cases(client, nobody) == {}


def test_names_in_text_are_counted_confirmed_and_to_review_apart(client):
    label = chat(client, CHAT, name="WhatsApp Chat with Sam Lee.txt")
    robin = person("Robin Park", "C1", "C2")
    assert client.post("/api/proceedings/C1/chats/mentions/scan").status_code == 200
    first, second = ChatMention.objects.filter(party=robin).order_by("seq")
    client.post("/api/proceedings/C1/chats/mentions/decide", {"ids": [first.id], "status": "confirmed"}, format="json")
    (row,) = cases(client, robin)["C1"]["chats"]
    assert row["mentions"] == {"confirmed": 1, "candidate": 1} and row["messages"] == 0 and row["senders"] == []
    client.post("/api/proceedings/C1/chats/mentions/decide", {"ids": [second.id], "status": "rejected"}, format="json")
    assert cases(client, robin)["C1"]["mentions"] == {"confirmed": 1, "candidate": 0}
    # A mention recorded for a case that cannot see the chat is not counted there.
    ChatMention.objects.create(proceeding=Proceeding.objects.get(code="C2"), source=source_for(label), seq=1,
                               raw_sha256="0" * 64, start=0, end=5, raw_name="Robin", term="robin", party=robin,
                               status="confirmed")
    assert cases(client, robin)["C2"]["chats"] == []
    # ?case=C1 returns only C1's appearances and omits other cases.
    scoped = client.get(f"/api/people/{robin.id}/chat-appearances", {"case": "C1"}).json()["cases"]
    assert [c["code"] for c in scoped] == ["C1"]

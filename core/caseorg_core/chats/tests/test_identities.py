"""Chat senders recognised as people of the case through their identifiers (P1, plan §10.3 stage 1)."""

import pytest

from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding, ProceedingParty

from . import samples as S
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def person(name, code="C1"):
    party = Party.objects.create(name=name, kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code=code), party=party,
                                   role=ProceedingParty.Role.WITNESS)
    return party


@pytest.fixture
def sms(client):
    result = upload(client, S.SMS_EXPORTER, name="sms.txt", timezone=VAN)
    process(source_for(result["label"]))
    return result["label"]


def rows(client, label, code="C1"):
    return {r["name"]: r for r in client.get(f"{chat_base(label, code)}/people").json()["people"]}


def test_verified_number_links_and_name_only_suggests(client, sms):
    alex = person("Alexandra Doe")
    PartyIdentifier.objects.create(party=alex, kind="phone", value="(555) 010-0000", verified=True)
    other = person("Alex Doe")  # same name as the sender, but nothing else
    r = rows(client, sms)["Alex Doe"]
    assert r["link"]["party"]["name"] == "Alexandra Doe" and r["link"]["by"] == "phone"
    assert r["shown"] == "Alexandra Doe"
    assert [s["party"]["id"] for s in r["suggested"]] == [other.id] and r["suggested"][0]["by"] == "name"
    # The link shows in the messages too.
    msgs = client.get(f"{chat_base(sms)}/messages").json()["messages"]
    assert {m["name"] for m in msgs if m["sender"] == "Alex Doe"} == {"Alexandra Doe"}
    # A name of your own wins over the link.
    client.put(f"{chat_base(sms)}/people", {"name": "Alex Doe", "phone": "+15550100000", "display_name": "AD"},
               format="json")
    assert rows(client, sms)["Alex Doe"]["shown"] == "AD"


def test_unverified_or_shared_numbers_only_suggest(client, sms):
    a, b = person("First"), person("Second")
    PartyIdentifier.objects.create(party=a, kind="phone", value="+1 555 010 0000", verified=False)
    r = rows(client, sms)["Alex Doe"]
    assert r["link"] is None and r["suggested"][0]["party"]["id"] == a.id
    PartyIdentifier.objects.filter(party=a).update(verified=True)
    PartyIdentifier.objects.create(party=b, kind="phone", value="5550100000", verified=True)
    r = rows(client, sms)["Alex Doe"]
    assert r["link"] is None and {s["party"]["id"] for s in r["suggested"]} == {a.id, b.id}  # two people: neither


def test_people_of_other_cases_and_the_owner_are_not_matched(client, sms):
    elsewhere = person("Alex Doe", code="C2")
    PartyIdentifier.objects.create(party=elsewhere, kind="phone", value="+15550100000", verified=True)
    me = person("Me")
    r = rows(client, sms)
    assert r["Alex Doe"]["link"] is None and r["Alex Doe"]["suggested"] == []
    assert all(s["party"]["id"] != me.id for s in r["Me"]["suggested"])


def test_identify_adds_verified_identifiers(client, sms):
    alex = person("Alexandra Doe")
    resp = client.post(f"{chat_base(sms)}/people/identify", {"name": "Alex Doe", "phone": "+15550100000",
                                                             "party": alex.id}, format="json")
    assert resp.status_code == 200, resp.content
    kinds = dict(PartyIdentifier.objects.filter(party=alex).values_list("kind", "value"))
    assert kinds == {"phone": "+15550100000", "chat_name": "Alex Doe"}
    assert all(PartyIdentifier.objects.filter(party=alex).values_list("verified", flat=True))
    row = {r["name"]: r for r in resp.json()["people"]}["Alex Doe"]
    assert row["link"]["party"]["id"] == alex.id and row["party"]["id"] == alex.id  # linked here too
    # Again: nothing doubled. A party of another case is refused.
    client.post(f"{chat_base(sms)}/people/identify", {"name": "Alex Doe", "phone": "+15550100000", "party": alex.id},
                format="json")
    assert PartyIdentifier.objects.filter(party=alex).count() == 2
    far = person("Far away", code="C2")
    bad = client.post(f"{chat_base(sms)}/people/identify", {"name": "Alex Doe", "phone": "+15550100000",
                                                            "party": far.id}, format="json")
    assert bad.status_code == 400


def test_a_confirmed_chat_name_is_linked_here_and_suggested_elsewhere(client):
    sam = person("Samuel Lee")
    first = upload(client, S.WHATSAPP_ANDROID_CA, timezone=VAN)["label"]
    process(source_for(first))
    second = upload(client, S.WHATSAPP_ANDROID_CA.replace("Running late", "Running very late"), name="w2.txt",
                    timezone=VAN)["label"]
    process(source_for(second))
    assert client.post(f"{chat_base(first)}/people/identify", {"name": "Sam Lee", "party": sam.id},
                       format="json").status_code == 200
    assert rows(client, first)["Sam Lee"]["shown"] == "Samuel Lee"
    there = rows(client, second)["Sam Lee"]
    assert there["link"] is None and there["shown"] == "Sam Lee"
    assert there["suggested"][0]["label"].startswith("same name, confirmed")

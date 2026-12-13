"""New names proposed by an AI (P2, plan §10.3 stage 3): checked against the messages, reviewed by name."""

import json

import pytest

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding

from ..models import ChatMention
from ..services import assist, name_ai
from .test_api import VAN, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_assist import answers, ask, local_ai  # noqa: F401  (fixtures)
from .test_mentions import CHAT, person

pytestmark = pytest.mark.django_db
BASE = "/api/proceedings/C1/chats/mentions"


@pytest.fixture
def chat(client):
    result = upload(client, CHAT, timezone=VAN)
    process(source_for(result["label"]))
    return result["label"]


def reply(*names):
    return json.dumps({"names": [{"name": n, "message": m, "note": note} for n, m, note in names]})


def new_groups(client):
    return {g["term"]: g for g in client.get(BASE).json()["groups"] if g["kind"] == "new"}


def test_names_are_checked_against_the_messages(client, chat, local_ai, answers,
                                                django_capture_on_commit_callbacks):
    person("Robin Park")
    answers.append(reply(("Robinson", 2, "a visitor"), ("Robin Park", 1, ""), ("Jamie Fox", 1, "made up"),
                         ("Mr. Kim", 4, "someone to ask"), ("Nobody", 99, "")))
    run = ask(client, chat, django_capture_on_commit_callbacks, kind="name_proposals")
    assert run["status"] == "done", run
    p = run["proposal"]
    assert [n["name"] for n in p["names"]] == ["Robinson", "Kim"] and p["added"] == 2
    assert p["already_recorded"] == 1  # Robin Park is recorded: found by the scan, not proposed
    assert any("Jamie Fox" in x for x in run["problems"]) and any("wasn't sent" in x for x in run["problems"])
    (system, prompt), = answers.prompts
    assert "Robin Park" in prompt and "#1 Alex Doe:" in prompt  # the messages; the case's people list is not sent
    assert run["masked_sample"] == prompt
    g = new_groups(client)
    assert set(g) == {"robinson", "kim"} and g["robinson"]["note"] == "a visitor"
    assert g["kim"]["name"] == "Kim" and g["kim"]["mentions"][0]["text"]["name"] == "Kim"


def test_the_next_question_continues_after_the_last(client, chat, local_ai, answers, monkeypatch,
                                                    django_capture_on_commit_callbacks):
    monkeypatch.setattr(name_ai, "MAX_CHARS", 120)
    answers.extend([reply(), reply()])
    first = ask(client, chat, django_capture_on_commit_callbacks, kind="name_proposals")
    second = ask(client, chat, django_capture_on_commit_callbacks, kind="name_proposals")
    assert first["proposal"]["from_seq"] == 1 and second["proposal"]["from_seq"] == first["proposal"]["to_seq"] + 1
    while True:
        answers.append(reply())
        r = client.post(f"/api/proceedings/C1/chats/{chat}/assist", {"kind": "name_proposals"}, format="json")
        if r.status_code != 202:
            break
        assist.execute(r.json()["run_id"])
    assert r.status_code == 400 and "already been read" in r.json()["detail"]


def test_a_new_name_becomes_a_person_an_alias_or_is_rejected(client, chat, local_ai, answers,
                                                            django_capture_on_commit_callbacks):
    answers.append(reply(("Robinson", 2, ""), ("Kim", 4, "")))
    ask(client, chat, django_capture_on_commit_callbacks, kind="name_proposals")
    # A person of the case, mentioned only.
    resp = client.post(f"{BASE}/name", {"term": "robinson", "action": "person"}, format="json")
    assert resp.status_code == 200, resp.content
    made = Party.objects.get(id=resp.json()["party"])
    assert made.name == "Robinson" and case_people.members(Proceeding.objects.get(code="C1"))[made.id]
    assert ChatMention.objects.get(term="robinson").status == "confirmed"
    # An alias of someone already in the case.
    seoyeon = person("Kim Seoyeon")
    resp = client.post(f"{BASE}/name", {"term": "kim", "action": "alias", "party": seoyeon.id}, format="json")
    assert resp.status_code == 200, resp.content
    assert PartyIdentifier.objects.filter(party=seoyeon, kind="alias", value="Kim", verified=True).exists()
    assert ChatMention.objects.get(term="kim").party_id == seoyeon.id
    assert new_groups(client) == {}


def test_rejected_names_are_not_proposed_again(client, chat, local_ai, answers, monkeypatch,
                                               django_capture_on_commit_callbacks):
    answers.append(reply(("Robinson", 2, "")))
    ask(client, chat, django_capture_on_commit_callbacks, kind="name_proposals")
    assert client.post(f"{BASE}/name", {"term": "robinson", "action": "reject"}, format="json").status_code == 200
    ChatMention.objects.filter(term="robinson").update(raw_sha256="0" * 64)  # as if found elsewhere first
    monkeypatch.setattr(name_ai, "_last_seq", lambda source: 0)  # read the same messages again
    answers.append(reply(("Robinson", 2, "")))
    run = ask(client, chat, django_capture_on_commit_callbacks, kind="name_proposals")
    assert run["proposal"]["added"] == 0 and run["proposal"]["already_rejected"] == 1


def test_without_a_way_to_add_people_the_person_action_is_refused(client, chat, local_ai, answers, monkeypatch,
                                                                  django_capture_on_commit_callbacks):
    answers.append(reply(("Robinson", 2, "")))
    ask(client, chat, django_capture_on_commit_callbacks, kind="name_proposals")
    monkeypatch.setattr(case_people, "_adder", [])
    resp = client.post(f"{BASE}/name", {"term": "robinson", "action": "person"}, format="json")
    assert resp.status_code == 400 and "can't be added" in resp.json()["detail"]
    assert not Party.objects.filter(name="Robinson").exists()  # nothing half-made

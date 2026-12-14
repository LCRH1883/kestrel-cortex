"""An exhibit copy's sources as links, and the warning when a source is tagged or marked after the copy was made:
in the lists, in the evidence view, and as a refusal by a binder for the court. Synthetic chats only."""

import pytest

from caseorg_core.chats.models import ChatMediaFile
from caseorg_core.chats.services import imports
from caseorg_core.chats.tests import media_samples as M
from caseorg_core.chats.tests.test_api import VAN, chat_base, client, process, source_for, user  # noqa: F401
from caseorg_core.chats.tests.test_translations import CHAT
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review import services as review

from .test_chat_exhibit import URL, make, media_chat, stored, text_chat  # noqa: F401  (media_chat is a fixture)

pytestmark = pytest.mark.django_db
SINCE = "Since this copy was made, "


def of(client, label, code="C1"):
    return client.get(f"/api/proceedings/{code}/chat-exhibits/of/{label}")


def mark(client, chat, a, b):
    resp = client.post(f"{chat_base(chat)}/marks", {"from_seq": a, "to_seq": b}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()["id"]


def shareable_edition(client, audience="shareable"):
    binder = client.post("/api/proceedings/C1/binders", {"title": f"Book {audience}", "audience": audience},
                         format="json").json()
    return f"/api/proceedings/C1/binder-editions/{binder['editions'][0]['id']}"


def leaf(label, n=1):
    return {"volume": 1, "tab": "1", "leaf_start": n, "label": label, "version": 1, "page_start": 1}


def test_a_copy_names_its_sources_and_a_chat_lists_its_copies(client):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    other = text_chat(client, "[13/10/2024, 10:00:30] Cy Moreau: Budget approved\n", "WhatsApp Chat - Cy.txt")
    made = make(client, label=chat, from_seq=2, to_seq=5)
    assert made.status_code == 201, made.content
    copy = made.json()
    assert copy["warnings"] == [] and copy["excerpt"] is None
    assert copy["made_from"] == [{"label": chat, "version": 1, "title": source_for(chat).title, "generation": 1,
                                  "current_generation": 1, "from_seq": 2, "to_seq": 5, "span": "messages 2–5"}]
    # The evidence view of the copy has its record; the chat's has the copies made from it, newest first.
    about = of(client, copy["label"]).json()
    assert about["copy"]["id"] == copy["id"] and about["copy"]["made_from"] == copy["made_from"]
    assert about["copies"] == []
    second = make(client, label=chat, from_seq=1, to_seq=1).json()
    about = of(client, chat).json()
    assert about["copy"] is None and [c["label"] for c in about["copies"]] == [second["label"], copy["label"]]
    assert about["copies"][1]["made_from"][0]["span"] == "messages 2–5"
    assert of(client, other).json() == {"label": other, "copy": None, "copies": []}
    # A chat read again: the copy still points at the reading it printed.
    source = source_for(chat)
    source.timezone = "Asia/Seoul"
    source.save(update_fields=["timezone"])
    imports.reparse(source)
    process(source)
    row = of(client, copy["label"]).json()["copy"]["made_from"][0]
    assert (row["generation"], row["current_generation"]) == (1, 2)
    # A copy of an excerpt says which; once the excerpt is deleted, the words kept with the copy remain.
    kept = client.post("/api/proceedings/C1/chats/excerpts", {
        "sources": [chat, other], "start": "2024-10-13T00:00:00Z", "end": "2024-10-15T00:00:00Z", "title": "Two days",
    }, format="json").json()
    third = make(client, excerpt=kept["id"]).json()
    assert [m["label"] for m in third["made_from"]] == [chat, other]
    assert third["excerpt"]["id"] == kept["id"] and third["excerpt"]["title"] == "Two days"
    assert client.delete(f"/api/proceedings/C1/chats/excerpts/{kept['id']}").status_code == 204
    gone = of(client, third["label"]).json()["copy"]["excerpt"]
    assert gone["id"] is None and "Two days" in gone["words"]
    assert [c["label"] for c in of(client, other).json()["copies"]] == [third["label"]]


def test_a_later_mark_inside_the_run_warns_and_one_outside_does_not(client):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()
    before = stored(copy["label"])
    outside = mark(client, chat, 7, 8)
    assert of(client, copy["label"]).json()["copy"]["warnings"] == []
    inside = mark(client, chat, 5, 6)
    warnings = of(client, copy["label"]).json()["copy"]["warnings"]
    assert [(w["code"], w["label"], w["seqs"]) for w in warnings] == [("message_marked", chat, [5])]
    assert warnings[0]["detail"] == f"{SINCE}message 5 of {chat} was marked not for court."
    mark(client, chat, 2, 3)
    detail = of(client, copy["label"]).json()["copy"]["warnings"][0]["detail"]
    assert detail == f"{SINCE}messages 2–3, 5 of {chat} were marked not for court."
    # The same warning in the list of copies and in the chat's evidence view; the copy itself is untouched.
    assert client.get(URL, {"label": chat}).json()["exhibits"][0]["warnings"][0]["detail"] == detail
    assert of(client, chat).json()["copies"][0]["warnings"][0]["seqs"] == [2, 3, 5]
    assert stored(copy["label"]) == before
    # Nothing is stored: taking the marks off takes the warning off.
    for mark_id in (inside, outside):
        assert client.delete(f"{chat_base(chat)}/marks/{mark_id}").status_code in (200, 204)
    assert of(client, copy["label"]).json()["copy"]["warnings"][0]["seqs"] == [2, 3]


def test_a_later_tag_on_the_chat_or_on_a_printed_file_warns(client, media_chat, user):  # noqa: F811
    source = source_for(media_chat)
    photo = ChatMediaFile.objects.get(source=source, name=M.PHOTO)
    assert client.post(f"{chat_base(media_chat)}/media/add", {"ids": [photo.id]}, format="json").status_code == 200
    photo.refresh_from_db()
    with_photo = make(client, label=media_chat, from_seq=1, to_seq=4).json()
    without = make(client, label=media_chat, from_seq=3, to_seq=4).json()
    review.record_assessment(item=photo.added_item, user=user, state="asserted", grounds=["litigation"])
    warnings = of(client, with_photo["label"]).json()["copy"]["warnings"]
    assert [(w["code"], w["label"]) for w in warnings] == [("privilege_asserted", photo.added_item.label)]
    assert warnings[0]["detail"] == (f"{SINCE}{photo.added_item.label} (the file {M.PHOTO}, added from {media_chat}) "
                                     "was tagged not for court: it is marked privileged.")
    assert of(client, without["label"]).json()["copy"]["warnings"] == []
    review.record_assessment(item=source.version.evidence_item, user=user, state="potential", grounds=["litigation"])
    for copy in (with_photo, without):
        first = of(client, copy["label"]).json()["copy"]["warnings"][0]
        assert (first["code"], first["label"]) == ("privilege_potential", media_chat)
        assert first["detail"].startswith(f"{SINCE}{media_chat} (the chat) was tagged not for court: it is flagged")
    assert len(of(client, with_photo["label"]).json()["copy"]["warnings"]) == 2


def test_a_binder_for_the_court_refuses_the_copy_with_the_reasons(client):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()
    clean = make(client, label=chat, from_seq=7, to_seq=8).json()
    court, own = shareable_edition(client), shareable_edition(client, "private")
    assert client.post(f"{court}/leaves", leaf(copy["label"]), format="json").status_code == 201
    UseGrant.objects.filter(acquisition__evidence_item__label__in=[copy["label"], clean["label"]]).update(
        audience="shareable")
    mark(client, chat, 4, 4)
    reason = f"{SINCE}message 4 of {chat} was marked not for court."
    # Placed before the mark: the leaf map flags it and the edition can't be frozen.
    row = client.get(court).json()["leaves"][0]
    assert reason in row["sharing_problem"] and "exhibit copy of chat messages" in row["sharing_problem"]
    frozen = client.post(f"{court}/freeze")
    assert frozen.status_code == 400 and reason in str(frozen.json())
    # Placing it now is refused with the same reason; so is naming it a court exhibit. A copy without the marked
    # message, and a private binder, are not affected.
    refused = client.post(f"{court}/leaves", leaf(copy["label"], 2), format="json")
    assert refused.status_code == 400 and reason in refused.json()["detail"]
    assert "can't be used in court" in refused.json()["detail"]
    named = client.post("/api/proceedings/C1/exhibits", {"evidence_label": copy["label"], "designation": "A",
                                                          "hearing": "Trial"}, format="json")
    assert named.status_code == 400 and reason in named.json()["detail"]
    assert client.post(f"{court}/leaves", leaf(clean["label"], 3), format="json").status_code == 201
    assert client.post(f"{own}/leaves", leaf(copy["label"]), format="json").status_code == 201
    assert client.post(f"{own}/freeze").status_code == 200


def test_another_case_and_a_signed_out_reader_learn_nothing(client):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()
    mark(client, chat, 2, 2)
    for label in (chat, copy["label"], "EV-9999"):
        assert of(client, label, "C2").status_code == 404
    assert client.get("/api/proceedings/C2/chat-exhibits").json()["exhibits"] == []
    # The copy used in a case that can't see the chat: the chat is counted, not named, and the reason names nothing.
    item = EvidenceItem.objects.get(label=copy["label"])
    for grant in UseGrant.objects.filter(acquisition__evidence_item=item):
        UseGrant.objects.create(acquisition=grant.acquisition, proceeding=_c2(), purpose=grant.purpose,
                                audience=grant.audience, status=grant.status)
    seen = of(client, copy["label"], "C2")
    assert seen.status_code == 200, seen.content
    body = seen.json()
    assert body["copy"]["made_from"] == [{"label": None, "span": "messages 2–5"}] and body["copies"] == []
    assert [(w["code"], w["label"]) for w in body["copy"]["warnings"]] == [("source_changed", None)]
    assert chat not in str(body["copy"]["warnings"]) and chat not in str(body["copy"]["made_from"])
    client.logout()
    assert of(client, copy["label"]).status_code in (401, 403)


def _c2():
    from caseorg_core.cases.models import Proceeding

    return Proceeding.objects.get(code="C2")


def test_message_links_match_the_exact_reading_and_visible_copy(client):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()
    base = "/api/proceedings/C1/record-links?source="
    path = f"{base}chat:{chat}&version=1&generation="
    assert client.get(path + "1").json() == [
        {"label": copy["label"], "title": copy["title"], "ranges": [[2, 5]]}]
    assert client.get(path + "2").json() == []
    links = client.get(base + "evidence:" + copy["label"]).json()["links"]
    assert any(row["url"] == f"/c/C1/chats/{chat}?v=1&msg=2&gen=1" for row in links)
    UseGrant.objects.filter(acquisition__evidence_item__label=copy["label"]).update(status=UseGrant.Status.REVOKED)
    assert client.get(path + "1").json() == []


def test_person_links_only_printed_messages_from_that_sender(client):
    from caseorg_core.cases.models import Party, Proceeding, ProceedingParty

    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    party = Party.objects.create(name="Linked sender", kind="person")
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code="C1"), party=party,
                                   role="defendant", side="opposing")
    assert client.put(chat_base(chat) + "/people", {"name": "Alex Doe", "party": party.id}, format="json").status_code == 200
    first = make(client, label=chat, from_seq=1, to_seq=1).json()["label"]
    second = make(client, label=chat, from_seq=2, to_seq=2).json()["label"]

    def urls(key):
        response = client.get("/api/proceedings/C1/record-links?source=" + key)
        return {d["url"] for d in response.json()["links"]}

    person = f"/c/C1/people?person={party.pk}"
    assert person in urls("evidence:" + second)
    assert person not in urls("evidence:" + first)
    destinations = urls(f"person:{party.pk}")
    assert "/c/C1/evidence/" + second in destinations
    assert "/c/C1/evidence/" + first not in destinations

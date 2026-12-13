"""Exhibit copies whose sources changed later in other ways than a tag or a mark (restricted, sealed, taken out of the
case), the "Source changed" flag in the evidence list, and the paged list of copies. Synthetic chats only."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatMediaFile
from caseorg_core.chats.tests import media_samples as M
from caseorg_core.chats.tests.test_api import VAN, chat_base, client, source_for, user  # noqa: F401
from caseorg_core.chats.tests.test_translations import CHAT
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction

from . import chat_exhibit_links as links
from .test_chat_exhibit import URL, make, media_chat, text_chat  # noqa: F401  (media_chat is a fixture)
from .test_chat_exhibit_links import leaf, mark, of, shareable_edition

pytestmark = pytest.mark.django_db
SINCE = "Since this copy was made, "
EVIDENCE = "/api/proceedings/{}/evidence"


def item(label) -> EvidenceItem:
    return EvidenceItem.objects.get(label=label)


def restrict(label, user, category="personal_sensitive") -> Restriction:  # noqa: F811
    return Restriction.objects.create(item=item(label), category=category, created_by=user)


def lift(restriction: Restriction) -> None:
    Restriction.objects.filter(id=restriction.id).update(active=False, lifted_at=timezone.now())


def grants(label, code="C1"):
    return UseGrant.objects.filter(acquisition__evidence_item__label=label, proceeding__code=code)


def warnings(client, label, code="C1"):
    return of(client, label, code).json()["copy"]["warnings"]


def flags(client, label, code="C1") -> list[str]:
    rows = {r["label"]: r for r in client.get(EVIDENCE.format(code)).json()}
    return [f["code"] for f in rows[label]["flags"]]


def use_in(label, code="C2") -> None:
    for grant in grants(label):
        UseGrant.objects.create(acquisition=grant.acquisition, proceeding=Proceeding.objects.get(code=code),
                                purpose=grant.purpose, audience=grant.audience, status=grant.status)


def test_a_chat_restricted_sealed_or_taken_out_of_the_case_later_warns(client, user):  # noqa: F811
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()["label"]
    assert warnings(client, copy) == [] and flags(client, copy) == []

    held = restrict(chat, user)
    assert warnings(client, copy) == [{"code": "restricted", "label": chat, "detail":
                                       f"{SINCE}{chat} (the chat) was put under a restriction on its use."}]
    lift(held)
    assert warnings(client, copy) == []  # nothing is stored: lifting it removes the warning

    # Sealed: the chat is hidden from case work, so the copy names it (its label is printed in the copy) and
    # reads nothing inside it, even a marked message.
    mark_id = mark(client, chat, 3, 3)
    sealed = restrict(chat, user, "sealed")
    found = of(client, copy).json()["copy"]
    assert found["warnings"] == [{"code": "sealed", "label": chat, "detail": f"{SINCE}{chat} (the chat) was sealed."}]
    assert found["made_from"] == [{"label": None, "span": "messages 2–5"}]
    lift(sealed)
    assert [w["code"] for w in warnings(client, copy)] == ["message_marked"]
    assert client.delete(f"{chat_base(chat)}/marks/{mark_id}").status_code in (200, 204)

    grants(chat).update(status=UseGrant.Status.REVOKED, reviewed_at=timezone.now())
    assert warnings(client, copy) == [{"code": "no_grant", "label": chat, "detail":
                                       f"{SINCE}{chat} (the chat) was taken out of this case."}]
    assert flags(client, copy) == ["source_changed"]
    grants(chat).update(status=UseGrant.Status.APPROVED)
    assert warnings(client, copy) == [] and flags(client, copy) == []


def test_a_printed_file_restricted_sealed_or_taken_out_later_warns(client, media_chat, user):  # noqa: F811
    photo = ChatMediaFile.objects.get(source=source_for(media_chat), name=M.PHOTO)
    assert client.post(f"{chat_base(media_chat)}/media/add", {"ids": [photo.id]}, format="json").status_code == 200
    photo.refresh_from_db()
    own = photo.added_item.label
    with_photo = make(client, label=media_chat, from_seq=1, to_seq=4).json()["label"]
    without = make(client, label=media_chat, from_seq=3, to_seq=4).json()["label"]
    what = f"{own} (the file {M.PHOTO}, added from {media_chat})"

    held = restrict(own, user, "discovery_use_restricted")
    assert warnings(client, with_photo) == [{"code": "restricted", "label": own, "detail":
                                             f"{SINCE}{what} was put under a restriction on its use."}]
    assert warnings(client, without) == []
    # Making the copy now is refused for the same reason, so "since this copy was made" is true.
    refused = make(client, label=media_chat, from_seq=1, to_seq=4)
    assert refused.status_code == 400 and [r["code"] for r in refused.json()["refused"]] == ["restricted"]
    assert make(client, label=media_chat, from_seq=3, to_seq=4).status_code == 201
    lift(held)

    sealed = restrict(own, user, "sealed")
    assert warnings(client, with_photo) == [{"code": "sealed", "label": own, "detail": f"{SINCE}{what} was sealed."}]
    assert make(client, label=media_chat, from_seq=1, to_seq=4).status_code == 400
    lift(sealed)
    assert warnings(client, with_photo) == []

    # The file's use in this case is withdrawn: the copy printed it as an item of the case. A copy made after that
    # prints it as part of the chat only, and has nothing to warn about.
    grants(own).update(status=UseGrant.Status.REVOKED, reviewed_at=timezone.now())
    assert warnings(client, with_photo) == [{"code": "no_grant", "label": own, "detail":
                                             f"{SINCE}{what} was taken out of this case."}]
    assert warnings(client, without) == []
    later = make(client, label=media_chat, from_seq=1, to_seq=4)
    assert later.status_code == 201 and later.json()["warnings"] == []


def test_a_binder_for_the_court_refuses_a_copy_of_a_chat_restricted_later(client, user):  # noqa: F811
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()["label"]
    court, own = shareable_edition(client), shareable_edition(client, "private")
    assert client.post(f"{court}/leaves", leaf(copy), format="json").status_code == 201
    grants(copy).update(audience="shareable")
    held = restrict(chat, user)
    reason = f"{SINCE}{chat} (the chat) was put under a restriction on its use."
    row = client.get(court).json()["leaves"][0]
    assert reason in row["sharing_problem"]
    frozen = client.post(f"{court}/freeze")
    assert frozen.status_code == 400 and reason in str(frozen.json())
    refused = client.post(f"{court}/leaves", leaf(copy, 2), format="json")
    assert refused.status_code == 400 and reason in refused.json()["detail"]
    assert refused.json()["detail"].endswith("use a private binder, or undo the change first.")
    named = client.post("/api/proceedings/C1/exhibits", {"evidence_label": copy, "designation": "A",
                                                          "hearing": "Trial"}, format="json")
    assert named.status_code == 400 and reason in named.json()["detail"]
    assert client.post(f"{own}/leaves", leaf(copy), format="json").status_code == 201
    # Sealing refuses it the same way; lifting everything lets the edition be frozen.
    lift(held)
    sealed = restrict(chat, user, "sealed")
    assert f"{SINCE}{chat} (the chat) was sealed." in client.post(f"{court}/freeze").json().__str__()
    lift(sealed)
    assert client.post(f"{court}/freeze").status_code == 200


def test_a_linked_case_that_cannot_see_the_chat_is_told_a_source_changed(client, user):  # noqa: F811
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    copy = make(client, label=chat, from_seq=2, to_seq=5).json()["label"]
    use_in(copy)
    assert warnings(client, copy, "C2") == [] and flags(client, copy, "C2") == []
    for change in (lambda: restrict(chat, user), lambda: restrict(chat, user, "sealed")):
        held = change()
        found = warnings(client, copy, "C2")
        assert found == [{"code": "source_changed", "label": None, "detail":
                          f"{SINCE}a source of this copy changed; it is in a case you can't see."}]
        assert chat not in str(found) and flags(client, copy, "C2") == ["source_changed"]
        lift(held)
    assert warnings(client, copy, "C2") == []


def test_the_evidence_list_flags_a_copy_whose_source_changed_and_filters_on_it(client):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    changed = make(client, label=chat, from_seq=2, to_seq=5).json()["label"]
    clean = make(client, label=chat, from_seq=7, to_seq=8).json()["label"]
    url = EVIDENCE.format("C1")
    everything = {r["label"] for r in client.get(url).json()}
    assert client.get(url, {"flag": "source_changed"}).json() == []
    mark(client, chat, 4, 4)
    rows = {r["label"]: r for r in client.get(url).json()}
    assert rows[changed]["flags"] == [{"code": "source_changed",
                                       "label": "Source changed since this exhibit copy was made"}]
    assert rows[clean]["flags"] == [] and rows[chat]["flags"] == []
    assert [r["label"] for r in client.get(url, {"flag": "source_changed"}).json()] == [changed]
    assert changed in {r["label"] for r in client.get(url, {"flag": "any"}).json()}
    assert {r["label"] for r in client.get(url, {"flag": "none"}).json()} == everything - {changed}
    assert client.get(f"{url}/{changed}").json()["flags"] == rows[changed]["flags"]
    assert client.get(f"{url}/{clean}").json()["flags"] == []
    # Another case sees neither the copy nor a flag.
    assert client.get(EVIDENCE.format("C2"), {"flag": "source_changed"}).json() == []


def test_the_flag_is_worked_out_per_source_chat_not_per_copy(client):
    chat = text_chat(client, CHAT, timezone=VAN, self_name="Sam Lee")
    proceeding = Proceeding.objects.get(code="C1")
    mark(client, chat, 4, 4)

    def cost() -> int:
        items = list(EvidenceItem.objects.all())
        with CaptureQueriesContext(connection) as queries:
            found = links.item_flags(proceeding, items)
        assert len(found) == len([e for e in items if e.title.startswith("Exhibit copy")])
        return len(queries)

    for _ in range(2):
        make(client, label=chat, from_seq=2, to_seq=5)
    two = cost()
    for _ in range(4):
        make(client, label=chat, from_seq=3, to_seq=6)
    assert cost() == two  # six copies of the same reading cost what two did
    # An evidence list with no copies in it asks one question.
    with CaptureQueriesContext(connection) as queries:
        assert links.item_flags(proceeding, [item(chat)]) == {}
    assert len(queries) <= 2


def test_the_list_of_copies_comes_in_pages_with_what_each_printed(client, media_chat):  # noqa: F811
    labels = [make(client, label=media_chat, from_seq=n, to_seq=4).json()["label"] for n in (1, 2, 3)]
    whole = client.get(URL).json()
    assert whole["count"] == 3 and (whole["page"], whole["page_size"]) == (1, 200)
    assert [e["label"] for e in whole["exhibits"]] == labels[::-1]  # newest first
    first = client.get(URL, {"page": 1, "page_size": 2}).json()
    second = client.get(URL, {"page": 2, "page_size": 2}).json()
    assert (first["count"], first["page"], first["page_size"]) == (3, 1, 2)
    assert [e["label"] for e in first["exhibits"]] == labels[:0:-1]
    assert [e["label"] for e in second["exhibits"]] == labels[:1] and second["count"] == 3
    assert client.get(URL, {"page": 3, "page_size": 2}).json()["exhibits"] == []
    assert client.get(URL, {"page": "x", "page_size": 5000}).json()["page_size"] == 200
    row = second["exhibits"][0]
    assert row["pages"] >= 1 and row["translations"] is False and row["transcripts"] == 0 and row["files"] >= 1
    assert row["created_by"] == "tester" and row["warnings"] == []
    assert row["made_from"][0]["label"] == media_chat and row["made_from"][0]["span"] == "messages 1–4"
    # The filters still work with pages, and another case has no copies.
    assert client.get(URL, {"label": media_chat, "page_size": 1}).json()["count"] == 3
    assert client.get("/api/proceedings/C2/chat-exhibits").json() == {"exhibits": [], "count": 0, "page": 1,
                                                                    "page_size": 200}

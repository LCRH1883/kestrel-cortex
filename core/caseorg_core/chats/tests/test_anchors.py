"""Citing chat messages: whole-message anchors, notes on them, and the annotations list, with scope."""

import pytest
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatMessage
from caseorg_core.chats.services import anchors as chat_anchors
from caseorg_core.citations import services as citations
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import grant
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review.models import PrivilegeAssessment, Restriction

from . import samples as S
from .test_api import android, chat_base, client, process, source_for, upload, user  # noqa: F401

pytestmark = pytest.mark.django_db


def anchor(client, label, code="C1", params=None, **body):
    url = f"{chat_base(label, code)}/anchor"
    if params:
        url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
    return client.post(url, body, format="json")


def annotations(client, label, code="C1", **params):
    return client.get(f"{chat_base(label, code)}/annotations", params)


def note(client, label, anchor_id, body="Check this", code="C1", category="note"):
    resp = client.post(f"/api/proceedings/{code}/evidence/{label}/versions/1/comments",
                       {"anchor_id": anchor_id, "body": body, "category": category}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


def share_with(label: str, code: str):
    source = source_for(label)
    item = source.version.evidence_item
    grant(item.created_by, Proceeding.objects.get(code=code), item, source.version.blob)


# ------------------------------------------------------------------ anchors over messages


def test_anchor_covers_whole_messages_and_is_reused(client, android):
    label = android["label"]
    run = source_for(label).current_run
    msgs = {m.seq: m for m in ChatMessage.objects.filter(run=run).select_related("block")}

    resp = anchor(client, label, from_seq=2, to_seq=4)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert (body["from_seq"], body["to_seq"]) == (2, 4)
    assert body["kind"] == "text" and body["page_start"] is None and body["page_end"] is None
    assert [s["block_key"] for s in body["segments"]] == ["m2", "m3", "m4"]
    assert body["locator_label"] == "messages 2–4"
    for seg, seq in zip(body["segments"], (2, 3, 4), strict=True):
        text = msgs[seq].block.text
        assert seg["block_id"] == msgs[seq].block_id and seg["page"] is None and seg["rects"] == []
        assert text[seg["start"]:seg["end"]] == text.strip()
    assert body["quote"] == "\n".join(msgs[s].block.text.strip() for s in (2, 3, 4))
    assert body["run"]["generation"] == 1
    assert body["alignment"] == {"status": "resolved", "reason": ""}
    assert body["locator"]["kind"] == "section" and body["locator"]["block_keys"] == ["m2", "m3", "m4"]
    assert body["locator"]["lines"] == [msgs[2].line_start, msgs[4].line_end]

    again = anchor(client, label, from_seq=2, to_seq=4)
    assert again.status_code == 200 and again.json()["id"] == body["id"]
    single = anchor(client, label, from_seq=3, to_seq=3)
    assert single.status_code == 201 and single.json()["id"] != body["id"]
    assert Anchor.objects.filter(version=source_for(label).version).count() == 2


def test_anchor_rejects_bad_ranges(client, android):
    label = android["label"]
    assert anchor(client, label, from_seq=4, to_seq=2).status_code == 400
    assert anchor(client, label, from_seq=1, to_seq=501).status_code == 400
    assert anchor(client, label, from_seq=7, to_seq=9).status_code == 404  # seq 9 does not exist
    assert anchor(client, label, from_seq=2, to_seq=3, gen=9).status_code == 404
    assert anchor(client, label, from_seq=0, to_seq=3).status_code == 400
    assert not Anchor.objects.filter(version=source_for(label).version).exists()


def test_messages_without_text_are_skipped(client, android):
    label = android["label"]
    run = source_for(label).current_run
    SourceBlock.objects.filter(run=run, block_key="m3").update(text="  ")
    body = anchor(client, label, from_seq=2, to_seq=4).json()
    assert [s["block_key"] for s in body["segments"]] == ["m2", "m4"]
    SourceBlock.objects.filter(run=run, block_key__in=["m2", "m4"]).update(text="")
    assert anchor(client, label, from_seq=2, to_seq=4).status_code == 400


def test_anchor_pins_an_older_parse(client, android):
    label = android["label"]
    source = source_for(label)
    old_run = source.current_run
    client.patch(f"{chat_base(label)}/settings", {"timezone": "Asia/Seoul"}, format="json")
    new_run = process(source)
    old = anchor(client, label, from_seq=2, to_seq=2, gen=1).json()
    new = anchor(client, label, from_seq=2, to_seq=2).json()
    assert old["run"]["id"] == old_run.id and new["run"]["id"] == new_run.id and old["id"] != new["id"]
    assert old["alignment"]["status"] == "resolved"
    assert [a["anchor_id"] for a in annotations(client, label, gen=1).json()] == []
    note(client, label, old["id"])
    assert [a["anchor_id"] for a in annotations(client, label, gen=1).json()] == [old["id"]]
    assert annotations(client, label).json() == []
    assert annotations(client, label, gen=9).status_code == 404


def test_generic_anchor_endpoint_accepts_chat_blocks(client, android):
    """The reader's own contract: block + offsets (utf16 for a JS selection) on a chat block."""
    label = android["label"]
    resp = client.post("/api/proceedings/C1/anchors",
                       {"label": label, "version": 1, "block": "m8", "start": 0, "end": 2, "units": "utf16"},
                       format="json")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["quote"] == "오늘" and body["segments"][0]["page"] is None
    assert body["locator_label"] == "message 8"


def test_service_caps_segments_only_for_callers_that_ask(android):
    version = source_for(android["label"]).version
    segs = [citations.Segment(block=f"m{i}", start=0, end=1) for i in range(1, 9)]
    with pytest.raises(citations.AnchorError):
        citations.create_text_anchor(version=version, segments=segs, user=version.created_by, max_segments=5)
    other = source_for(android["label"]).current_run
    other.version_id = other.version_id + 10_000  # a run of some other version is refused
    with pytest.raises(citations.AnchorError):
        citations.create_text_anchor(version=version, segments=segs[:1], user=version.created_by, run=other)
    assert chat_anchors.MAX_MESSAGES == 500


# ------------------------------------------------------------------ notes and annotations


def test_notes_through_comments_endpoint_show_in_annotations(client, android):
    label = android["label"]
    later = anchor(client, label, from_seq=5, to_seq=6).json()
    first = anchor(client, label, from_seq=2, to_seq=3).json()
    bare = anchor(client, label, from_seq=8, to_seq=8).json()
    c1 = note(client, label, later["id"], body="Edited after the fact", category="issue")
    c2 = note(client, label, first["id"], body="Ask about the photo", category="question")
    assert c2["anchor"]["segments"][0]["block_key"] == "m2"

    listed = annotations(client, label).json()
    assert [(a["anchor_id"], a["from_seq"], a["to_seq"]) for a in listed] == [(first["id"], 2, 3), (later["id"], 5, 6)]
    assert listed[0]["quote"] == first["quote"]
    (comment,) = listed[1]["comments"]
    assert comment["id"] == c1["id"] and comment["category"] == "issue" and comment["body"] == "Edited after the fact"
    assert comment["resolved"] is False and comment["created_by"] == "tester" and comment["created_at"]
    assert "evidence_use_count" not in listed[0]

    # Anchors the client names (e.g. its evidence uses) are listed even without a note.
    with_bare = annotations(client, label, anchors=f"{bare['id']},{first['id']}").json()
    assert [a["anchor_id"] for a in with_bare] == [first["id"], later["id"], bare["id"]]
    assert with_bare[2]["comments"] == []
    assert annotations(client, label, anchors="1,x").status_code == 400


def test_annotations_never_show_other_proceedings_notes(client, android, user):
    label = android["label"]
    share_with(label, "C2")
    shared = anchor(client, label, from_seq=2, to_seq=2).json()
    only_c2 = anchor(client, label, code="C2", from_seq=4, to_seq=4).json()
    note(client, label, shared["id"], body="C1 note")
    note(client, label, shared["id"], body="C2 note", code="C2")
    note(client, label, only_c2["id"], body="C2 only", code="C2")

    c1 = annotations(client, label).json()
    assert [a["anchor_id"] for a in c1] == [shared["id"]]
    assert [c["body"] for c in c1[0]["comments"]] == ["C1 note"]
    c2 = annotations(client, label, code="C2").json()
    assert [a["anchor_id"] for a in c2] == [shared["id"], only_c2["id"]]
    assert [c["body"] for c in c2[0]["comments"]] == ["C2 note"]


def test_events_made_from_messages_show_in_annotations_of_that_case_only(client, android):
    label = android["label"]
    share_with(label, "C2")
    a = anchor(client, label, from_seq=3, to_seq=4).json()
    body = {"description": "Agreed to meet at the site", "precision": "day", "date_start": "2026-03-03",
            "source": {"anchor_id": a["id"], "source_text": "Android SMS, messages 3–4", "wording": a["quote"]}}
    resp = client.post("/api/proceedings/C1/events", body, format="json")
    assert resp.status_code == 201, resp.content
    event_id = resp.json()["id"]

    (listed,) = annotations(client, label).json()
    assert (listed["anchor_id"], listed["from_seq"], listed["to_seq"], listed["comments"]) == (a["id"], 3, 4, [])
    assert listed["events"] == [{"id": event_id, "description": "Agreed to meet at the site", "date_label": resp.json()["date_label"]}]
    chron = client.get("/api/proceedings/C1/chronology").json()["events"]
    (account,) = next(e for e in chron if e["id"] == event_id)["accounts"]
    assert account["source"]["where"] == "messages 3–4"
    # The event belongs to C1's chronology; C2 can see the chat but not C1's event.
    assert annotations(client, label, code="C2").json() == []


def test_event_backlinks_follow_evidence_use_visibility(client, android, user):
    label = android["label"]
    source = source_for(label)
    share_with(label, "C2")
    copy = grant(user, Proceeding.objects.get(code="C1"), source.version.evidence_item, source.version.blob)
    shared_passage = anchor(client, label, from_seq=2, to_seq=2).json()
    private_passage = anchor(client, label, from_seq=3, to_seq=4).json()

    def create_use(passage, text):
        prop = client.post("/api/proceedings/C1/analysis/propositions", {"text": text}, format="json")
        assert prop.status_code == 201, prop.content
        use = client.post("/api/proceedings/C1/evidence-uses", {
            "proposition": prop.json()["local_id"], "anchor_id": passage["id"],
            "direction": "context", "acquisition_id": copy.pk,
        }, format="json")
        assert use.status_code == 201, use.content
        return use.json()["id"]

    shared_use = create_use(shared_passage, "The time was discussed.")
    private_use = create_use(private_passage, "The venue was discussed.")
    event = client.post("/api/proceedings/C1/events", {
        "description": "Meeting discussed", "precision": "unknown",
    }, format="json")
    assert event.status_code == 201, event.content
    event_id = event.json()["id"]
    event_url = f"/api/proceedings/C1/events/{event_id}"
    for body in (
        {"use_id": shared_use},
        {"use_id": private_use, "this_case_only": True},
        {"anchor_id": private_passage["id"], "this_case_only": True},
    ):
        account = client.post(f"{event_url}/accounts", body, format="json")
        assert account.status_code == 201, account.content

    def backlinks(code="C1", **params):
        response = annotations(client, label, code=code, **params)
        assert response.status_code == 200, response.content
        return {row["anchor_id"]: [event["id"] for event in row["events"]] for row in response.json()}

    # Direct and use-backed accounts on one passage produce a single backlink.
    assert backlinks() == {shared_passage["id"]: [event_id], private_passage["id"]: [event_id]}
    assert backlinks("C2") == {}
    shared = client.post(f"{event_url}/share", {"to": "C2"}, format="json")
    assert shared.status_code == 201, shared.content
    assert backlinks("C2", anchors=str(private_passage["id"])) == {
        shared_passage["id"]: [event_id], private_passage["id"]: [],
    }

    # The original copy is still visible in C1. Revoking the specific copy used by the account
    # removes its backlink even if the passage is explicitly requested.
    copy.grants.filter(proceeding__code="C1").update(status=UseGrant.Status.REVOKED)
    assert backlinks() == {private_passage["id"]: [event_id]}
    assert backlinks(anchors=str(shared_passage["id"])) == {
        shared_passage["id"]: [], private_passage["id"]: [event_id],
    }


def test_passage_tags_belong_to_one_case(client, android):
    from caseorg_core.citations.models import AnchorTag
    from caseorg_core.review.models import Tag

    label = android["label"]
    share_with(label, "C2")
    a = anchor(client, label, from_seq=2, to_seq=2).json()
    url = f"/api/proceedings/C1/anchors/{a['id']}/tags"
    made = client.post(url, {"name": "Threat"}, format="json")
    assert made.status_code == 201, made.content
    again = client.post(url, {"tag": made.json()["tag_id"]}, format="json")
    assert again.status_code == 200 and again.json()["id"] == made.json()["id"]
    assert client.post(url, {}, format="json").status_code == 400

    (listed,) = annotations(client, label).json()
    assert [t["name"] for t in listed["tags"]] == ["Threat"] and listed["comments"] == []
    assert annotations(client, label, code="C2").json() == []
    # A tag in use on a passage can't be deleted; removing the passage tag is per case.
    assert client.delete(f"/api/tags/{made.json()['tag_id']}").status_code == 409
    assert client.delete(f"/api/proceedings/C2/anchor-tags/{made.json()['id']}").status_code == 404
    assert client.delete(f"/api/proceedings/C1/anchor-tags/{made.json()['id']}").status_code == 204
    assert not AnchorTag.objects.exists() and Tag.objects.filter(name="Threat").exists()


def test_passage_tags_need_the_passage_in_scope(client, android):
    label = android["label"]
    a = anchor(client, label, from_seq=2, to_seq=2).json()
    # C2 can't see this chat (not shared), so it can't tag the passage.
    assert client.post(f"/api/proceedings/C2/anchors/{a['id']}/tags", {"name": "X"}, format="json").status_code == 404


def test_annotations_include_only_this_chats_anchors(client, android):
    """A named anchor id from another source is ignored, not revealed."""
    label = android["label"]
    other = upload(client, S.WHATSAPP_IOS_DMY, name="_chat.txt")
    process(source_for(other["label"]))
    foreign = anchor(client, other["label"], from_seq=1, to_seq=2).json()
    note(client, other["label"], foreign["id"])
    assert annotations(client, label, anchors=str(foreign["id"])).json() == []


# ------------------------------------------------------------------ scope and policy


def test_other_proceeding_and_inbox_are_404(client, android):
    label = android["label"]
    assert anchor(client, label, code="C2", from_seq=2, to_seq=2).status_code == 404
    assert annotations(client, label, code="C2").status_code == 404
    assert anchor(client, label, params={"v": 1}, from_seq=2, to_seq=2).status_code == 201
    assert anchor(client, label, code="C2", params={"v": 1}, from_seq=2, to_seq=2).status_code == 404
    assert annotations(client, label, code="C2", v=1).status_code == 404

    inbox = upload(client, S.SMS_EXPORTER, name="sms.txt", proceeding="")
    process(source_for(inbox["label"]))
    for code in ("C1", "C2"):
        assert anchor(client, inbox["label"], code=code, from_seq=1, to_seq=1).status_code == 404
        assert annotations(client, inbox["label"], code=code).status_code == 404
    assert Anchor.objects.filter(version=source_for(inbox["label"]).version).count() == 0


def test_sealed_chat_is_404_and_privileged_chat_stays_usable(client, android, user):
    label = android["label"]
    item = source_for(label).version.evidence_item
    PrivilegeAssessment.objects.create(item=item, state="asserted", reviewer=user, reviewed_at=timezone.now())
    a = anchor(client, label, from_seq=2, to_seq=2)
    assert a.status_code == 201  # privilege is the user's own "not for court" tag: the reader still cites it
    note(client, label, a.json()["id"])
    assert len(annotations(client, label).json()) == 1

    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=user)
    assert anchor(client, label, from_seq=3, to_seq=3).status_code == 404
    assert annotations(client, label).status_code == 404

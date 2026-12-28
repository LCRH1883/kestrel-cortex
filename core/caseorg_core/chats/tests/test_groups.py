"""Which chats are the same conversation: the local check (hashes, Teams ids, shared messages), saved groups, scope,
and the AI kind ``import_grouping`` with a fake adapter (nothing leaves the test)."""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from caseorg_core.ai.models import AiProfile
from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatGroup, ChatMessage, ChatSource
from caseorg_core.chats.services import assist, groups, purview, visible
from caseorg_core.review.models import PrivilegeAssessment

from . import samples as S
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_assist import answers, local_ai  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db

URL = "/api/proceedings/C1/chats/groups"
# The same chat exported earlier: it stops two messages before the full export does.
SHORTER = "".join(line + "\n" for line in S.WHATSAPP_ANDROID_CA.splitlines()[:-3])


def imported(client, text, name, proceeding="C1", **fields):
    result = upload(client, text, name=name, proceeding=proceeding, timezone=VAN, **fields)
    process(source_for(result["label"], proceeding=proceeding))
    return result["label"]


def found(client, url=URL):
    resp = client.get(url)
    assert resp.status_code == 200, resp.content
    return resp.json()


def by_chats(listing, key="candidates"):
    return {tuple(c["label"] for c in g["chats"]): g for g in listing[key]}


def test_identical_copy_and_a_zip_with_its_unzipped_chat(client):
    a = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt")
    b = imported(client, S.WHATSAPP_ANDROID_CA, "copy of chat.txt")
    data = {"files": [SimpleUploadedFile("export.zip", S.whatsapp_zip())], "proceeding": "C1", "timezone": VAN}
    z = client.post("/api/chats/import", data, format="multipart").json()["results"][0]["label"]
    process(source_for(z))
    (group,) = found(client)["candidates"]
    assert [c["label"] for c in group["chats"]] == sorted([a, b, z]) and group["basis"] == "identical"
    assert {(p["a"], p["b"]) for p in group["pairs"]} == {tuple(sorted(x)) for x in ((a, b), (a, z), (b, z))}
    assert all(p["identical"] and p["basis"] == "identical" for p in group["pairs"])
    assert group["suggested_label"] and group["chats"][0]["file"]


def test_parts_of_one_teams_chat_by_message_id_and_by_thread(client):
    one = imported(client, S.TEAMS_TRANSCRIPT, "Chat 1.html")
    two = imported(client, S.TEAMS_TRANSCRIPT_LATER, "Chat 2.html")
    # A third part that shares no message with the others; only Purview's ThreadId ties it to the first.
    other = S.TEAMS_TRANSCRIPT.replace('"1728', '"1999')  # other Teams message ids
    three = imported(client, other, "Chat 3.html")
    assert not set(_ids(one)) & set(_ids(three))
    (group,) = found(client)["candidates"]
    assert [c["label"] for c in group["chats"]] == sorted([one, two]) and group["basis"] == "teams_parts"
    (pair,) = group["pairs"]
    assert pair["shared_ids"] == 2 and len(pair["ids"]) == 2 and not pair["identical"]

    for label in (one, three):
        ChatSource.objects.filter(id=source_for(label).id).update(stats={purview.STATS_KEY: {"thread_id": "19:t@x"}})
    (group,) = found(client)["candidates"]
    assert [c["label"] for c in group["chats"]] == sorted([one, two, three])
    threads = {(p["a"], p["b"]): p["thread_id"] for p in group["pairs"]}
    assert threads[tuple(sorted((one, three)))] == "19:t@x"


def _ids(label):
    return list(ChatMessage.objects.filter(run=source_for(label).current_run).values_list("external_id", flat=True))


def test_overlapping_whatsapp_exports_and_no_group_of_unrelated_chats(client):
    full = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt")
    short = imported(client, SHORTER, "WhatsApp Chat with Sam Lee (1).txt")
    sms = imported(client, S.SMS_EXPORTER, "sms.txt")
    kakao = imported(client, S.KAKAO_EN, "KakaoTalk_Chat.txt")
    teams = imported(client, S.TEAMS_TRANSCRIPT, "Chat 1.html")
    out = found(client)
    assert out["chats"] == 5
    (group,) = out["candidates"]
    assert [c["label"] for c in group["chats"]] == sorted([full, short]) and group["basis"] == "overlap"
    (pair,) = group["pairs"]
    assert pair["shared_text"] >= groups.MIN_SHARED and pair["shared_text"] == pair["of"]
    assert pair["first"].startswith("2024-10-13") and pair["first"] <= pair["last"]
    assert not {sms, kakao, teams} & {c["label"] for c in group["chats"]}
    # One message in common is not an overlap.
    lone = imported(client, S.WHATSAPP_ANDROID_CA.split("\n")[1] + "\n" + f"2024-11-01, 9:00{S.NB}a.m. - Alex Doe: x\n"
                    f"2024-11-01, 9:01{S.NB}a.m. - Sam Lee: y\n", "WhatsApp Chat with Sam Lee (2).txt")
    assert lone not in {c["label"] for g in found(client)["candidates"] for c in g["chats"]}


def test_a_chat_in_another_proceeding_is_never_named_or_counted(client):
    from caseorg_core.documents import numbering

    here = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt")
    c2 = Proceeding.objects.get(code="C2")
    for _ in range(2):
        numbering.next_label("", proceeding=c2)
    there = imported(client, S.WHATSAPP_ANDROID_CA, "copy elsewhere.txt", proceeding="C2")
    out = found(client)
    assert out["chats"] == 1 and out["candidates"] == [] and there not in json.dumps(out)
    assert there not in {s.version.evidence_item.label for s in visible.sources(Proceeding.objects.get(code="C1"))}
    refused = client.post(URL, {"labels": [here, there], "label": "Sam"}, format="json")
    assert refused.status_code == 400 and there not in refused.content.decode()
    assert refused.json() == client.post(URL, {"labels": [here, "EV-9999"], "label": "Sam"}, format="json").json()
    assert not ChatGroup.objects.exists()


def test_saving_naming_and_removing_a_group(client):
    full = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt")
    short = imported(client, SHORTER, "WhatsApp Chat with Sam Lee (1).txt")
    sms = imported(client, S.SMS_EXPORTER, "sms.txt")
    assert client.post(URL, {"labels": [full, short], "label": " "}, format="json").status_code == 400
    assert client.post(URL, {"labels": [full, full], "label": "Sam"}, format="json").status_code == 400
    saved = client.post(URL, {"labels": [full, short], "label": "Sam, WhatsApp", "note": "two exports"}, format="json")
    assert saved.status_code == 201, saved.content
    out = found(client)
    assert out["candidates"] == []  # saved, so no longer offered
    (group,) = out["groups"]
    assert (group["label"], group["note"], group["origin"]) == ("Sam, WhatsApp", "two exports", "local")
    assert [c["label"] for c in group["chats"]] == sorted([full, short])
    assert "candidates" not in found(client, URL + "?saved=1")
    # Nothing was merged or changed.
    assert source_for(full).message_count == 8 and source_for(short).message_count < 8
    # A chat is in one conversation at a time: the earlier group loses it and, left with one chat, goes.
    moved = client.post(URL, {"labels": [full, sms], "label": "By hand", "origin": "manual"}, format="json")
    assert moved.status_code == 201
    assert [g["label"] for g in found(client)["groups"]] == ["By hand"]
    assert client.delete(f"/api/proceedings/C2/chats/groups/{moved.json()['id']}").status_code == 404
    assert client.delete(f"{URL}/{moved.json()['id']}").status_code == 204
    out = found(client)
    assert out["groups"] == [] and len(out["candidates"]) == 1


def test_not_the_same_is_remembered(client):
    full = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt")
    short = imported(client, SHORTER, "WhatsApp Chat with Sam Lee (1).txt")
    no = client.post(URL, {"labels": [full, short], "same": False}, format="json")
    assert no.status_code == 201, no.content
    out = found(client)
    assert out["candidates"] == [] and out["groups"] == []
    assert [c["label"] for c in out["separate"][0]["chats"]] == sorted([full, short])
    # Saying they are the same after all replaces that decision.
    assert client.post(URL, {"labels": [full, short], "label": "Sam"}, format="json").status_code == 201
    out = found(client)
    assert out["separate"] == [] and len(out["groups"]) == 1


def test_ai_grouping_sends_metadata_only_and_drops_unknown_chats(client, local_ai, answers):
    full = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt", self_name="Sam Lee")
    short = imported(client, SHORTER, "WhatsApp Chat with Sam Lee (1).txt")
    sms = imported(client, S.SMS_EXPORTER, "sms.txt")
    kakao = imported(client, S.KAKAO_EN, "KakaoTalk_Chat.txt")
    resp = client.post(f"{chat_base(sms)}/assist", {"kind": "import_grouping"}, format="json")
    assert resp.status_code == 202, resp.content
    start = resp.json()
    rows = start["checks"]["list"]
    n = {r["label"]: i for i, r in enumerate(rows, 1)}
    assert set(n) == {full, short, sms, kakao} and start["checks"]["chats"] == 4
    # Metadata only: names, titles, times and counts; no message text.
    sent = start["masked_sample"]
    assert "Alex Doe" in sent and "WhatsApp Chat with Sam Lee.txt" in sent and '"messages": 8' in sent
    for text in ("Running late", "Caption for the photo", "the plan", "늦어요"):
        assert text not in sent
    answers.append(json.dumps({"groups": [
        {"chats": [n[sms], n[kakao]], "name": "Alex and Sam", "reasons": ["Same two people."]},
        {"chats": [n[full], n[short]], "name": "known", "reasons": ["Same file name."]},  # the app found it already
        {"chats": [n[sms], 9999], "reasons": ["made up"]},  # one unknown chat leaves fewer than two: dropped
        {"chats": [n[full], n[kakao], "EV-0001", 77], "name": "x"},  # unknown chats are left out of the group
        {"chats": "all of them"},
    ]}))
    assist.execute(start["run_id"])
    run = client.get(f"{chat_base(sms)}/assist/{start['run_id']}").json()
    assert run["status"] == "done" and run["outcome"] == "pending", run
    got = by_chats(run["proposal"], "groups")
    assert set(got) == {tuple(sorted([sms, kakao])), tuple(sorted([full, kakao]))}
    assert run["proposal"]["known"] == 1 and len(run["problems"]) == 2
    first = got[tuple(sorted([sms, kakao]))]
    assert first["basis"] == "ai" and first["suggestion"] is True and first["suggested_label"] == "Alex and Sam"
    assert first["reasons"] == ["Same two people."] and first["pairs"] == []  # the files share nothing
    assert all("people" not in c for c in first["chats"])
    assert (answers.prompts[0][1], len(answers.prompts)) == (sent, 1)
    # A suggestion becomes a group only when someone saves it; the run must be one of this case.
    body = {"labels": [sms, kakao], "label": "Alex and Sam", "origin": "ai", "run_id": start["run_id"]}
    assert client.post("/api/proceedings/C2/chats/groups", body, format="json").status_code == 400
    assert client.post(URL, body, format="json").status_code == 201
    group = ChatGroup.objects.get()
    assert (group.origin, group.ai_run_id, group.members.count()) == ("ai", start["run_id"], 2)


def test_ai_grouping_leaves_out_chats_that_may_not_be_sent(client, user):
    full = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt")
    sms = imported(client, S.SMS_EXPORTER, "sms.txt")
    kakao = imported(client, S.KAKAO_EN, "KakaoTalk_Chat.txt")
    PrivilegeAssessment.objects.create(item=source_for(sms).version.evidence_item, state="asserted", reviewer=user,
                                       reviewed_at=timezone.now())
    hosted = AiProfile.objects.create(name="Fake hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                      model_id="fake", api_key_env="TEST_KEY", is_default=True)
    body = {"kind": "import_grouping", "ai_profile": hosted.id}
    assert client.post(f"{chat_base(sms)}/assist", body, format="json").status_code == 403
    sent = client.post(f"{chat_base(full)}/assist", body, format="json")
    assert sent.status_code == 202, sent.content
    assert sent.json()["checks"]["skipped_chats"] == 1 and sent.json()["checks"]["chats"] == 2
    assert sms not in sent.json()["masked_sample"] and kakao in sent.json()["masked_sample"]

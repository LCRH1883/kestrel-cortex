"""AI import assistant, questions that need real text (C3b): timezone hints and the same person in other chats.
Local matches need no AI; the AI is a fake adapter, so nothing leaves the test."""

import json

import pytest
from django.utils import timezone

from caseorg_core.ai.models import AiProfile
from caseorg_core.chats.models import ChatAssistRun
from caseorg_core.chats.services import tz_hint
from caseorg_core.review.models import PrivilegeAssessment

from . import samples as S
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_assist import answers, ask, local_ai  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def imported(client, text, name, **fields):
    result = upload(client, text, name=name, timezone=VAN, **fields)
    process(source_for(result["label"]))
    return result["label"]


@pytest.fixture
def chats(client):
    return {
        "whatsapp": imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt", self_name="Sam Lee"),
        "sms": imported(client, S.SMS_EXPORTER, "sms.txt"),
        "sms2": imported(client, S.SMS_EXPORTER.replace("Alex Doe (", "A. Doe ("), "sms_other_phone.txt"),
    }


def test_local_matches_by_number_and_name(client, chats):
    out = client.get(f"{chat_base(chats['sms'])}/matches").json()
    by = {(m["other"]["label"], m["basis"]): m for m in out["matches"]}
    phone = by[(chats["sms2"], "phone")]
    assert phone["certain"] and phone["this"]["name"] == "Alex Doe" and phone["other"]["name"] == "A. Doe"
    name = by[(chats["whatsapp"], "name")]
    assert not name["certain"]
    # The owners of two exports ("Me") are never matched by name.
    assert not any(m["basis"] == "name" and m["this"]["is_self"] for m in out["matches"])


def test_applying_a_match_names_both_senders(client, chats):
    body = {"this": {"name": "Alex Doe", "phone": "+15550100000"}, "other_label": chats["sms2"],
            "other": {"name": "A. Doe", "phone": "+15550100000"}, "display_name": "Alex Doe (client)"}
    assert client.post(f"{chat_base(chats['sms'])}/matches/apply", body, format="json").status_code == 200
    for label in (chats["sms"], chats["sms2"]):
        rows = client.get(f"{chat_base(label)}/people").json()["people"]
        assert "Alex Doe (client)" in {r["shown"] for r in rows}
    missing = {**body, "other_label": "EV-9999"}
    assert client.post(f"{chat_base(chats['sms'])}/matches/apply", missing, format="json").status_code == 400
    nothing = {**body, "display_name": ""}
    assert client.post(f"{chat_base(chats['sms'])}/matches/apply", nothing, format="json").status_code == 400


def test_timezone_hint_points_at_real_messages(client, chats, local_ai, answers, django_capture_on_commit_callbacks):
    label = chats["whatsapp"]
    answers.append(json.dumps({"timezone": "America/Vancouver", "confidence": "medium",
                               "reasons": [{"message": 2, "why": "Running late at 12:06 a.m. fits a night out."},
                                           {"message": 999, "why": "made up"}], "other_zones": ["Nowhere/City"]}))
    run = ask(client, label, django_capture_on_commit_callbacks, kind="timezone_hint")
    assert run["kind"] == "timezone_hint" and run["outcome"] == "pending", run
    assert run["proposal"]["timezone"] == "America/Vancouver" and [r["seq"] for r in run["proposal"]["reasons"]] == [2]
    assert run["proposal"]["other_zones"] == [] and any("isn't in this chat" in p for p in run["problems"])
    # What was sent is logged as sent: real text, since this question needs it.
    assert "#2 [" in run["masked_sample"] and "Running late" in run["masked_sample"]
    assert run["checks"]["current_tz"] == VAN and len(run["checks"]["activity"]["hours"]) == 24
    ok = client.post(f"{chat_base(label)}/assist/{run['run_id']}/accept", {}, format="json")
    assert ok.status_code == 200 and ok.json()["run"]["outcome"] == "accepted" and ok.json()["profile"] is None

    answers.append(json.dumps({"timezone": "Mars/Olympus", "reasons": []}))
    bad = ask(client, label, django_capture_on_commit_callbacks, kind="timezone_hint")
    assert bad["outcome"] == "invalid" and any("timezone name" in p for p in bad["problems"])


def test_ai_matches_must_pair_real_senders(client, chats, local_ai, answers, django_capture_on_commit_callbacks):
    label = chats["sms"]
    # Numbering follows the logged list: this chat's senders first.
    answers.append("{}")  # placeholder replaced below once the list is known
    resp = client.post(f"{chat_base(label)}/assist", {"kind": "participant_match"}, format="json")
    assert resp.status_code == 202, resp.content
    people = resp.json()["checks"]["people"]
    n = {(p["label"], p["name"]): i for i, p in enumerate(people, 1)}
    this_alex, wa_alex, wa_sam = n[(label, "Alex Doe")], n[(chats["whatsapp"], "Alex Doe")], n[(chats["whatsapp"], "Sam Lee")]
    answers[0] = json.dumps({"matches": [
        {"this": this_alex, "other": wa_sam, "reasons": ["Both mention the plan."]},
        {"this": this_alex, "other": wa_alex, "reasons": ["Same name"]},  # already a local match: dropped
        {"this": wa_alex, "other": this_alex},  # the wrong way round: dropped
        {"this": 9999, "other": 1},
    ]})
    from caseorg_core.chats.services import assist
    assist.execute(resp.json()["run_id"])
    run = client.get(f"{chat_base(label)}/assist/{resp.json()['run_id']}").json()
    assert run["outcome"] == "pending"
    assert [(m["this"]["name"], m["other"]["name"], m["basis"]) for m in run["proposal"]["matches"]] == [
        ("Alex Doe", "Sam Lee", "ai")]
    assert len(run["problems"]) == 2
    turned_down = {"this": {"name": "Alex Doe", "phone": "+15550100000"}, "other_label": chats["whatsapp"],
                   "other": {"name": "Sam Lee"}, "run_id": run["run_id"], "accept": False}
    assert client.post(f"{chat_base(label)}/matches/apply", turned_down, format="json").status_code == 200
    log = ChatAssistRun.objects.get(run_id=run["run_id"])
    assert log.checks["decided"][0]["accepted"] is False


def test_hosted_ai_needs_the_policy(client, chats, user):
    item = source_for(chats["sms"]).version.evidence_item
    PrivilegeAssessment.objects.create(item=item, state="asserted", reviewer=user, reviewed_at=timezone.now())
    hosted = AiProfile.objects.create(name="Fake hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                      model_id="fake", api_key_env="TEST_KEY", is_default=True)
    for kind in ("timezone_hint", "participant_match"):
        resp = client.post(f"{chat_base(chats['sms'])}/assist", {"kind": kind, "ai_profile": hosted.id}, format="json")
        assert resp.status_code == 403, resp.content
    assert not ChatAssistRun.objects.exists()
    # Matching from another chat leaves the privileged one out of what is sent.
    sent = client.post(f"{chat_base(chats['whatsapp'])}/assist", {"kind": "participant_match", "ai_profile": hosted.id},
                       format="json")
    assert sent.status_code == 202 and sent.json()["checks"]["skipped_chats"] == 1
    assert "+15550100000" in sent.json()["masked_sample"]  # sms2 still goes: it is not privileged
    assert chats["sms"] not in sent.json()["masked_sample"]


def test_activity_needs_enough_messages(chats):
    act = tz_hint.activity(source_for(chats["whatsapp"]))
    assert sum(act["hours"]) == act["messages"] == 8 and act["quiet_from"] is None


@pytest.mark.parametrize("kind", ["timezone_hint", "participant_match"])
def test_access_revoked_while_queued(client, user, chats, local_ai, answers, kind):
    from caseorg_core.chats.services import assist
    from .test_linked_evidence import revoke

    label = chats["whatsapp"]
    resp = client.post(f"{chat_base(label)}/assist", {"kind": kind}, format="json")
    assert resp.status_code == 202
    revoke(label if kind == "timezone_hint" else chats["sms"], user)
    assist.execute(resp.json()["run_id"])
    assert not answers.prompts
    assert ChatAssistRun.objects.get(run_id=resp.json()["run_id"]).status == "failed"


def test_case_window_applies_to_queued_chat_and_saved_anchor(client, user, chats, local_ai, answers):
    from caseorg_core.ai.services import scope
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.chats.services import assist
    from caseorg_core.citations.models import Anchor
    from .test_case_scope import _add

    base = chat_base(chats["whatsapp"])
    case = Proceeding.objects.get(code="C1")
    aid = client.post(f"{base}/anchor", {"from_seq": 2, "to_seq": 2}, format="json").json()["id"]
    anchor = Anchor.objects.get(pk=aid)
    assert scope.is_anchor_allowed(user, anchor, case)
    response = client.post(f"{base}/assist", {"kind": "timezone_hint"}, format="json")
    run_id = response.json()["run_id"]
    _add(client, mode="exclude", end="2040-01-01T00:00:00Z")
    assert not scope.is_anchor_allowed(user, anchor, case)
    assist.execute(run_id)
    assert not answers.prompts
    assert ChatAssistRun.objects.get(run_id=run_id).status == "failed"


def test_local_assist_uses_constrained_answers(client, chats, local_ai, monkeypatch, django_capture_on_commit_callbacks):
    from caseorg_core.ai.services import providers
    from caseorg_core.chats.services import assist

    local_ai.model_id = "qwen3.5:4b-q4_K_M"
    local_ai.save()
    label = chats["whatsapp"]
    formats = []

    def complete(self, profile, system, prompt, **options):
        fields = options["json_schema"]["properties"]
        formats.append(fields)
        if "timezone" in fields:
            assert "(assumed)" not in prompt
            return json.dumps({"timezone": "UTC", "confidence": "high", "reasons": [
                {"message": 2, "quote": "12:06", "why": "Timestamp only"},
                {"message": 999, "quote": "Running late", "why": "Unsent message"}]})
        if "names" in fields:
            assert "#2: Running late" in prompt
            return '{"names":[{"message":2,"name":"Invented Person","note":""}]}'
        if "groups" in fields:
            assert "Running late" not in prompt and fields["groups"]["maxItems"] == 5
            return '{"groups":[]}'
        if "matches" in fields:
            ids = fields["matches"]["items"]["properties"]
            assert set(ids["this"]["enum"]).isdisjoint(ids["other"]["enum"])
            return '{"matches":[]}'
        assert "strip_leading" not in fields["spec"]["properties"]
        return '{"base":"whatsapp-android","spec":{"strip_leading":"true"},"reason":"Already recognised"}'

    monkeypatch.setattr(providers.LocalCompatibleAdapter, "complete", complete)
    for kind in assist.KINDS:
        result = ask(client, label, django_capture_on_commit_callbacks, kind=kind)
        assert result["status"] == "done", result
        if kind == "name_proposals":
            assert not result["proposal"]["names"] and "Invented Person" not in str(result)
        if kind == "format_profile":
            assert result["proposal"].get("strip_leading") != "true"
        if kind == "timezone_hint":
            assert result["outcome"] == "invalid" and not result["proposal"]["timezone"]
    assert len(formats) == len(assist.KINDS)


def test_unrelated_short_sender_names_are_not_a_match():
    from caseorg_core.chats.services.assist import _supported_match

    def sender(name):
        return {"name": name, "phone": "", "handle": ""}

    assert not _supported_match({"this": sender("Cy"), "other": sender("Dee")})
    assert not _supported_match({"this": sender("Alex Kim"), "other": sender("Alex Brown")})
    assert _supported_match({"this": sender("Alex Doe"), "other": sender("Alexander Doe")})


def test_import_groups_need_matching_metadata():
    from caseorg_core.chats.services.assist import _supported_group

    group = {"chats": [{"source": 1}, {"source": 2}]}
    rows = {i: {"title": str(i), "platform": "sms", "file": "", "people": ["Cy"]} for i in (1, 2)}
    assert not _supported_group(group, rows)
    for row in rows.values():
        row["people"].append("Dee")
    assert _supported_group(group, rows)
    rows[2]["platform"] = "whatsapp"
    assert not _supported_group(group, rows)

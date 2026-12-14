"""AI import assistant (C3b): masked sample, proposal checked over the whole file, accept / reject, policy, log.
The AI is a fake adapter: nothing leaves the test."""

import json

import pytest

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import providers
from caseorg_core.chats.models import ChatAssistRun, ChatFormatProfileVersion
from caseorg_core.chats.services import assist, assist_prompt, mask
from caseorg_core.review.models import Restriction

from . import samples as S
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db

# The Android sample in the iOS bracket layout: the built-in Android rules find nothing in it.
BRACKETS = "".join(
    f"[{line[:10]}, {line[12:].split(' - ', 1)[0]}] {line[12:].split(' - ', 1)[1]}\n" if line[:4] == "2024" else line + "\n"
    for line in S.WHATSAPP_ANDROID_CA.splitlines()
)


@pytest.fixture
def local_ai(db):
    return AiProfile.objects.create(name="Fake local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                    base_url="http://127.0.0.1:9", model_id="fake-model", is_default=True)


@pytest.fixture
def answers(monkeypatch):
    """Replies the fake AI gives, in order; every prompt it got is kept in ``.prompts``."""
    class Queue(list):
        prompts: list

    queue = Queue()
    prompts: list[tuple[str, str]] = []

    def complete(self, profile, system, prompt, *, max_tokens, timeout=None):
        prompts.append((system, prompt))
        return queue.pop(0)

    for adapter in {type(providers.adapter_for(AiProfile(kind=k))) for k in AiProfile.Kind.values}:
        monkeypatch.setattr(adapter, "complete", complete)
    queue.prompts = prompts
    return queue


@pytest.fixture
def odd_chat(client):
    result = upload(client, BRACKETS, timezone=VAN, profile_key="whatsapp-android")
    process(source_for(result["label"]))
    return result


def ask(client, label, django_capture_on_commit_callbacks, **body):
    with django_capture_on_commit_callbacks(execute=False) as queued:
        resp = client.post(f"{chat_base(label)}/assist", body, format="json")
    assert resp.status_code == 202, resp.content
    assert len(queued) == 1
    run_id = resp.json()["run_id"]
    assist.execute(run_id)
    return client.get(f"{chat_base(label)}/assist/{run_id}").json()


def test_mask_keeps_layout_and_format_words_only():
    line = "2024-10-13, 12:06 a.m. - Alex Doe: Running late"
    assert mask.mask_line(line, mask.known_words()) == "9999-99-99, 99:99 a.m. - aaaa aaa: aaaaaaa aaaa"
    texts = [f"Sent to Bob {i}" if i % 2 else f"Sent to Alice {i}" for i in range(10)]
    kept = mask.positional_words(texts)
    assert {"Sent", "to"} <= kept and not {"Bob", "Alice"} & kept  # a name on half the lines is masked
    assert "and" not in mask.known_words() and "September" in mask.known_words() and "오후" in mask.known_words()
    sample = mask.sample(list(enumerate(S.WHATSAPP_ANDROID_CA.splitlines(), 1)))
    for secret in ("Alex", "Doe", "Sam", "Running", "late", "Caption", "늦어요", "WA0001"):
        assert secret not in sample


def test_proposal_is_checked_over_the_whole_file_then_accepted(client, odd_chat, local_ai, answers,
                                                                django_capture_on_commit_callbacks):
    label = odd_chat["label"]
    answers.append("Sure:\n```json\n" + json.dumps({
        "base": "whatsapp-android", "reason": "Times are in square brackets.",
        "spec": {"start": "[{date}, {time}] {rest}", "markers": [{"match": ".*", "kind": "media"}], "nonsense": 1},
    }) + "\n```")
    run = ask(client, label, django_capture_on_commit_callbacks)
    assert run["status"] == "done" and run["outcome"] == "pending", run
    assert run["checks"]["current"]["found"] == 0 and run["checks"]["proposal"]["found"] == 8
    assert run["checks"]["proposal"]["coverage"] == 1 and run["checks"]["proposal"]["backwards"] == 0
    # Raw patterns never come from the AI: the base's markers are kept, and both refusals are listed.
    assert run["proposal"]["markers"] != [{"match": ".*", "kind": "media"}]
    assert any("markers" in p for p in run["problems"]) and any("nonsense" in p for p in run["problems"])
    # The log: what was sent is masked, its hash is the prompt's, and the AI saw only the sample.
    (system, prompt), = answers.prompts
    assert "Alex" not in prompt and "Running" not in prompt and run["masked_sample"] in prompt
    log = ChatAssistRun.objects.get(run_id=run["run_id"])
    assert log.provider_name == "Fake local" and log.model_id == "fake-model" and len(log.input_sha256) == 64

    accepted = client.post(f"{chat_base(label)}/assist/{run['run_id']}/accept", {"label": "Brackets"}, format="json")
    assert accepted.status_code == 200, accepted.content
    profile = accepted.json()["profile"]
    assert profile["label"] == "Brackets" and profile["derived_from"] == "whatsapp-android"
    version = ChatFormatProfileVersion.objects.get(profile_id=int(profile["key"].split("-")[1]))
    assert version.origin == "ai" and version.ai_run_id == run["run_id"]
    assert accepted.json()["run"]["outcome"] == "accepted"
    again = client.post(f"{chat_base(label)}/assist/{run['run_id']}/accept", {}, format="json")
    assert again.status_code == 409


def test_bad_replies_never_reach_the_person(client, odd_chat, local_ai, answers, django_capture_on_commit_callbacks):
    label = odd_chat["label"]
    answers.append("I can't help with that.")
    failed = ask(client, label, django_capture_on_commit_callbacks)
    assert failed["status"] == "failed" and "profile" in failed["error"]
    answers.append(json.dumps({"base": "whatsapp-android", "spec": {"start": r"^\[(?P<date>.+)\] (?P<rest>.*)"}}))
    regex = ask(client, label, django_capture_on_commit_callbacks)
    assert regex["outcome"] == "invalid" and any("regular expression" in p for p in regex["problems"])
    answers.append(json.dumps({"base": "whatsapp-android", "spec": {"start": "{date} -- {time} {rest}"}}))
    empty = ask(client, label, django_capture_on_commit_callbacks)
    assert empty["outcome"] == "invalid" and any("no messages" in p for p in empty["problems"])
    for run in (failed, regex, empty):
        assert client.post(f"{chat_base(label)}/assist/{run['run_id']}/accept", {}, format="json").status_code == 409
    assert not ChatFormatProfileVersion.objects.filter(origin="ai").exists()


def test_reject_and_list(client, odd_chat, local_ai, answers, django_capture_on_commit_callbacks):
    label = odd_chat["label"]
    answers.append(json.dumps({"base": "whatsapp-ios", "spec": {}, "reason": "Looks like iOS."}))
    run = ask(client, label, django_capture_on_commit_callbacks)
    assert run["outcome"] == "pending" and run["base_key"] == "whatsapp-ios"
    out = client.post(f"{chat_base(label)}/assist/{run['run_id']}/reject")
    assert out.status_code == 200 and out.json()["outcome"] == "rejected"
    assert [r["run_id"] for r in client.get(f"{chat_base(label)}/assist").json()["runs"]] == [run["run_id"]]


def test_policy_and_scope(client, odd_chat, user, answers):
    label = odd_chat["label"]
    assert client.post(f"{chat_base(label)}/assist", {}, format="json").status_code == 400  # no AI profile yet
    hosted = AiProfile.objects.create(name="Fake hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                      model_id="fake", api_key_env="TEST_KEY")
    item = source_for(label).version.evidence_item
    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=user)
    refused = client.post(f"{chat_base(label)}/assist", {"ai_profile": hosted.id}, format="json")
    assert refused.status_code in (403, 404)  # sealed: refused, or not even visible to the reader
    assert not ChatAssistRun.objects.exists()
    # A run is found only through its own chat in a proceeding that can see it.
    assert client.get(f"{chat_base(label, 'C2')}/assist").status_code == 404


def test_merge_keeps_patterns_from_the_base():
    spec, key, problems = assist_prompt.merge(
        {"base": "sms-exporter", "spec": {"date_hint": "dmy", "separator": ".*"}, "reason": ""}, "")
    assert key == "sms-exporter" and spec["separator"] != ".*" and spec["date_hint"] == "dmy" and problems

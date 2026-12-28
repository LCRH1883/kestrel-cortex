"""Runs of messages marked "not for court" (C7d): the mark, what it stops and what it leaves alone. The AI is the
fake adapter of test_assist: nothing leaves the test."""

import json

import pytest

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import embeddings, providers
from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import (ChatExcerpt, ChatMessage, ChatPrivilegeMark, ChatPrivilegeMarkLog,
                                       ChatTranslation, TranslationJob)
from caseorg_core.chats.services import assist, imports, marks, translate_job, tz_hint
from caseorg_core.citations.models import Anchor
from caseorg_core.review import policy

from . import media_samples as M
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_assist import answers, ask, local_ai  # noqa: F401  (fixtures)
from .test_translations import CHAT, make_layer, progress, reply, start

pytestmark = pytest.mark.django_db


@pytest.fixture
def chat(client):
    result = upload(client, CHAT, timezone=VAN, self_name="Sam Lee")
    process(source_for(result["label"]))
    return result["label"]


@pytest.fixture
def hosted(db):
    return AiProfile.objects.create(name="Fake hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                    model_id="fake", api_key_env="TEST_KEY")


def mark(client, label, lo, hi, code="C1", **extra):
    return client.post(f"{chat_base(label, code)}/marks", {"from_seq": lo, "to_seq": hi, **extra}, format="json")


def listed(client, label, **params):
    got = client.get(f"{chat_base(label)}/marks", params)
    assert got.status_code == 200, got.content
    return got.json()


def test_set_list_and_remove_are_logged(client, chat, user):
    made = mark(client, chat, 4, 6, reason="Talk with my lawyer")
    assert made.status_code == 201, made.content
    body = made.json()
    assert body["seqs"] == [4, 5, 6] and body["label"] == "Not for court"
    (m,) = body["marks"]
    assert (m["runs"], m["found"], m["reason"], m["created_by"]) == ([[4, 6]], 3, "Talk with my lawyer", "tester")
    assert m["anchor_id"] and m["marked_in"] == {"generation": 1, "from_seq": 4, "to_seq": 6, "messages": 3}
    # A second, overlapping mark is its own row; taking one off leaves the other in force.
    other = mark(client, chat, 6, 7).json()
    assert other["seqs"] == [4, 5, 6, 7]
    gone = client.delete(f"{chat_base(chat)}/marks/{m['id']}", {"reason": "Not advice after all"}, format="json")
    assert gone.status_code == 200 and gone.json()["seqs"] == [6, 7]
    assert client.delete(f"{chat_base(chat)}/marks/{m['id']}").status_code == 409
    row = ChatPrivilegeMark.objects.get(id=m["id"])
    assert row.removed_at is not None and row.removed_by == user  # the row stays
    log = [(e["action"], e["reason"], e["by"], e["mark"]) for e in listed(client, chat)["log"]]
    assert log == [("removed", "Not advice after all", "tester", m["id"]), ("set", "", "tester", other["id"]),
                   ("set", "Talk with my lawyer", "tester", m["id"])]
    entry = ChatPrivilegeMarkLog.objects.first()
    entry.reason = "changed"
    with pytest.raises(ValueError):
        entry.save()
    with pytest.raises(ValueError):
        entry.delete()
    from django.db import IntegrityError, connection, transaction
    for sql in (
        "UPDATE chats_chatprivilegemarklog SET reason = 'edited' WHERE id = %s",
        "DELETE FROM chats_chatprivilegemarklog WHERE id = %s",
    ):
        with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(sql, [entry.pk])
    assert ChatPrivilegeMarkLog.objects.filter(pk=entry.pk).exists()
    # The messages themselves are untouched, and the chat shows them all as before.
    shown = client.get(f"{chat_base(chat)}/messages").json()
    assert shown["total"] == 12 and shown["messages"][5]["body"] == "오늘 늦어요"


def test_validation_and_scope(client, chat):
    assert mark(client, chat, 6, 4).status_code == 400
    assert mark(client, chat, 11, 13).status_code == 404  # 13 is not in this reading
    assert mark(client, chat, 1, 2, gen=9).status_code == 404
    made = mark(client, chat, 2, 3).json()
    # A case that can't see the chat: nothing to list, set or remove.
    other = f"{chat_base(chat, 'C2')}/marks"
    assert client.get(other).status_code == 404
    assert mark(client, chat, 1, 1, code="C2").status_code == 404
    assert client.delete(f"{other}/{made['id']}").status_code == 404
    assert ChatPrivilegeMark.objects.filter(removed_at__isnull=True).count() == 1
    client.logout()
    assert client.get(f"{chat_base(chat)}/marks").status_code in (401, 403)


def test_court_paths_refuse_the_marked_messages_only(client, chat, user):
    mark(client, chat, 4, 6)
    source = source_for(chat)
    assert policy.marked_messages(source) == [4, 5, 6]
    assert policy.marked_messages(source, seqs=range(1, 5)) == [4]
    for destination in (policy.UI, policy.EXPORT_PRIVATE, policy.LOCAL_AI, policy.REVIEW):
        assert policy.skipped_for(source, destination) == set()
    for destination in (policy.HOSTED_AI, policy.EXPORT_SHARED):
        assert policy.skipped_for(source, destination) == {4, 5, 6}
    # A passage that includes a marked message is kept from the court and from hosted AI; one beside it passes.
    inside = client.post(f"{chat_base(chat)}/anchor", {"from_seq": 3, "to_seq": 4}, format="json").json()["id"]
    beside = client.post(f"{chat_base(chat)}/anchor", {"from_seq": 1, "to_seq": 3}, format="json").json()["id"]
    a_in, a_out = Anchor.objects.get(id=inside), Anchor.objects.get(id=beside)
    assert policy.marked_in_anchor(a_in) == [4] and policy.marked_in_anchor(a_out) == []
    # A synced citation can still carry the sender's local IDs. Its pinned message keys must protect it.
    a_in.segments = [{**segment, "block_id": a_out.segments[0]["block_id"]} for segment in a_in.segments]
    assert policy.marked_in_anchor(a_in) == [4]
    assert policy.anchor_blocked(a_in, policy.EXPORT_SHARED) and policy.anchor_blocked(a_in, policy.HOSTED_AI)
    assert not policy.anchor_blocked(a_in, policy.EXPORT_PRIVATE) and not policy.anchor_blocked(a_in, policy.LOCAL_AI)
    assert not policy.anchor_blocked(a_out, policy.EXPORT_SHARED)
    # The chat itself is not tagged: the item's own decision is unchanged.
    assert policy.decide(user, Proceeding.objects.get(code="C1"), version=source.version,
                         destination=policy.HOSTED_AI).allowed
    assert policy.privilege_block(Proceeding.objects.get(code="C1"), version=source.version) is None
    # An excerpt lists what it holds, per chat.
    kept = client.post("/api/proceedings/C1/chats/excerpts", {
        "sources": [chat], "start": "2024-10-13T20:00:00Z", "end": "2024-10-14T02:00:00Z"}, format="json")
    assert kept.status_code == 201, kept.content
    found = policy.marked_in_excerpt(ChatExcerpt.objects.get(id=kept.json()["id"]))
    assert [(f["label"], f["seqs"]) for f in found] == [(chat, [4, 5, 6])]
    # The general AI search reads marked messages to a local AI only.
    proceeding = Proceeding.objects.get(code="C1")
    def hits(destination):
        return {h["quote"] for h in embeddings.hybrid_retrieve(user, proceeding, "line 5 line 2", limit=20,
                                                                destination=destination)}
    assert any("line 5" in q for q in hits(policy.LOCAL_AI))
    sent = hits(policy.HOSTED_AI)
    assert any("line 2" in q for q in sent) and not any("line 5" in q or "늦어요" in q for q in sent)


def test_hosted_translation_skips_only_the_marked_messages(client, chat, hosted, local_ai, answers,
                                                           django_capture_on_commit_callbacks):
    mark(client, chat, 4, 6, reason="advice")
    layer = make_layer(client, chat, method="hosted_ai", target_language="fr-CA")
    answers.append(reply([1, 2, 3, 7, 8, 9, 10, 11, 12]))
    job_id = start(client, chat, layer, django_capture_on_commit_callbacks)
    translate_job.run(job_id)
    job = TranslationJob.objects.get(job_id=job_id)
    assert (job.status, job.done, job.total) == ("done", 9, 9), job.error
    assert job.skipped == {"count": 3, "messages": [4, 5, 6],
                           "reason": "Marked not for court: not sent to a hosted AI."}
    assert progress(client, chat, layer)["job"]["skipped"]["count"] == 3
    (_, prompt), = answers.prompts
    sent = json.loads(prompt)
    numbers = [m["n"] for part in sent.values() for m in part]
    assert numbers == [1, 2, 3, 7, 8, 9, 10, 11, 12] and "늦어요" not in prompt and "line 5" not in prompt
    assert sorted(ChatTranslation.objects.filter(layer_id=layer["id"]).values_list("seq", flat=True)) == numbers
    # Nothing is left that may be sent; the answer says why three have no translation.
    again = client.post(f"{chat_base(chat)}/translations/{layer['id']}/start")
    assert again.status_code == 400 and "3 marked not for court" in again.json()["detail"]
    # A local AI gets every message, the marked ones too.
    local = make_layer(client, chat)
    answers.append(reply(range(1, 13)))
    local_job = start(client, chat, local, django_capture_on_commit_callbacks)
    translate_job.run(local_job)
    assert TranslationJob.objects.get(job_id=local_job).skipped == {}
    assert ChatTranslation.objects.filter(layer_id=local["id"]).count() == 12
    assert "오늘 늦어요" in answers.prompts[-1][1]


def test_a_mark_set_during_a_hosted_run_stops_it(client, chat, hosted, answers, monkeypatch, user,
                                                 django_capture_on_commit_callbacks):
    monkeypatch.setattr(translate_job, "CHUNK", 5)
    layer = make_layer(client, chat, method="hosted_ai")
    job_id = start(client, chat, layer, django_capture_on_commit_callbacks)
    source = source_for(chat)

    def first_then_mark(self, profile, system, prompt, *, max_tokens, timeout=None):
        marks.set_mark(source=source, run=source.current_run, from_seq=8, to_seq=8, user=user)
        return reply(range(1, 6))

    monkeypatch.setattr(type(providers.adapter_for(hosted)), "complete", first_then_mark)
    translate_job.run(job_id)
    job = TranslationJob.objects.get(job_id=job_id)
    assert job.status == "failed" and "marked not for court changed" in job.error
    assert ChatTranslation.objects.filter(layer_id=layer["id"]).count() == 5  # what was saved is kept


def test_hosted_naming_and_timezone_leave_marked_messages_out(client, chat, hosted, local_ai, answers,
                                                              django_capture_on_commit_callbacks):
    mark(client, chat, 6, 6)
    answers.append('{"names": []}')
    run = ask(client, chat, django_capture_on_commit_callbacks, kind="name_proposals", ai_profile=hosted.id)
    assert run["status"] == "done", run
    assert "늦어요" not in run["masked_sample"] and "#5 " in run["masked_sample"] and "#7 " in run["masked_sample"]
    assert run["checks"]["not_for_court"]["skipped"] == 1 and run["checks"]["sent"] == 11
    answers.append('{"timezone": "", "confidence": "low", "reasons": []}')
    zone = ask(client, chat, django_capture_on_commit_callbacks, kind="timezone_hint", ai_profile=hosted.id)
    assert "늦어요" not in zone["masked_sample"] and zone["checks"]["not_for_court"]["skipped"] == 1
    # The masked format sample leaves the marked message's line out too.
    answers.append("{}")
    fmt = ask(client, chat, django_capture_on_commit_callbacks, ai_profile=hosted.id)
    assert "6| " not in fmt["masked_sample"] and "5| " in fmt["masked_sample"]
    assert fmt["checks"]["not_for_court"]["skipped"] == 1
    # A local AI is sent everything.
    source = source_for(chat)
    assert "오늘 늦어요" in tz_hint.content(source)[0] and "오늘 늦어요" not in tz_hint.content(source, {6})[0]
    local = ask(client, chat, django_capture_on_commit_callbacks, kind="timezone_hint")
    assert "not_for_court" not in local["checks"]


def test_a_mark_set_after_asking_stops_the_question(client, chat, hosted, answers,
                                                    django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=False):
        resp = client.post(f"{chat_base(chat)}/assist", {"kind": "timezone_hint", "ai_profile": hosted.id},
                           format="json")
    assert resp.status_code == 202, resp.content
    mark(client, chat, 2, 2)
    assist.execute(resp.json()["run_id"])
    got = client.get(f"{chat_base(chat)}/assist/{resp.json()['run_id']}").json()
    assert got["status"] == "failed" and "marked not for court changed" in got["error"] and not answers.prompts


def test_the_mark_survives_a_re_read(client, chat):
    mark(client, chat, 4, 6)
    source = source_for(chat)
    before = source.current_run_id
    imports.reparse(source)
    process(source)
    source.refresh_from_db()
    assert source.current_run_id != before
    assert listed(client, chat)["seqs"] == [4, 5, 6] and policy.marked_messages(source) == [4, 5, 6]
    assert listed(client, chat, gen=1)["seqs"] == [4, 5, 6]  # and the older reading still shows it
    row = ChatPrivilegeMark.objects.get()
    # Found by the bytes alone (a reading that numbers or splits the messages differently) ...
    ChatPrivilegeMark.objects.filter(id=row.id).update(messages=[])
    assert policy.marked_messages(source) == [4, 5, 6]
    # ... and by each message's own bytes when the chat file is another one; a moved number is still found.
    ChatPrivilegeMark.objects.filter(id=row.id).update(messages=[[40, s] for _, s in row.messages],
                                                       member_sha256="0" * 64)
    assert policy.marked_messages(source) == [4, 5, 6]
    # Two messages with the same bytes whose number moved: both are marked rather than one guessed.
    msgs = list(ChatMessage.objects.filter(run=source.current_run, seq__in=(1, 2)))
    ChatPrivilegeMark.objects.filter(id=row.id).update(messages=[[90, msgs[0].raw_sha256]])
    ChatMessage.objects.filter(id=msgs[1].id).update(raw_sha256=msgs[0].raw_sha256)
    assert policy.marked_messages(source) == [1, 2]


def test_a_file_follows_its_messages_mark_until_it_is_added(client):
    label = M.import_zip(client, M.make_zip())
    M.index(label)
    assert mark(client, label, 2, 2).status_code == 201  # the message that sent the photo

    def files():
        got = client.get(f"{chat_base(label)}/media").json()["files"]
        return {f["name"]: f for f in got}

    photo, voice = files()[M.PHOTO], files()[M.VOICE]
    assert photo["not_for_court"] and [f["code"] for f in photo["flags"]] == ["message_marked"]
    assert not voice["not_for_court"] and voice["flags"] == []
    added = client.post(f"{chat_base(label)}/media/add", {"ids": [photo["id"]]}, format="json")
    assert added.status_code == 200, added.content
    photo = files()[M.PHOTO]
    assert not photo["not_for_court"] and photo["flags"] == [] and photo["added"]["here"]

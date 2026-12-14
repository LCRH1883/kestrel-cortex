"""AI import assistant (plan §5.6): one logged run per question to an AI about a chat.

Kinds:
- ``format_profile``: a masked, structure-only sample; the reply becomes a checked profile (assist_prompt.merge)
  that the deterministic parser runs over the whole file next to the current rules. Accepting makes a copy whose
  first version has origin "ai" and the run id.
- ``timezone_hint`` (tz_hint): the messages that may say something about time or place; the reply is a zone
  checked against the IANA list, with reasons pointing at real messages. Accepting only records it: the settings
  form is filled and you save it yourself.
- ``participant_match`` (matches): sender lists of this chat and the other chats the proceeding can see; every
  match must pair real senders. Matches are applied one at a time (matches.apply via the API).
- ``import_grouping`` (grouping): chat metadata only; groups are checked against the chats the case can see.
- ``name_proposals`` (name_ai): the next batch of a chat's messages; names that are written in the message they
  point at, and not already recorded or rejected, go to the review list of names (``ChatMention``) as candidates.

``start`` checks the AI profile and the policy for every chat whose content is sent, logs exactly what is sent
and queues ``execute``. Messages marked not for court are left out of what a hosted AI is sent (the sample, the
timezone messages, the batch read for names); the run's checks record how many (``not_for_court``). The AI never writes messages; nothing it says is used until someone accepts it.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid

from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core.review import policy

from ..models import ChatAssistRun, ChatFormatProfile, ChatFormatProfileVersion, ChatMessage, ChatSource
from ..parsers import engine
from ..parsers import profiles as builtin
from ..parsers import spec as specs
from . import assist_prompt, grouping, marks, mask, matches, name_ai, parse, tz_hint, visible
from . import profiles as user_profiles

log = logging.getLogger(__name__)

JOB_TIMEOUT_S = 600
MAX_TOKENS = 1500
Status, Outcome = ChatAssistRun.Status, ChatAssistRun.Outcome


class AssistError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def ai_profile(profile_id=None):
    from caseorg_core.ai.models import AiProfile

    enabled = AiProfile.objects.filter(enabled=True)
    if profile_id in (None, ""):
        found = enabled.filter(is_default=True).first() or enabled.first()
        if found is None:
            raise AssistError("Set up an AI profile first (AI › Profiles).")
        return found
    found = AiProfile.objects.filter(id=profile_id).first()
    if found is None:
        raise AssistError("That AI profile does not exist.")
    if not found.enabled:
        raise AssistError(f"The AI profile {found.name!r} is turned off.")
    return found


def check(report: dict, senders: dict, date_order: str) -> dict:
    """The checks a person compares: coverage, count, time order, senders."""
    keys = ("whole_file", "found", "stated", "coverage", "unrecognised", "backwards", "first_local", "last_local")
    return {**{k: report.get(k) for k in keys}, "senders": len(senders), "date_order": date_order}


KINDS = ("format_profile", tz_hint.KIND, matches.KIND, grouping.KIND, name_ai.KIND)


def _allowed(user, proceeding, source: ChatSource, destination: str) -> tuple[bool, str]:
    decision = policy.decide(user, proceeding, version=source.version, destination=destination)
    return decision.allowed, decision.reason_code.replace("_", " ")


def _held(source: ChatSource, destination: str) -> tuple[set[int], dict]:
    """Messages marked not for court that ``destination`` is not sent, and the note kept in the run's checks."""
    if destination not in policy.MARKS_APPLY:
        return set(), {}
    ids = list(marks.active(source).order_by("id").values_list("id", flat=True))
    skip = policy.skipped_for(source, destination) if ids else set()
    note = {"skipped": len(skip), "marks": ids, "reason": "Marked not for court: not sent to a hosted AI."}
    return skip, note if ids else {}


def _marks_unchanged(run: ChatAssistRun) -> bool:
    """What was logged when the question was asked still leaves out every message that is marked now."""
    if run.destination not in policy.MARKS_APPLY or run.kind in (matches.KIND, grouping.KIND):
        return True  # sender lists and chat names only: no message text is sent
    then = (run.checks.get("not_for_court") or {}).get("marks") or []
    return then == list(marks.active(run.source).order_by("id").values_list("id", flat=True))


def _queue(run: ChatAssistRun) -> None:
    from caseorg_core.ai.services import sent

    run_id = run.run_id
    sent.record(run.requested_by, run.ai_profile, f"chat_{run.kind}", proceeding=run.proceeding,
                target=run.source.version.evidence_item, run_id=run_id)
    transaction.on_commit(lambda: async_task("caseorg_core.chats.services.assist.execute", run_id,
                                             task_name=f"chat-assist-{run_id}-{int(time.time())}",
                                             timeout=JOB_TIMEOUT_S))


def start(
    *,
    user,
    proceeding,
    source: ChatSource,
    profile_id=None,
    kind: str = "format_profile",
    model_id: str = "",
    reasoning_effort: str = "",
    fast_mode: bool = False,
) -> ChatAssistRun:
    from caseorg_core.ai.services import model_catalog

    if kind not in KINDS:
        raise AssistError("Unknown kind of question.")
    profile = ai_profile(profile_id)
    effective_model = (model_id or "").strip()[:200] or profile.model_id
    effective_effort = model_catalog.normalize_reasoning_effort(reasoning_effort) or profile.reasoning_effort
    eff_fast = bool(fast_mode and model_catalog.supports_fast_mode(profile.kind, effective_model))
    ok, why = _allowed(user, proceeding, source, profile.destination)
    if not ok:
        extra = " Only a masked sample would be sent, but the check applies all the same." if kind == KINDS[0] else ""
        raise AssistError(f"This chat can't be sent to {profile.name} ({why}).{extra}", 403)
    if kind != KINDS[0]:
        return _start_content(
            user, proceeding, source, profile, kind,
            model_id=effective_model, reasoning_effort=effective_effort, fast_mode=eff_fast,
        )
    current = parse.preview(source, full=True, limit=500)
    report = current["report"]
    chat = parse.load(source)
    lines, _ = engine.split_lines(chat.data)
    skip, held = _held(source, profile.destination)
    # Even masked, the lines of a marked message are not part of the sample.
    out = {no for a, b in ChatMessage.objects.filter(run_id=source.current_run_id, seq__in=skip)
           .values_list("line_start", "line_end") for no in range(a, b + 1)} if skip else set()
    sample = mask.sample([(ln.no, ln.text) for ln in lines if ln.no not in out],
                         [x["no"] for x in report["unrecognised_lines"] if x["no"] not in out])
    key = current["profile_key"]
    try:
        spec, _ = user_profiles.resolve(key)
    except KeyError:
        spec, key = None, ""
    summary = check(report, current["senders"], current["date_order"])
    system, prompt = assist_prompt.build(sample, key, spec, summary)
    run = ChatAssistRun.objects.create(
        run_id=str(uuid.uuid4()), proceeding=proceeding, source=source, ai_profile=profile,
        provider_name=profile.name, model_id=effective_model, destination=profile.destination,
        base_key=key if spec and spec.get("layout") in specs.LAYOUTS else "", masked_sample=sample,
        input_sha256=hashlib.sha256(f"{system}\n\n{prompt}".encode()).hexdigest(),
        checks={
            "current": summary, "current_key": key,
            **({"not_for_court": held} if held else {}),
            **({"reasoning_effort": effective_effort} if effective_effort else {}),
            **({"fast_mode": True} if eff_fast else {}),
        },
        requested_by=user,
    )
    _queue(run)
    return run


def _start_content(
    user,
    proceeding,
    source: ChatSource,
    profile,
    kind: str,
    *,
    model_id: str = "",
    reasoning_effort: str = "",
    fast_mode: bool = False,
) -> ChatAssistRun:
    """Questions that send real text: only chats that pass the policy for this destination are included."""
    if source.current_run_id is None:
        raise AssistError("This chat has not been read yet.")
    skip, held = _held(source, profile.destination)
    if kind == tz_hint.KIND:
        prep, skipped = tz_hint.prepare(source, skip), 0
    elif kind == name_ai.KIND:
        prep, skipped = name_ai.prepare(source, skip), 0
        if prep is None:
            raise AssistError("Every message of this chat has already been read for names.")
    else:
        others = [s for s in visible.sources(proceeding) if s.id != source.id and s.current_run_id]
        allowed = [s for s in others if _allowed(user, proceeding, s, profile.destination)[0]]
        if not allowed:
            raise AssistError("There are no other chats in this case that can be sent to this AI.")
        module = grouping if kind == grouping.KIND else matches
        prep, skipped = module.prepare(source, [source, *allowed]), len(others) - len(allowed)
    run = ChatAssistRun.objects.create(
        run_id=str(uuid.uuid4()), proceeding=proceeding, source=source, kind=kind, ai_profile=profile,
        provider_name=profile.name, model_id=model_id or profile.model_id, destination=profile.destination,
        masked_sample=prep["prompt"],
        input_sha256=hashlib.sha256(f"{prep['system']}\n\n{prep['prompt']}".encode()).hexdigest(),
        checks={
            **prep["checks"], "skipped_chats": skipped,
            **({"not_for_court": held} if held and kind in (tz_hint.KIND, name_ai.KIND) else {}),
            **({"reasoning_effort": reasoning_effort} if reasoning_effort else {}),
            **({"fast_mode": True} if fast_mode else {}),
        },
        requested_by=user,
    )
    _queue(run)
    return run


def _fail(run: ChatAssistRun, message: str, outcome: str = Outcome.PENDING) -> None:
    ChatAssistRun.objects.filter(id=run.id).update(status=Status.FAILED, error=message[:2000], outcome=outcome,
                                                   finished_at=timezone.now())


def execute(run_id: str) -> None:
    """Worker task. Only a queued run starts, so a repeated task does nothing."""
    from caseorg_core.ai.services import providers

    run = ChatAssistRun.objects.select_related("ai_profile", "source__version", "requested_by").filter(
        run_id=run_id).first()
    if run is None or not ChatAssistRun.objects.filter(id=run.id, status=Status.QUEUED).update(status=Status.RUNNING):
        return
    profile = run.ai_profile
    try:
        if profile is None or not profile.enabled or profile.destination != run.destination:
            raise AssistError("The AI profile for this run changed or is no longer available.")
        if not _marks_unchanged(run):
            raise AssistError("The messages marked not for court changed since you asked. Ask again.")
        effective_profile = providers.profile_with_overrides(
            profile,
            model_id=run.model_id or None,
            reasoning_effort=(run.checks or {}).get("reasoning_effort"),
            fast_mode=bool((run.checks or {}).get("fast_mode", False)),
        )
        if run.kind != KINDS[0]:
            return _execute_content(run, effective_profile)
        key = run.checks.get("current_key", "")
        system, prompt = assist_prompt.build(run.masked_sample, key, _spec_or_none(key), run.checks["current"])
        if hashlib.sha256(f"{system}\n\n{prompt}".encode()).hexdigest() != run.input_sha256:
            raise AssistError("The format rules changed since you asked. Ask again.")
        answer = _ask(effective_profile, system, prompt)
        reply = assist_prompt.parse_reply(answer)
        try:
            proposal, base_key, problems = assist_prompt.merge(reply, run.base_key)
        except specs.SpecError as exc:
            ChatAssistRun.objects.filter(id=run.id).update(
                status=Status.DONE, outcome=Outcome.INVALID, reason=reply["reason"], proposal=reply["spec"],
                problems=[f"{k}: {v}" for k, v in exc.errors.items()][:20], finished_at=timezone.now())
            return
        result = parse.preview(run.source, spec=proposal, full=True, limit=500)
        checks = {**run.checks, "proposal": check(result["report"], result["senders"], result["date_order"])}
        outcome = Outcome.PENDING if result["report"]["found"] else Outcome.INVALID
        if outcome == Outcome.INVALID:
            problems.append("The proposed rules find no messages in this file.")
        ChatAssistRun.objects.filter(id=run.id).update(
            status=Status.DONE, outcome=outcome, base_key=base_key, proposal=proposal, reason=reply["reason"],
            problems=problems[:20], checks=checks, finished_at=timezone.now())
    except (AssistError, assist_prompt.ReplyError, providers.ProviderError) as exc:
        _fail(run, str(exc))
    except Exception:  # noqa: BLE001 - the run must end in a recorded state
        log.exception("Chat assist run %s failed", run_id)
        _fail(run, "The run stopped unexpectedly. Nothing was saved.")


def _ask(profile, system: str, prompt: str) -> str:
    from caseorg_core.ai.services import providers

    return providers.adapter_for(profile).complete(profile, system, prompt, max_tokens=MAX_TOKENS,
                                                   timeout=min(max(profile.timeout_s or 60, 120), JOB_TIMEOUT_S - 60))


def _execute_content(run: ChatAssistRun, profile) -> None:
    module = {tz_hint.KIND: tz_hint, grouping.KIND: grouping, name_ai.KIND: name_ai}.get(run.kind, matches)
    if hashlib.sha256(f"{module.SYSTEM}\n\n{run.masked_sample}".encode()).hexdigest() != run.input_sha256:
        raise AssistError("The question changed since it was logged. Ask again.")
    answer = _ask(profile, module.SYSTEM, run.masked_sample)
    if run.kind == tz_hint.KIND:
        proposal, problems, usable = tz_hint.finish(run.source, answer)
        if not usable:
            problems.append("The AI could not tell the timezone from the messages.")
    elif run.kind == name_ai.KIND:
        proposal, problems, usable = name_ai.finish(run, answer)
    elif run.kind == grouping.KIND:
        proposal, problems, usable = grouping.finish(run.source, run.checks.get("list", []), answer)
    else:
        proposal, problems, usable = matches.finish(run.source, run.checks.get("people", []), answer)
        if not proposal["matches"]:
            problems.append("The AI found no further matches.")
    ChatAssistRun.objects.filter(id=run.id).update(
        status=Status.DONE, outcome=Outcome.PENDING if usable else Outcome.INVALID, proposal=proposal,
        problems=problems[:20], finished_at=timezone.now())


def _spec_or_none(key: str) -> dict | None:
    if not key:
        return None
    try:
        return user_profiles.resolve(key)[0]
    except KeyError:
        return None


def _pending(run: ChatAssistRun) -> None:
    if run.status != Status.DONE or run.outcome != Outcome.PENDING or not isinstance(run.proposal, dict):
        raise AssistError("This proposal can't be accepted or rejected now.", 409)


@transaction.atomic
def accept(run: ChatAssistRun, user, label: str = "") -> ChatFormatProfile | None:
    """Format: keep the proposal as your copy, version 1 marked as proposed by AI. Other kinds: record it."""
    run = ChatAssistRun.objects.select_for_update().get(id=run.id)
    _pending(run)
    if run.kind != KINDS[0]:
        run.outcome, run.decided_at = Outcome.ACCEPTED, timezone.now()
        run.save(update_fields=["outcome", "decided_at"])
        return None
    spec = specs.clean(run.proposal)
    base = builtin.BUILT_IN.get(run.base_key, {}).get("label") or run.base_key
    default = f"{base} (AI proposal)" if base else "AI proposal"
    profile = ChatFormatProfile.objects.create(label=(label.strip() or default)[:120], platform=spec["platform"],
                                               derived_from=run.base_key, created_by=user)
    ChatFormatProfileVersion.objects.create(
        profile=profile, number=1, spec=spec, spec_sha256=builtin.spec_sha256(spec), created_by=user,
        note=f"Proposed by AI ({run.provider_name}, {run.model_id})"[:300], origin="ai", ai_run_id=run.run_id)
    run.outcome, run.accepted_key, run.decided_at = Outcome.ACCEPTED, profile.key, timezone.now()
    run.save(update_fields=["outcome", "accepted_key", "decided_at"])
    return profile


@transaction.atomic
def reject(run: ChatAssistRun) -> None:
    run = ChatAssistRun.objects.select_for_update().get(id=run.id)
    _pending(run)
    run.outcome, run.decided_at = Outcome.REJECTED, timezone.now()
    run.save(update_fields=["outcome", "decided_at"])


def out(run: ChatAssistRun) -> dict:
    return {
        "run_id": run.run_id, "kind": run.kind, "status": run.status, "outcome": run.outcome, "ai_profile": run.provider_name,
        "model": run.model_id, "destination": run.destination, "base_key": run.base_key,
        "masked_sample": run.masked_sample, "input_sha256": run.input_sha256, "proposal": run.proposal,
        "reason": run.reason, "problems": run.problems, "checks": run.checks, "accepted_key": run.accepted_key,
        "error": run.error, "created_at": run.created_at, "finished_at": run.finished_at,
    }

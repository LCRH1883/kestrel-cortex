"""AI suggests why a person matters: a ``person_note`` proposal that waits until somebody accepts it.

- Only the pinned on-device Qwen is asked, the one that was measured. No hosted service is, and none is shown a
  suggestion or the user's own note.
- No passage, no suggestion: without one the model is not even asked (``why_sources``), and a sentence without one is
  dropped (``why_words``). The sources are checked again when the suggestion is shown and when it is accepted.
- Words already written are never replaced. Accept fills an empty note. When there is one, the suggestion is shown
  beside it and accepting adds to it, provided the note is still the one that was shown (``yours``).
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from caseorg_core.ai.models import AiProfile, Proposal
from caseorg_core.ai.services import embedded, local_schema, local_settings, providers, sent
from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.ai.services.proposals import (
    ProposalError,
    create_proposal,
    register_proposal_handler,
    serialize_proposal,
)
from caseorg_core.cases.models import Party
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope as doc_scope
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, pks_for_uuids, uuid_for, uuid_for_pk
from caseorg_core.transcripts.services import TranscriptError

from ..analysis.models import SuggestionRun
from . import case_note, why_sources, why_words
from .models import CasePersonNote

log = logging.getLogger(__name__)
SCOPE = "person_note"
CAPABILITY = "person-note-proposals-v1"
KIND = Proposal.Kind.PERSON_NOTE
_MEASURED = embedded.MODEL_ID.partition("@")[0].casefold()
TIMEOUT_S = 600
NO_MODEL = "Turn on on-device AI in Settings, AI models, first."
NO_SOURCES = ("There is nothing to go on yet. Add them to an event that has a source, or mark their testimony in a "
              "transcript.")
NOTHING_SURE = "AI found nothing it could back up with a passage. Write it yourself."
UNREADABLE = "AI did not finish its answer. Try again."
NOT_HERE = "This person is no longer in the case."
NO_SOURCE = "A passage this rests on is no longer available in this case."
YOURS_EXISTS = "You already wrote why they matter. Your words are not replaced: use “Add to mine”."


class AskError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ asking


def _model() -> AiProfile | str | None:
    """The measured model, wherever this copy runs it: inside the app, or in a local Ollama."""
    if local_settings.enabled("facts") and embedded.available():
        return embedded.MODEL_ID
    profiles = AiProfile.objects.filter(enabled=True, destination=policy.LOCAL_AI).order_by("-is_default", "id")
    return next((p for p in profiles if local_schema.enabled(p) and p.model_id.casefold() == _MEASURED), None)


def can_ask() -> bool:
    return bool(why_words.ON) and _model() is not None


def _ask(model, person: str, passages) -> str:
    if isinstance(model, str):
        return embedded.complete(why_words.messages(person, passages), schema=why_words.SCHEMA)
    system, asked = (m["content"] for m in why_words.messages(person, passages))
    return providers.adapter_for(model).complete(model, system, asked, max_tokens=1600, json_schema=why_words.SCHEMA,
                                                 timeout=max(model.timeout_s or 60, 180))


def _sentences(model, person: str, passages) -> list[why_words.Sentence]:
    """What may be shown. Passages in English and in Korean are asked about apart, as they were measured: together, the
    English ones would be read under the Korean instructions."""
    out: list[why_words.Sentence] = []
    for language in sorted(why_words.languages(passages)):
        numbers = [n for n, p in enumerate(passages, 1) if why_words.languages([p]) == {language}]
        asked = [passages[n - 1] for n in numbers]
        kept, _ = why_words.read(_ask(model, person, asked), asked, person)
        out += [why_words.Sentence(s.text, tuple(numbers[n - 1] for n in s.passages)) for s in kept]
    while len(" ".join(s.text for s in out)) > CasePersonNote.WHY_MAX:
        out.pop()  # more than a note can hold
    return out


def _runs(proceeding, person: int):
    return SuggestionRun.objects.filter(proceeding=proceeding, scope__kind=SCOPE, scope__id=person).order_by("-id")


def pending(proceeding, person: int) -> Proposal | None:
    ids = [str(u) for pk in (person, *case_note.merged_into(person)) if (u := uuid_for_pk(Party, pk))]
    return Proposal.objects.filter(proceeding=proceeding, kind=KIND, status=Proposal.Status.PENDING,
                                   payload__person_uuid__in=ids).select_related(
        "proceeding", "run", "created_by", "reviewed_by").order_by("-id").first()


def state(user, proceeding, person: int) -> dict:
    waiting, run = pending(proceeding, person), _runs(proceeding, person).first()
    return {"can_ask": can_ask(),
            "run": {"id": run.run_id, "status": run.status, "error": run.error} if run else None,
            "suggestion": serialize_proposal(user, waiting, omit_unavailable_review=True) if waiting else None}


def start(user, proceeding, person: int) -> None:
    """Queue one reading, unless one is running or a suggestion that can still be shown waits already."""
    model = _model() if why_words.ON else None
    if model is None:
        raise AskError(NO_MODEL)
    now = state(user, proceeding, person)
    active = _runs(proceeding, person).filter(status__in=(SuggestionRun.Status.QUEUED, SuggestionRun.Status.RUNNING),
                                              created_at__gt=timezone.now() - timedelta(seconds=TIMEOUT_S))
    if now["suggestion"] or active.exists():
        return
    if not why_sources.find(user, proceeding, person):
        raise AskError(NO_SOURCES)
    profile = None if isinstance(model, str) else model
    run = SuggestionRun.objects.create(
        proceeding=proceeding, run_id=f"sg-person-{uuid.uuid4().hex[:12]}", profile=profile, created_by=user,
        destination=policy.LOCAL_AI, scope={"kind": SCOPE, "id": person})
    transaction.on_commit(lambda: _enqueue(run.run_id))


def _enqueue(run_id: str) -> None:
    from django_q.tasks import async_task

    async_task("caseorg_legal.people.why_proposals.work", run_id, task_name=f"suggestions-{run_id}-{int(time.time())}",
               timeout=TIMEOUT_S)


def work(run_id: str) -> None:
    """The worker task. Safe to call again: only a queued run is started, and it always ends in a recorded state."""
    Status, runs = SuggestionRun.Status, SuggestionRun.objects.filter(run_id=run_id)
    if not runs.filter(status=Status.QUEUED).update(status=Status.RUNNING):
        return
    run, made, error = runs.select_related("proceeding", "created_by").get(), 0, ""
    try:
        if not run.created_by.is_active:
            raise AskError("The account that asked is no longer active.")
        suggest(run.created_by, run.proceeding, run.scope["id"])
        made = 1
    except (AskError, ProposalError) as exc:
        error = str(exc)
    except (providers.ProviderError, embedded.EmbeddedInferenceError):
        error = "On-device AI did not answer. Try again."
    except Exception:  # noqa: BLE001 - the run must end in a recorded state
        log.exception("Person note run %s failed", run_id)
        error = "This stopped unexpectedly. Nothing was saved."
    runs.update(status=Status.DONE if made else Status.FAILED, error=error, created_count=made, finished_at=timezone.now())


def suggest(user, proceeding, person: int) -> Proposal:
    model, person = _model() if why_words.ON else None, case_note.person_of_case(proceeding, person)
    if model is None:
        raise AskError(NO_MODEL)
    if person is None:
        raise AskError(NOT_HERE)
    found = why_sources.find(user, proceeding, person)
    if not found:
        raise AskError(NO_SOURCES)
    given, party = found[:why_sources.MAX_PASSAGES], Party.objects.get(pk=person)
    passages = [s.passage for s in given]
    profile = AiProfile(name="On-device Qwen", model_id=model, kind="embedded", destination=policy.LOCAL_AI) \
        if isinstance(model, str) else model  # unsaved: only its name goes into the activity log
    sent.record(user, profile, "person_note", proceeding=proceeding, detail={"passages": len(passages)})
    try:
        kept = _sentences(model, party.name, passages)
    except ValueError:
        raise AskError(UNREADABLE) from None
    if not kept:
        raise AskError(NOTHING_SURE)
    numbers = sorted({n for s in kept for n in s.passages})
    with transaction.atomic():
        try:
            anchors = [given[n - 1].anchor() for n in numbers]
        except TranscriptError:
            raise AskError(NO_SOURCE) from None
        proposal = create_proposal(
            user, proceeding, kind=KIND, title=f"Why {party.name} matters"[:300], destination=policy.LOCAL_AI,
            payload={"person_uuid": str(uuid_for(party)), "why": " ".join(s.text for s in kept),
                     "sentences": [{"text": s.text, "sources": [numbers.index(n) for n in s.passages]} for s in kept],
                     "source_uuids": [str(uuid_for(a)) for a in anchors], "read": len(given), "of": len(found)},
            citations=[{"anchor_id": a.pk} for a in anchors], provider_name=profile.name, model_id=profile.model_id)
        # A passage's number is another one on another copy of the case: ``source_uuids`` finds it there.
        proposal.citations = [{k: v for k, v in c.items() if k != "anchor_id"} for c in proposal.citations]
        proposal.save(update_fields=["citations"])
    return proposal


# ------------------------------------------------------------------ showing and accepting


def _validate(user, proceeding, payload, *, destination, privilege_override=None) -> dict:
    """Only ``suggest`` makes these. An agent or a hosted model cannot."""
    if destination != policy.LOCAL_AI or not payload.get("source_uuids") or not payload.get("sentences"):
        raise ProposalError("Only on-device AI may suggest why a person matters, and only from named passages.")
    return payload


def _person(proposal) -> int | None:
    try:
        pk = pk_for_uuid(Party, uuid.UUID(str(proposal.payload.get("person_uuid"))))
    except ValueError:
        return None
    return case_note.person_of_case(proposal.proceeding, pk) if pk else None


def _anchors(user, proposal) -> list[Anchor] | None:
    """The passages, in order; None when there is none or one of them may not be read here any more."""
    try:
        wanted = [uuid.UUID(str(u)) for u in proposal.payload.get("source_uuids") or []]
    except ValueError:
        return None
    here = pks_for_uuids(Anchor, wanted)
    visible = Anchor.objects.filter(pk__in=here.values(), version__in=doc_scope.all_visible_versions(
        proposal.proceeding)).select_related("version__evidence_item").in_bulk()
    anchors = [visible.get(here.get(u)) for u in wanted]
    if not anchors or len(anchors) != len(proposal.citations) or not all(
            a and ai_scope.is_anchor_allowed(user, a, proposal.proceeding, policy.UI) for a in anchors):
        return None
    return anchors


def _render(user, proposal, destination):
    person = _person(proposal)
    anchors = _anchors(user, proposal) if person and destination == policy.UI else None
    if anchors is None:
        return {}, [], True, ""
    stored = proposal.payload
    shown = {k: stored.get(k) for k in ("why", "sentences", "read", "of")} | {"person_id": person}
    if proposal.status == Proposal.Status.PENDING:
        shown["yours"] = case_note.payload(proposal.proceeding, person)["text"]
    citations = [{**c, "label": a.version.evidence_item.label, "anchor_id": a.pk}
                 for c, a in zip(proposal.citations, anchors, strict=True)]
    return shown, citations, False, ""


def _accept_review(user, proposal, payload):
    person = _person(proposal)
    if person is None:
        raise ProposalError(NOT_HERE, 409)
    if _anchors(user, proposal) is None:
        raise ProposalError(NO_SOURCE, 403)
    why, yours = payload.get("why"), payload.get("yours") or ""
    if not isinstance(why, str) or not isinstance(yours, str) or not why.strip():
        raise ProposalError("Write something, or dismiss the suggestion.")
    why = why.strip()
    if not yours and case_note.payload(proposal.proceeding, person)["text"]:
        raise ProposalError(YOURS_EXISTS, 409)
    try:
        case_note.save(proceeding=proposal.proceeding, person=person, was=yours, user=user,
                       why=f"{yours}\n\n{why}" if yours else why)
    except case_note.NoteError as exc:
        raise ProposalError(str(exc), exc.status) from exc
    note = CasePersonNote.objects.select_related("party").get(proceeding=proposal.proceeding, party_id=person)
    summary = {"label": note.party.name}
    return {**proposal.payload, "why": why}, (note._meta.label, str(uuid_for(note)), summary), summary


def _accept(*_args, **_kwargs):
    raise ProposalError("Open this suggestion again.", 409)  # ``_accept_review`` always answers first


def _result(proposal) -> str:
    return str(_person(proposal) or "")  # the note is shown with the person


def needs_capability(change: dict) -> bool:
    return change.get("model") == Proposal._meta.label and (change.get("fields") or {}).get("kind") == KIND


def register() -> None:
    register_proposal_handler(KIND, validate=_validate, accept=_accept, accept_review=_accept_review,
                              render_review=_render, resolve_review_result=_result)

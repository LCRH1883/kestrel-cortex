"""Find in the order: an AI job that reads one order and suggests what it requires.

``start`` records a queued ``SuggestionRun`` (scope kind ``order_terms``) for one order this case may read, and the
suggestion-run worker calls ``execute``. The app's built-in on-device model is asked, or else a local Ollama that has the
measured model; the question is always the one that was measured. The order's text is read for local AI, through the
same scope and policy checks as AI questions, so a sealed, privileged or restricted order never leaves. AI only says
which paragraphs require something (``term_asking``); the words, page, date and person come from the order itself
(``order_reading``). ``ON`` says which models may be asked; while it is empty nothing is read. Each one becomes a pending ``requirement`` proposal. Nothing is listed, counted, dated or sent to a
calendar until a person accepts it (``proposal_handlers``).
"""

from __future__ import annotations

import copy
import uuid

from django.db import transaction

from caseorg_core.ai.models import AiProfile, Proposal
from caseorg_core.ai.services import embedded, item_text, left_out, local_settings, providers, sent
from caseorg_core.ai.services.proposals import ProposalError, create_proposal, review_batch
from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.name_rejections import dictionary
from caseorg_core.cases.roles import counted
from caseorg_core.citations.quote_check import normalise
from caseorg_core.sync.identity import uuid_for

from . import order_reading as reading, pinpoints, term_asking, term_screening
from .models import OrderTerm

# The models that may read an order. A model goes in only after it has passed a blind set within the limits in
# tests/fixtures/order-terms/README.md, a set by somebody who has not seen this code. The result belongs to the model:
# that set measures "qwen3.5:4b-q4_K_M" on this computer (tests/integration/qualify_order_terms.py), so passing it lets
# in that one and no other, and online services never. It is asked the same way there and here (``put_question``).
# term_screening applies the shared exclusion for text addressed to AI before any question is sent.
ON: frozenset[str] = frozenset()
SCOPE = "order_terms"
MAX_CHARS = 80_000
MAX_PASSAGES = 400
MAX_QUESTION = 16_000  # characters of paragraphs in one question, so that it fits what the built-in model can read
BUILT_IN = "embedded"  # the ``kind`` of the app's own model, which has no saved AI profile
OFF = "Finding what an order requires is not turned on yet. Add it by hand."
NO_MODEL = "This needs on-device AI. Turn it on in Settings, AI models, first."
FIXED = "AI is asked one fixed question about an order. Only the order can be chosen."
NO_ANSWER = "On-device AI did not answer. Try again."
NOT_FOUND = "No such order in this case."
NO_FILE = "This order has no file, so there is nothing for AI to read."
NO_TEXT = "There is no readable text in this order for AI to look at."


def _error(message: str, status: int = 400, code: str = "invalid"):
    from caseorg_legal.analysis.services.suggestion_runs import RunError

    return RunError(message, status, code)


def _built_in() -> AiProfile | None:
    """The app's own model, when it is turned on here and was measured. Unsaved: it only says what was asked, and where."""
    if embedded.MODEL_ID.split("@")[0] in ON and local_settings.enabled("facts") and embedded.available():
        return AiProfile(name="On-device Qwen", kind=BUILT_IN, model_id=embedded.MODEL_ID,
                         destination=AiProfile.Destination.LOCAL_AI)
    return None


def _may_ask(profile: AiProfile | None) -> bool:
    return (profile is not None and profile.enabled and profile.kind == AiProfile.Kind.LOCAL_OLLAMA
            and profile.destination == AiProfile.Destination.LOCAL_AI and profile.model_id in ON)


def _model() -> AiProfile | None:
    """What reads an order here: the built-in model, else a local Ollama profile with a measured model."""
    if not ON:
        return None
    return _built_in() or next((p for p in AiProfile.objects.filter(enabled=True) if _may_ask(p)), None)


def offered() -> dict | None:
    """For the screen: what would read the order. None: the screen does not offer it."""
    model = _model()
    return {"name": model.name, "built_in": model.kind == BUILT_IN} if model else None


def put_question(model: AiProfile, system: str, prompt: str, schema: dict) -> str:
    """Ask the model one question. The measuring script asks through this too."""
    if model.kind == BUILT_IN:
        try:
            return embedded.complete([{"role": "system", "content": system}, {"role": "user", "content": prompt}], schema=schema)
        except embedded.EmbeddedInferenceError:
            raise providers.ProviderError(NO_ANSWER) from None
    asked = copy.copy(model)
    asked.reasoning_effort = ""  # as measured, whatever the profile is set to for other work
    return providers.adapter_for(asked).complete(asked, system, prompt, max_tokens=1600, json_schema=schema,
                                                 timeout=max(asked.timeout_s or 60, 180))


def ask_about(units: list[reading.Unit], model: AiProfile, read_json) -> term_asking.Answer:
    """``term_asking.ask``, with fewer paragraphs in a question when they are very long."""
    out, start = term_asking.Answer(), 0
    while start < len(units):
        end, size = start, 0
        while end < len(units) and end - start < term_asking.BATCH and (end == start or size + len(units[end].words) <= MAX_QUESTION):
            size += len(units[end].words)
            end += 1
        part = term_asking.ask(units[start:end], lambda *question: put_question(model, *question), read_json)
        out.chosen |= {start + position: sentence for position, sentence in part.chosen.items()}
        out.refused += part.refused
        out.unanswered += part.unanswered
        start = end
    return out


def _order(proceeding: Proceeding, version_id):
    """A made order this case may read, with a file. Drafts and hidden orders are simply not found."""
    if isinstance(version_id, bool) or not str(version_id or "").isdigit():
        raise _error("Choose the order to read.")
    version = (pinpoints.order_versions(proceeding).filter(id=int(version_id))
               .select_related("family", "document_version__evidence_item").first())
    if version is None:
        raise _error(NOT_FOUND, 404, "not_found")
    if version.document_version_id is None:
        raise _error(NO_FILE, 409, "empty_source")
    return version


def order_text(user, proceeding: Proceeding, version, destination: str) -> tuple[list[tuple[int, str]], bool]:
    """The order's permitted text as [(page, text)] in reading order, and whether all of it fitted."""
    label = version.document_version.evidence_item.label
    found = item_text.gather(user, proceeding, [label], destination, max_passages=MAX_PASSAGES, max_chars=MAX_CHARS,
                             version_ids={label: version.document_version_id})
    pages: list[tuple[int, str]] = []
    block, end = None, 0
    for p in found.passages:
        text = p["quote"]
        if p["block_id"] == block and p["offset"] == end and pages:
            pages[-1] = (pages[-1][0], pages[-1][1] + text)
        elif pages and pages[-1][0] == p["page"] and p["block_id"] != block and p["offset"] == 0:
            pages[-1] = (p["page"], f"{pages[-1][1]}\n{text}")
        else:
            pages.append((p["page"], text))
        block, end = p["block_id"], p["offset"] + len(text)
    return pages, found.complete


def people_of(proceeding: Proceeding) -> list[reading.Person]:
    rows = counted(proceeding.parties.exclude(status="removed")).values_list("id", "party_id", "role")
    return [reading.Person(*row) for row in rows]


def start(proceeding: Proceeding, user, *, version_id, other=()):
    """``other``: whatever else was sent, such as instructions or another model. Refused, so nobody thinks it was used."""
    from caseorg_legal.analysis.models import SuggestionRun
    from caseorg_legal.analysis.services.suggestion_runs import enqueue

    if not ON:
        raise _error(OFF, 409, "off")
    if other:
        raise _error(FIXED)
    model = _model()
    if model is None:
        raise _error(NO_MODEL, 409, "no_model")
    version = _order(proceeding, version_id)
    # The register's own number, not the order's name: the list of runs is not checked against who may read what.
    run = SuggestionRun.objects.create(
        proceeding=proceeding, run_id=f"sg-order-{uuid.uuid4().hex[:12]}", profile=model if model.pk else None,
        destination=model.destination, scope={"kind": SCOPE, "id": version.id, "model": model.model_id}, created_by=user)
    sent.record(user, model, "find_order_terms", proceeding=proceeding, run_id=run.run_id, detail={"scope": SCOPE})
    transaction.on_commit(lambda: enqueue(run.run_id))
    return run


def _known(proceeding: Proceeding, version, source_uuid: str) -> set[str]:
    """Words of this order already in the list or waiting for a decision."""
    listed = OrderTerm.objects.filter(pinpoints.of_case(proceeding, "determination__"), source_version=version)
    waiting = Proposal.objects.filter(proceeding=proceeding, kind=Proposal.Kind.REQUIREMENT,
                                      status=Proposal.Status.PENDING, payload__source_uuid=source_uuid)
    return {normalise(words) for words in [*listed.values_list("exact_text", flat=True),
                                           *waiting.values_list("payload__words", flat=True)] if words}


def execute(run) -> dict:
    """Read, ask, check and propose. Returns the run's scope with the proposals it made."""
    from caseorg_legal.analysis.services.suggestion_runs import _candidates_from_text

    if not ON:  # queued before it was turned off
        raise _error(OFF, 409, "off")
    scope = dict(run.scope)
    # Only the model the run was recorded and logged with. Another one is not taken in its place.
    model = _built_in() if scope.get("model") == embedded.MODEL_ID else run.profile if _may_ask(run.profile) else None
    if model is None or model.model_id != scope.get("model") or model.destination != run.destination:
        raise _error(NO_MODEL, 409, "no_model")
    user, proceeding, destination = run.created_by, run.proceeding, run.destination
    version = _order(proceeding, scope.get("id"))
    pages, complete = order_text(user, proceeding, version, destination)
    if not pages:
        raise _error(NO_TEXT, 409, "empty_source")
    units, skipped = term_screening.for_model(pages)
    scope["partly_read"] = int(not complete or bool(skipped))
    if skipped:
        original = version.document_version
        scope["left_out"] = left_out.places([
            {"label": original.evidence_item.label, "version": original.number, "page": page,
             "anchor_id": None} for page in skipped
        ])
    if len(units) > term_asking.MAX_ASKED:
        units, scope["partial"] = units[: term_asking.MAX_ASKED], True
    answer = ask_about(units, model, _candidates_from_text)
    source_uuid = str(uuid_for(version))
    known, names, people = _known(proceeding, version, source_uuid), dictionary(proceeding).index, people_of(proceeding)
    by_id = {p.id: p for p in proceeding.parties.select_related("party")}
    made, refused = [], answer.refused + answer.unanswered
    with review_batch():  # the order's text is read again once, after AI has answered
        for position in sorted(answer.chosen):
            unit = units[position]
            if normalise(unit.words) in known:
                continue
            due = reading.due(unit.words)
            bound = by_id.get(reading.who(unit.words, names, people, unit.ordered))
            basis = "court" if due.day else "" if due.ask else "none"
            try:
                proposal = create_proposal(
                    user, proceeding, kind=Proposal.Kind.REQUIREMENT,
                    title=reading.short(answer.chosen[position], unit.words, names),
                    payload={
                        "source_uuid": source_uuid, "page": unit.page, "paragraph": unit.paragraph, "words": unit.words,
                        "party_uuid": str(uuid_for(bound)) if bound else "", "due_date": due.day, "due_basis": basis,
                        "starts": due.starts,
                    },
                    citations=[{"label": version.document_version.evidence_item.label,
                                "version": version.document_version.number, "page": page, "quote": text[:500]}
                               for page, text in unit.parts],
                    provider_name=model.name, model_id=model.model_id, destination=destination)
            except ProposalError:
                refused += 1
                continue  # e.g. the order was sealed while the model was answering
            known.add(normalise(unit.words))
            made.append(proposal.id)
    if refused:
        scope["unverified"] = refused
    scope["proposals"] = made
    return scope

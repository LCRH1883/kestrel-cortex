"""Suggested edits to a Word draft (proposal kind ``draft_edits``): checked, then written as tracked changes.

The payload is ``{"draft": <id>, "draft_title": ..., "revision": <number AI read>, "edits": [{"find", "replace",
"reason"}]}``. ``validate`` runs when the proposal is made (for the AI's destination) and again on accept (for the
UI): the draft must be a Word draft of this case that the person may still use, and each edit must be plain
one-line text. ``accept`` writes every edit that still matches the draft's current text into a new revision as
tracked changes with a comment each (``tracked_edits``); nothing is accepted on the person's behalf, and the
revision before it is kept. Edits that no longer match are skipped and reported; when none match, nothing is saved.

The handler functions import ``ProposalError`` when called, because ``ai.services.proposals`` imports this module.
"""

from __future__ import annotations

import hashlib
import json

from django.db import transaction
from django.utils import timezone

from caseorg_core.citations.quote_words import fold

from . import policy as draft_policy
from . import services, tracked_edits, wordfile
from .models import DocumentSourceLink, WorkingDocument, WorkingRevision

MAX_EDITS = 20
MAX_REASON = 600


def _error(message: str, status: int = 400):
    from caseorg_core.ai.services.proposals import ProposalError  # noqa: PLC0415 - see the module note

    return ProposalError(message, status)


def _draft(proceeding, value) -> WorkingDocument:
    try:
        draft_id = int(value)
    except (TypeError, ValueError):
        raise _error("The draft is missing.") from None
    doc = WorkingDocument.objects.filter(pk=draft_id, proceeding=proceeding).select_related("head").first()
    if doc is None or doc.head is None:
        raise _error("That draft is not in this case.", 404)
    if doc.format != WorkingDocument.Format.DOCX:
        raise _error("Suggested edits are written as tracked changes, so they need a Word draft.")
    if doc.archived_at is not None:
        raise _error("That draft is archived. Restore it first.", 409)
    return doc


def review_states(user, proceeding, proposals):
    """Map each edit proposal to (withhold details, reason acceptance is blocked)."""
    targets = {}
    for proposal in proposals:
        data = proposal.payload or {}
        targets[proposal.pk] = (data.get("draft"), data.get("revision"))
    ids = {doc for doc, _ in targets.values() if type(doc) is int and 0 < doc < 2**63}
    numbers = {rev for _, rev in targets.values() if type(rev) is int and 0 < rev < 2**31}
    revisions = WorkingRevision.objects.filter(
        document__proceeding=proceeding, document_id__in=ids, number__in=numbers,
    ).select_related("document__head").defer("text", "search_text", "document__head__text", "document__head__search_text")
    originals = {(r.document_id, r.number): r for r in revisions}
    evaluator = draft_policy.Evaluator(user, proceeding)
    states = {}
    for pk, (doc_id, number) in targets.items():
        original = originals.get((doc_id, number)) if type(doc_id) is int and type(number) is int else None
        doc = original.document if original else None
        if (not doc or not doc.head or not evaluator.evaluate(original).sources_allowed
                or not evaluator.evaluate(doc.head).sources_allowed):
            states[pk] = (True, "The draft or one of its sources is no longer available.")
        elif doc.archived_at:
            states[pk] = (False, "Restore the archived draft before reviewing these edits.")
        elif doc.head_id != original.pk:
            states[pk] = (False, "The draft changed since the AI read it. Ask for edits again.")
        else:
            states[pk] = (False, "")
    return states


def clean_edits(raw) -> list[dict]:
    """The edits as plain one-line text; raises when there are none or any is malformed."""
    if not isinstance(raw, list) or not raw:
        raise _error("There are no edits to add.")
    if len(raw) > MAX_EDITS:
        raise _error(f"At most {MAX_EDITS} edits can be added at once.")
    out = []
    for i, e in enumerate(raw, start=1):
        if not isinstance(e, dict):
            raise _error(f"Edit {i} is not readable.")
        find, replace = e.get("find"), e.get("replace", "")
        if not isinstance(find, str) or not find.strip() or not isinstance(replace, str):
            raise _error(f"Edit {i} needs the words to change.")
        if len(find) > tracked_edits.MAX_TEXT or len(replace) > tracked_edits.MAX_TEXT:
            raise _error(f"Edit {i} is longer than {tracked_edits.MAX_TEXT} characters.")
        if "\n" in find or "\n" in replace:
            raise _error(f"Edit {i} spans more than one paragraph.")
        if find == replace:
            raise _error(f"Edit {i} does not change anything.")
        reason = " ".join(str(e.get("reason") or "").split())[:MAX_REASON]
        out.append({"find": find, "replace": replace, "reason": reason})
    return out


def validate(user, proceeding, payload, *, destination=draft_policy.UI, privilege_override=None) -> dict:
    doc = _draft(proceeding, payload.get("draft"))
    if not draft_policy.evaluate(user, proceeding, doc.head, destination).allowed:
        raise _error("This draft draws on a source that is not permitted here, so it cannot be changed.", 403)
    try:
        revision = int(payload.get("revision") or doc.head.number)
    except (TypeError, ValueError):
        revision = doc.head.number
    from caseorg_core.ai.services import left_out, left_out_text  # noqa: PLC0415 - see the module note

    # Said with the suggestion only; never written into the draft or a comment in it.
    kept_back = left_out_text.names(payload.get("left_out_text"))
    return {"draft": doc.id, "draft_title": doc.title, "revision": revision, "edits": clean_edits(payload.get("edits")),
            **({"left_out_text": kept_back, "left_out": left_out.listed(payload.get("left_out"))} if kept_back else {})}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


TOUCHES_QUOTE = "The words to change are inside a quotation from a source, so they were left as they are."
MIN_QUOTE = 12  # shorter linked quotations match ordinary words by chance


def quotes_of(revision) -> list[str]:
    """The source quotations in a draft revision, folded for comparison."""
    return [q for q in (fold(link.original_quote) for link in DocumentSourceLink.objects.filter(revision=revision))
            if len(q) >= MIN_QUOTE]


def touches_quote(find: str, quotes: list[str]) -> bool:
    """Whether the words to change are part of, or contain, a quotation from a source."""
    f = fold(find)
    return any(f in q or (len(q) <= len(f) and q in f) for q in quotes)


def accept(user, proceeding, payload) -> tuple[str, str, dict]:
    with transaction.atomic():
        doc = WorkingDocument.objects.select_for_update().get(pk=payload["draft"])
        head = doc.head
        if not head or head.number != payload["revision"] or doc.archived_at is not None:
            raise _error("The draft changed since the AI read it. Ask for edits again.", 409)
        if not draft_policy.evaluate(user, proceeding, head, draft_policy.UI).sources_allowed:
            raise _error("A source of this draft is no longer available.", 403)
        # Checked again on the draft as it is now: it may have gained a quotation since the AI read it, and
        # "Edit first" can change the words to find.
        quotes = quotes_of(head)
        edits, positions, guarded = [], [], []
        for i, e in enumerate(payload["edits"]):
            if touches_quote(e["find"], quotes):
                guarded.append({"index": i, "find": e["find"][:200], "why": TOUCHES_QUOTE})
            else:
                edits.append(tracked_edits.Edit(e["find"], e["replace"], e.get("reason", "")))
                positions.append(i)
        result = tracked_edits.apply(head.blob.path.read_bytes(), edits, timezone.now())
        unmatched = [{**s, "index": positions[s["index"]]} for s in result.skipped]
        result.applied = [positions[i] for i in result.applied]
        result.skipped = sorted(guarded + unmatched, key=lambda s: s["index"])
        if not result.applied:
            raise _error(
                ("None of the suggested edits could be added: they are inside quotations from sources or no "
                 "longer match the draft's text. " if guarded else
                 "None of the suggested edits still match the draft's text, so nothing was added. ")
                + "Ask for suggestions again.", 409,
            )
        try:
            wordfile.validate(result.data)
        except wordfile.InvalidDocx as exc:
            raise _error(f"The edits could not be written into the Word file: {exc}", 422) from exc
        key = "ai-edits-" + hashlib.sha256(
            json.dumps([head.number, payload["edits"]], sort_keys=True).encode()
        ).hexdigest()[:48]
        saved = services.save_docx(document_id=doc.id, user=user, data=result.data,
                                   parent_number=head.number, idempotency_key=key)
    note = f"Added {_plural(len(result.applied), 'tracked change')} to the draft"
    if unmatched:
        note += f"; {_plural(len(unmatched), 'edit')} no longer matched its text and {'was' if len(unmatched) == 1 else 'were'} left out"
    if guarded:
        note += f"; {_plural(len(guarded), 'edit')} inside a quotation from a source {'was' if len(guarded) == 1 else 'were'} left out"
    return (
        "drafts.WorkingDocument",
        str(doc.id),
        {"id": doc.id, "title": doc.title, "revision": saved.revision.number,
         "applied": len(result.applied), "skipped": result.skipped, "note": note + "."},
    )

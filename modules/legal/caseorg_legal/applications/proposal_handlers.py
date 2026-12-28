"""The ``requirement`` AI proposal: something an order requires, found by ``term_finder``.

Registered from ``ApplicationsConfig.ready()`` so ``core/`` never imports ``caseorg_legal.*``. A proposal holds portable
ids, so it means the same on a paired copy; the names are read again, for this reader, each time it is shown. One whose
order this case may not read now is not shown or counted at all.

Accepting makes one ``OrderTerm`` through ``terms``, under the order's recorded result or as an order made without an
application. The words must still be in the order, on the page given. A date must be written in those words, unless a
person says that they worked it out and how.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import ProposalError, register_proposal_handler, review_memo
from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.cases.roles import kept_roles
from caseorg_core.citations.quote_check import normalise
from caseorg_core.citations.services import current_run_ids
from caseorg_core.documents import scope as doc_scope
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, uuid_for, uuids_for
from caseorg_legal.court_calendar import due as due_rules

from . import order_reading as reading, pinpoints, terms
from .models import CourtDetermination, OrderTerm

CAPABILITY = "requirement-proposals-v1"
OBJECT_TYPE = OrderTerm._meta.label
DIRECT = "direct"  # recorded as an order made without an application
GONE = "This order is not available in this case."
NOT_MADE = "This order is now marked as a draft, proposed, returned or withdrawn, so nothing can be added from it."
CHANGED = "These words are no longer in the order as they were found. Reject this, or look in the order again."
CHOOSE_DATE = "Choose the date first. These words have a date that a person must read. Use Edit."
SCAN = "A scan. Letters and numbers can be misread, so check the words and the date against the page."
CHOOSE_RESULT = "Choose the result it belongs to first. Use Edit."


def needs_capability(change: dict) -> bool:
    """An older copy does not know this kind and could neither show nor decide it."""
    return (change.get("model") == Proposal._meta.label
            and (change.get("fields") or {}).get("kind") == Proposal.Kind.REQUIREMENT)


# ------------------------------------------------------------------ the case's records, read once for a whole list


def _by_uuid(rows) -> dict[str, Any]:
    uuids = uuids_for(rows)
    return {str(uuids[r.pk]): r for r in rows if r.pk in uuids}


def _orders(user, proceeding: Proceeding, destination: str) -> dict[str, Any]:
    """The orders this reader may have, by portable id: the register's rules, then the policy for the destination."""
    return review_memo(("requirement-orders", user.pk, proceeding.pk, destination), lambda: _by_uuid(
        pinpoints.readable_orders(proceeding).filter(document_version__in=policy.readable_versions(
            user, proceeding, doc_scope.all_visible_versions(proceeding), destination))
        .select_related("family", "document_version__evidence_item")))


def _made(proceeding: Proceeding) -> set[int]:
    return review_memo(("requirement-made", proceeding.pk),
                       lambda: set(pinpoints.order_versions(proceeding).values_list("id", flat=True)))


def _parties(proceeding: Proceeding) -> dict[str, ProceedingParty]:
    return review_memo(("requirement-parties", proceeding.pk),
                       lambda: _by_uuid(proceeding.parties.select_related("party")))


def _kept(proceeding: Proceeding, party_id: int | None) -> int | None:
    """The id of the kept person's role when this one is a double (``cases.roles``), else the same id."""
    kept = review_memo(("requirement-kept", proceeding.pk), lambda: kept_roles(_parties(proceeding).values()))
    return kept[party_id].pk if party_id in kept else party_id


def _results(proceeding: Proceeding) -> dict[str, CourtDetermination]:
    return review_memo(("requirement-results", proceeding.pk), lambda: _by_uuid(
        pinpoints.readable_results(proceeding).select_related("application", "order_family")))


def _listed(proceeding: Proceeding) -> set[tuple[int, str, int | None]]:
    return review_memo(("requirement-listed", proceeding.pk), lambda: {
        (version, normalise(words), _kept(proceeding, bound)) for version, words, bound in
        pinpoints.readable_terms(proceeding).filter(source_version__isnull=False)
        .values_list("source_version_id", "exact_text", "party_bound_id")})


def _text(user, proceeding: Proceeding, version, destination: str):
    from .term_finder import order_text

    return review_memo(("requirement-text", user.pk, proceeding.pk, version.pk, destination),
                       lambda: order_text(user, proceeding, version, destination)[0])


def _scanned(user, proceeding: Proceeding, destination: str) -> dict[int, set[int]]:
    """The pages whose text was read from a picture of the page, for each order's file."""
    def read():
        files = {v.document_version_id for v in _orders(user, proceeding, destination).values()}
        runs = ExtractionRun.objects.filter(pk__in=current_run_ids(files).values())
        return {file: set(pages or []) for file, pages in runs.values_list("version_id", "ocr_pages")}

    return review_memo(("requirement-scans", user.pk, proceeding.pk, destination), read)


def _result_of(proceeding: Proceeding, version, chosen: str) -> tuple[str, CourtDetermination | None]:
    """(where it goes, the result): the one chosen; else the only one recorded for this order; else the order itself,
    unless a recorded result has no document yet and could be this very order."""
    results = _results(proceeding)
    if chosen == DIRECT:
        return DIRECT, None
    if chosen:
        det = results.get(chosen)
        return (chosen, det) if det else ("", None)
    mine = [(u, det) for u, det in results.items() if det.order_family_id == version.family_id]
    if len(mine) == 1:
        return mine[0]
    if mine or any(det.order_family_id is None for det in results.values()):
        return "", None
    return DIRECT, None


# ------------------------------------------------------------------ checks


def _day(value, label: str) -> str:
    if value in (None, ""):
        return ""
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ProposalError(f"{label}: give the date as YYYY-MM-DD.") from None


def _line(value, limit: int, label: str) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        raise ProposalError(f"{label}: keep it under {limit} characters.")
    return text


def _party(proceeding: Proceeding, payload: dict) -> str:
    """The portable id of who must do it: by this copy's id when chosen from the list, by name when typed in the Inbox."""
    parties = _parties(proceeding)
    typed = str(payload.get("party_name") or "").strip().casefold()
    if "party_id" in payload:
        given = payload["party_id"]
        found = [u for u, p in parties.items() if str(p.id) == str(given)]
    elif "party_name" in payload:
        given = typed
        named = {_kept(proceeding, p.id) for p in parties.values()
                 if typed in {(n or "").casefold() for n in (p.party.display_name, p.party.name, p.party.short_name)}}
        found = [u for u, p in parties.items() if p.id in named]
    else:
        given = str(payload.get("party_uuid") or "")
        found = [given] if given in parties else []
    if given in (None, ""):
        return ""
    if len(found) != 1:
        raise ProposalError("Choose who must do it from the parties of this case, or leave it empty.")
    return found[0]


def _result_choice(proceeding: Proceeding, payload: dict) -> str:
    if "result_id" not in payload:
        chosen = str(payload.get("result_uuid") or "")
    elif payload["result_id"] in (None, ""):
        return ""
    elif str(payload["result_id"]) == "0":
        return DIRECT
    else:
        chosen = next((u for u, det in _results(proceeding).items() if str(det.id) == str(payload["result_id"])), "?")
    if chosen and chosen != DIRECT and chosen not in _results(proceeding):
        raise ProposalError("Choose a recorded result of this case.")
    return chosen


def _validate(user, proceeding: Proceeding, payload: dict[str, Any], *, destination=policy.LOCAL_AI,
              privilege_override=None) -> dict[str, Any]:
    key = str(payload.get("source_uuid") or "")
    version = _orders(user, proceeding, destination).get(key)
    if version is None:
        raise ProposalError(GONE, 404)
    if version.id not in _made(proceeding):
        raise ProposalError(NOT_MADE, 409)
    words, page = " ".join(str(payload.get("words") or "").split()), payload.get("page")
    if type(page) is not int or page < 1 or not words or len(words) > reading.MAX_WORDS:
        raise ProposalError("Give the exact words of the order and the page they are on.")
    if not reading.in_order(words, page, _text(user, proceeding, version, destination)):
        raise ProposalError(CHANGED, 409)
    day, basis = _day(payload.get("due_date"), "Due date"), str(payload.get("due_basis") or "")
    counted, note = _day(payload.get("due_counted_from"), "Counted from"), _line(payload.get("due_basis_note"), 300, "How")
    if day and basis != due_rules.Basis.WORKED_OUT:  # typed in the Inbox, where only the date is asked
        basis = due_rules.Basis.COURT.value
        if not reading.written(day, words):
            raise ProposalError("That date is not written in these words. If you worked it out, use Edit on the Applications "
                                "page and choose “I worked it out”.")
    elif not day and basis == due_rules.Basis.COURT:
        basis = ""
    try:
        due_rules.check(basis, due=date.fromisoformat(day) if day else None, note=note, allowed=terms.BASES,
                        counted_from=date.fromisoformat(counted) if counted else None)
    except ValueError as exc:
        raise ProposalError(str(exc)) from None
    out = {
        "source_uuid": key, "page": page, "paragraph": _line(payload.get("paragraph"), 30, "Paragraph"), "words": words,
        "party_uuid": _party(proceeding, payload), "due_date": day, "due_basis": basis,
        "starts": _line(payload.get("starts"), 200, "What starts the time"),
        "result_uuid": _result_choice(proceeding, payload),
    }
    extra = {"due_counted_from": counted, "due_basis_note": note, "notes": str(payload.get("notes") or "").strip()[:4000]}
    return out | {k: v for k, v in extra.items() if v}


def _accept(user, proceeding: Proceeding, payload: dict[str, Any], *, title: str) -> tuple[str, str, dict]:
    version = _orders(user, proceeding, policy.UI)[payload["source_uuid"]]
    if not payload["due_basis"]:
        raise ProposalError(CHOOSE_DATE, 409)
    where, det = _result_of(proceeding, version, payload["result_uuid"])
    if not where:
        raise ProposalError(CHOOSE_RESULT, 409)
    party = _parties(proceeding).get(payload["party_uuid"])
    if (version.id, normalise(payload["words"]), party and _kept(proceeding, party.id)) in _listed(proceeding):
        raise ProposalError("This is already in the list of what the orders require.", 409)
    summary = " ".join(title.split())
    data = {
        "exact_text": payload["words"], "summary": "" if summary == payload["words"] else summary[:240],
        "source_version_id": version.id, "source_page": payload["page"], "source_paragraph": payload["paragraph"],
        "party_bound_id": party and party.id, "due_date": payload["due_date"] or None, "due_basis": payload["due_basis"],
        "due_counted_from": payload.get("due_counted_from") or None, "due_basis_note": payload.get("due_basis_note", ""),
        "trigger_event": payload["starts"], "notes": payload.get("notes", ""),
    }
    try:
        term = terms.add(det, user, data) if det else terms.add_without_application(proceeding, user, data)
    except ValueError as exc:
        raise ProposalError(str(exc)) from None
    return OBJECT_TYPE, str(uuid_for(term)), {"label": pinpoints.order_name(term), "place": pinpoints.pinpoint_label(term)}


# ------------------------------------------------------------------ shown


def _render(user, proposal: Proposal, destination: str):
    """(payload, citations, withheld, refusal reason): the names and places as this reader may see them now."""
    stored, proceeding = proposal.payload or {}, proposal.proceeding
    version = _orders(user, proceeding, destination).get(str(stored.get("source_uuid") or ""))
    if version is None:
        return {}, [], True, GONE
    dv = version.document_version
    party = _parties(proceeding).get(stored.get("party_uuid") or "")
    if party:
        party = next(p for p in _parties(proceeding).values() if p.id == _kept(proceeding, party.id))
    where, det = _result_of(proceeding, version, stored.get("result_uuid") or "")
    pending = proposal.status == Proposal.Status.PENDING
    choose = [name for name, missing in (("the date", not stored.get("due_basis")),
                                         ("the result it belongs to", not where)) if missing and pending]
    payload = {
        **stored,
        "party_name": party.party.display_name if party else "",
        "order": version.family.display_label,
        "goes_under": (det.application.title if det and det.application_id
                       else "The order itself, made without an application" if where else ""),
        "still_to_choose": choose,
        # For the app only: this copy's own numbers.
        "order_id": version.id, "party_id": party.id if party else None, "result_id": det.id if det else 0 if where else None,
    }
    citations = [{**c, "label": dv.evidence_item.label, "version": dv.number}
                 for c in proposal.citations or [] if isinstance(c, dict)]
    if pending and _scanned(user, proceeding, destination).get(dv.id, set()) & {c.get("page") for c in citations}:
        payload = {"read_from": SCAN, **payload}  # first, so that the Inbox shows it without scrolling
    return payload, citations, False, "" if version.id in _made(proceeding) else NOT_MADE


def _result(proposal: Proposal) -> str:
    """The requirement on this copy, while it exists and may be read."""
    try:
        pk = pk_for_uuid(OrderTerm, UUID(proposal.created_object_id))
    except ValueError:
        return ""
    return str(pk) if pk and pinpoints.readable_terms(proposal.proceeding).filter(pk=pk).exists() else ""


def register() -> None:
    register_proposal_handler(Proposal.Kind.REQUIREMENT, validate=_validate, accept=_accept, wants_title=True,
                              render_review=_render, resolve_review_result=_result)

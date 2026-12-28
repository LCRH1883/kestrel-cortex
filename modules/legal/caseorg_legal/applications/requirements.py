"""What the court's orders tell someone to do, for the whole case.

A requirement is an ``OrderTerm`` people entered: an operative term or direction that names who must do it, a date,
what starts the time, or a task. Everything here only reads. "Overdue" means that the date passed and nobody recorded
the term as done; it says nothing about whether the order was obeyed.
"""

from __future__ import annotations

from django.db.models import F, Q
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_legal.register import operative
from caseorg_legal.register.models import DocumentFamilyVersion, ProceduralEvent
from caseorg_legal.register.visibility import permitted_pleading_versions

from . import pinpoints
from .models import OrderTerm
from .terms import DONE, GONE, NOT_WRITTEN_YET

Status, VersionStatus = OrderTerm.Status, DocumentFamilyVersion.Status

ON_HOLD = frozenset({Status.STAYED})
_ORDERS = Q(kind__in=(OrderTerm.Kind.OPERATIVE_TERM, OrderTerm.Kind.DIRECTION))
_ASKS_SOMETHING = (Q(party_bound__isnull=False) | Q(due_date__isnull=False) | ~Q(trigger_event="")
                   | Q(linked_task__isnull=False))

_MARKED = {
    VersionStatus.WITHDRAWN: "The order is marked withdrawn. Check this.",
    VersionStatus.RETURNED: "The order is marked returned by the registry. Check this.",
    VersionStatus.DRAFT: "The order is marked as a draft. Check this.",
    VersionStatus.PROPOSED: "The order is marked as proposed. Check this.",
}
ENDED = "The order is marked as no longer in force. Check this."
NEWER = "A newer version of this order exists. Check the wording."
LOOP = "This and a later requirement are each recorded as changing the other. Check them."


def _rows(proceeding: Proceeding):
    return (
        pinpoints.readable_terms(proceeding).filter(_ORDERS)
        .select_related("determination__application", "determination__order_family", "party_bound__party", "linked_task",
                        "compliance_family", "source_version__family", "source_version__document_version__evidence_item")
        .order_by(F("due_date").asc(nulls_last=True), "determination__application_id", "determination_id",
                  "term_number", "id")
    )


def _circled(proceeding: Proceeding) -> set[int]:
    """Terms that lead back to themselves through ``changed_by``. Neither may silence the other."""
    links = dict(OrderTerm.objects.filter(pinpoints.of_case(proceeding, "determination__"), changed_by__isnull=False)
                 .values_list("id", "changed_by_id"))
    found = set()
    for start in links:
        step, seen = links[start], set()
        while step in links and step not in seen and step != start:
            seen.add(step)
            step = links[step]
        if step == start:
            found.add(start)
    return found


def live_terms(proceeding: Proceeding):
    """The requirements of this case's orders that still have to be met, soonest date first, those without a date last.

    A queryset of ``OrderTerm``, so callers may filter it further (``due_date__isnull=False`` for a list of dates). The
    application (none for an order made without one), the person bound, the task and the order are already loaded.

    - Only orders this case may read. The others are simply absent; never count or mention them.
    - Only operative terms and directions that name a person, a date, what starts the time, or a task.
    - Left out: done (complied, satisfied), on hold (stayed), and changed, which means that a later order is recorded
      as having taken the term's place (``changed_by``), or that it is marked replaced or set aside.
    - Still in: a term merely marked "varied" or "extended", because nothing records which order did it or that this
      one stopped counting; one under appeal; and one whose breach is alleged.
    - Still in: a term whose order was later marked withdrawn. A duty never disappears by itself; ``case_requirements``
      gives the words that tell the user to check it.
    - Still in: terms recorded as changing each other in a circle, which only a sync between two computers can make.
    - A date in the past does not take a term out.
    """
    changed = (Q(changed_by__isnull=False) | Q(status__in=GONE)) & ~Q(pk__in=_circled(proceeding))
    return _rows(proceeding).filter(_ASKS_SOMETHING).exclude(status__in=DONE | ON_HOLD).exclude(changed)


def _warning(term: OrderTerm, states: dict, readable: dict[int, DocumentFamilyVersion]) -> str | None:
    """What to check about the order, never hinting at a version or document this case may not read."""
    version = term.source_version
    family_id = version.family_id if version else term.determination.order_family_id
    if family_id is None:
        return None
    shown = version or next((v for v in readable.values() if v.family_id == family_id and v.is_current), None)
    if shown is not None and shown.status in _MARKED:
        return _MARKED[shown.status]
    state = states.get(family_id)
    if state is None:
        return None
    ended = state.ended
    if ended is not None and (ended.family_version_id is None or ended.family_version_id in readable):
        return _MARKED[VersionStatus.WITHDRAWN] if ended.event_kind == ProceduralEvent.Kind.WITHDRAWN else ENDED
    if version and state.last and state.last.id in readable and operative.standing(version, state) == "replaced":
        return NEWER
    return None


def _state(term: OrderTerm, circled: set[int]) -> str:
    """As ``live_terms`` sorts them: what is not done, on hold or changed is open."""
    if term.status in DONE:
        return "done"
    if (term.changed_by_id or term.status in GONE) and term.id not in circled:
        return "changed"
    return "on_hold" if term.status in ON_HOLD else "open"


def _iso(day):
    return day.isoformat() if day else None


def _application(det) -> dict | None:
    """None for an order made without an application."""
    return {"id": det.application_id, "title": det.application.title} if det.application_id else None


def _payload(term: OrderTerm, *, today, reader, warning, hidden: set[int], state: str, later: OrderTerm | None) -> dict:
    det, version, bound, task = term.determination, term.source_version, term.party_bound, term.linked_task
    order = version.family if version else det.order_family
    proof = term.compliance_family if term.compliance_family_id not in hidden else None
    return {
        "id": term.id,
        "application": _application(det),
        "order_name": pinpoints.order_name(term),
        "order": {"family_id": order.id, "label": order.display_label} if order else None,
        "determination_id": term.determination_id,
        "term_number": term.term_number,
        "kind": term.kind,
        "text": term.exact_text,
        "summary": term.summary,
        "place": {
            "version_id": term.source_version_id, "page": term.source_page, "paragraph": term.source_paragraph, "reader": reader,
            "missing": version is None or not (term.source_page or term.source_paragraph.strip()),
            "warning": warning,
        },
        "bound": {"id": bound.id, "name": bound.party.display_name, "side": bound.side} if bound else None,
        "due_date": _iso(term.due_date),
        "due_basis": term.due_basis,
        "due_basis_note": term.due_basis_note,
        "due_counted_from": _iso(term.due_counted_from),
        "trigger_event": term.trigger_event,
        "status": term.status,
        "status_label": term.get_status_display(),
        "state": state,
        "overdue": state == "open" and term.due_date is not None and term.due_date < today,
        "done_on": _iso(term.done_on),
        # Only a later requirement this case may read is named; otherwise the state's own word stands alone.
        "changed_by": later and later.id,
        "notes": term.notes,
        "proof": {"family_id": proof.id, "title": proof.display_label} if proof else None,
        "task": {"id": task.id, "title": task.title, "status": task.status, "status_label": task.get_status_display(),
                 "due_date": _iso(task.due_date)} if task else None,
        "source_quality": det.source_quality,
        "source_quality_label": det.get_source_quality_display(),
    }


def _asks_something(term: OrderTerm) -> bool:
    """``_ASKS_SOMETHING`` for a loaded term."""
    return bool(term.party_bound_id or term.due_date or term.trigger_event or term.linked_task_id)


def _result_name(det, hidden: set[int]) -> str:
    if det.order_family_id is None:
        return det.summary[:200] or "Order"
    return "Order" if det.order_family_id in hidden else det.order_family.display_label


def _results(proceeding: Proceeding, hidden: set[int]) -> list[dict]:
    """The recorded results a new requirement can be added to, newest first."""
    rows = (pinpoints.readable_results(proceeding).select_related("application", "order_family")
            .order_by(F("pronounced_on").desc(nulls_last=True), "-id"))
    return [{
        "id": det.id,
        "application": _application(det),
        "name": _result_name(det, hidden),
        "pronounced_on": _iso(det.pronounced_on),
        "order_family_id": None if det.order_family_id in hidden else det.order_family_id,
        "written": det.source_quality not in NOT_WRITTEN_YET,
        "source_quality_label": det.get_source_quality_display(),
    } for det in rows]


def case_requirements(proceeding: Proceeding) -> dict:
    """Every requirement of the case, and apart from them the terms that name no person or date, so none is lost."""
    today = timezone.localdate()
    terms = list(_rows(proceeding).prefetch_related("source_version__events"))
    show_kept((terms, "party_bound"))
    families = {t.source_version.family_id if t.source_version else t.determination.order_family_id for t in terms} - {None}
    readable = {v.id: v for v in permitted_pleading_versions(proceeding).filter(family_id__in=families)}
    states = operative.in_force_by_family(families)
    readers = pinpoints.readers(proceeding, terms)
    hidden = pinpoints.hidden_families(proceeding)

    circled = _circled(proceeding)
    by_id = {t.id: t for t in terms}

    asked, unassigned = [], []
    for term in terms:
        warning = LOOP if term.id in circled else _warning(term, states, readable)
        row = _payload(term, today=today, reader=readers[term.id], warning=warning, hidden=hidden,
                       state=_state(term, circled), later=by_id.get(term.changed_by_id))
        (asked if _asks_something(term) else unassigned).append(row)
    return {
        "today": today.isoformat(),
        "counts": {
            **{state: sum(r["state"] == state for r in asked) for state in ("open", "on_hold", "done", "changed")},
            "overdue": sum(r["overdue"] for r in asked),
            "unassigned": len(unassigned),
        },
        "requirements": asked,
        "unassigned": unassigned,
        "results": _results(proceeding, hidden),
    }

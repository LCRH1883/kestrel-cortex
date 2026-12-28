"""Order terms: adding, changing and removing them, and the task that reminds someone of one.

An order's file and its register version are never written to. When a later order takes a term's place, the earlier
term keeps its words, date and page; only its status and ``changed_by`` are set.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from caseorg_core.cases.models import ProceedingParty
from caseorg_core.cases.roles import show_kept, shown
from caseorg_core.tasks.models import Task
from caseorg_legal.court_calendar import due

from . import pinpoints
from .fields import choice, get_family, get_party, parse_day, party_name
from .models import ApplicationRequest, CourtDetermination, OrderTerm

Status, Quality = OrderTerm.Status, CourtDetermination.SourceQuality

DONE = frozenset({Status.COMPLIED, Status.SATISFIED})
GONE = frozenset({Status.REPLACED, Status.SET_ASIDE})  # these stop a term from counting by themselves
CHANGES = GONE | {Status.EXTENDED, Status.VARIED}  # what a later order can have done to an earlier term
BASES = (due.Basis.COURT, due.Basis.WORKED_OUT, due.Basis.NONE)
_DUE = ("due_date", "due_basis", "due_basis_note", "due_counted_from")
# Results noted down before the written order arrived: there is no page to point to yet.
NOT_WRITTEN_YET = frozenset({Quality.PROVISIONAL_NOTE, Quality.CLERK_NOTE, Quality.TRANSCRIPT})
_LOADED = ("party_bound__party", "linked_task", "compliance_family", "source_version__family__doc_type")


def serialize_term(term: OrderTerm, hidden: set[int]) -> dict:
    """``hidden``: ``pinpoints.hidden_families``. A document this case may not read is not named, nor its id given."""
    proof = term.compliance_family if term.compliance_family_id not in hidden else None
    return {
        "id": term.id,
        "determination_id": term.determination_id,
        "request_id": term.request_id,
        "term_number": term.term_number,
        "kind": term.kind,
        "kind_label": term.get_kind_display(),
        "exact_text": term.exact_text,
        "party_bound_id": term.party_bound_id,
        "party_bound_name": party_name(term.party_bound),
        "due_date": term.due_date.isoformat() if term.due_date else None,
        "trigger_event": term.trigger_event,
        "status": term.status,
        "status_label": term.get_status_display(),
        "linked_task_id": term.linked_task_id,
        "linked_task_status": term.linked_task.status if term.linked_task else None,
        "compliance_family_id": proof.id if proof else None,
        "compliance_family_title": proof.display_label if proof else None,
        "notes": term.notes,
        "summary": term.summary,
        "due_basis": term.due_basis,
        "due_basis_note": term.due_basis_note,
        "due_counted_from": term.due_counted_from.isoformat() if term.due_counted_from else None,
        "done_on": term.done_on.isoformat() if term.done_on else None,
        **pinpoints.payload(term),
        "created_at": term.created_at.isoformat(),
    }


def term_payload(proceeding, term: OrderTerm) -> dict:
    """One term as it is answered after a change."""
    show_kept(([term], "party_bound"))
    return serialize_term(term, pinpoints.hidden_families(proceeding))


def _text(data: dict, name: str, limit: int, label: str) -> str:
    text = str(data[name] or "").strip()
    if len(text) > limit:
        raise ValueError(f"{label}: keep it under {limit} characters.")
    return text


def _read(proceeding, data: dict, term: OrderTerm | None = None) -> dict:
    """The plain fields a request sends for a new or an existing term, checked together. What is not sent stays."""
    out = {}
    if "exact_text" in data or term is None:
        out["exact_text"] = str(data.get("exact_text") or "").strip()
        if not out["exact_text"]:
            raise ValueError("Copy the exact words of the order.")
    if "kind" in data or term is None:
        out["kind"] = choice(data.get("kind") or OrderTerm.Kind.OPERATIVE_TERM, OrderTerm.Kind, "kind")
    if "party_bound_id" in data:
        out["party_bound"] = get_party(proceeding, data["party_bound_id"], "party_bound_id")
    if "compliance_family_id" in data:
        out["compliance_family"] = get_family(proceeding, data["compliance_family_id"], "compliance_family_id")
    if "summary" in data:
        out["summary"] = _text(data, "summary", 240, "The short sentence")
    if "trigger_event" in data:
        out["trigger_event"] = _text(data, "trigger_event", 200, "What starts the time")
    if "notes" in data:
        out["notes"] = str(data["notes"] or "").strip()
    if any(name in data for name in _DUE):
        for name in ("due_date", "due_counted_from"):
            if name in data:
                out[name] = parse_day(data[name])
        if "due_basis" in data:
            out["due_basis"] = str(data["due_basis"] or "").strip()
        if "due_basis_note" in data:
            out["due_basis_note"] = _text(data, "due_basis_note", 300, "How it was worked out")

        def now(name, empty):
            return out[name] if name in out else getattr(term, name, empty)

        due.check(now("due_basis", ""), due=now("due_date", None), counted_from=now("due_counted_from", None),
                  note=now("due_basis_note", ""), allowed=BASES)
    return {**out, **pinpoints.read(proceeding, data, term)}


def _check_kind(det: CourtDetermination, kind: str) -> None:
    """Findings and rulings are shown on their application's result, so without one there is nowhere to read them."""
    if det.application_id is None and kind not in (OrderTerm.Kind.OPERATIVE_TERM, OrderTerm.Kind.DIRECTION):
        raise ValueError("Without an application, only what an order requires can be recorded.")


def create(det: CourtDetermination, data: dict, *, number: int) -> OrderTerm:
    request = None
    if data.get("request_id") not in (None, "") and det.application_id is None:
        raise ValueError("An order made without an application answers no request.")
    if data.get("request_id") not in (None, ""):
        request = ApplicationRequest.objects.filter(application=det.application, id=data["request_id"]).first()
        if request is None:
            raise ValueError(f"term request_id {data['request_id']} does not belong to this application")
    number = int(data["term_number"]) if data.get("term_number") not in (None, "") else number
    values = _read(det.case, data)
    _check_kind(det, values.get("kind", OrderTerm.Kind.OPERATIVE_TERM))
    return OrderTerm.objects.create(determination=det, request=request, term_number=number, **values)


@transaction.atomic
def add(det: CourtDetermination, user, data: dict) -> OrderTerm:
    """A term added to a result already recorded, with what it changed and a task to check on it, if asked for."""
    if data.get("source_version_id") in (None, "") and det.source_quality not in NOT_WRITTEN_YET:
        raise ValueError("Choose the order it is written in, and give the page or paragraph.")
    number = (det.terms.aggregate(m=Max("term_number"))["m"] or 0) + 1
    term = create(det, data, number=number)
    earlier = data.get("changes")
    if earlier:
        if not isinstance(earlier, dict):
            raise ValueError("Choose the requirement this one changes.")
        old = pinpoints.readable_terms(det.case).filter(id=earlier.get("term_id")).first()
        if old is None:
            raise ValueError("Choose the requirement this one changes from this case.")
        update_term(old, {"changed_by_id": term.id, "status": earlier.get("status") or Status.REPLACED})
    if data.get("make_task"):
        create_task_for_term(term, user)
    return OrderTerm.objects.select_related(*_LOADED).get(pk=term.pk)


@transaction.atomic
def add_without_application(proceeding, user, data: dict) -> OrderTerm:
    """What an order made without an application requires. The order is recorded with its first requirement; one
    already recorded here for the same document gets this one too."""
    proceeding = type(proceeding).objects.select_for_update().get(pk=proceeding.pk)  # two at once: one record of the order
    version, name = None, str(data.get("order_name") or "").strip()[:200]
    if data.get("source_version_id") not in (None, ""):
        version = pinpoints.read(proceeding, data)["source_version"]
        det = (pinpoints.readable_results(proceeding).filter(application=None, order_family_id=version.family_id)
               .order_by("id").first())
        if det is not None:
            return add(det, user, data)
        quality = Quality.ENTERED_ORDER
    else:
        quality = choice(data.get("source_quality") or Quality.PROVISIONAL_NOTE, Quality, "source_quality")
        if quality not in NOT_WRITTEN_YET:
            raise ValueError("Choose the order it is written in, and give the page or paragraph.")
        if not name:
            raise ValueError("Give the order a name, so that it can be found when the written order arrives.")
    det = CourtDetermination.objects.create(
        proceeding=proceeding, order_family_id=version and version.family_id, source_quality=quality,
        pronounced_on=parse_day(data.get("pronounced_on")), summary="" if version else name, created_by=user)
    return add(det, user, data)


def _changer(proceeding, term: OrderTerm, value) -> OrderTerm | None:
    if value in (None, ""):
        return None
    later = pinpoints.readable_terms(proceeding).filter(id=value).first()
    if later is None:
        raise ValueError("Choose the later requirement from this case.")
    links = dict(OrderTerm.objects.filter(pinpoints.of_case(proceeding, "determination__"), changed_by__isnull=False)
                 .values_list("id", "changed_by_id"))
    step, seen = later.id, set()
    while step is not None and step not in seen:
        if step == term.id:
            raise ValueError("That requirement was itself changed by this one, so it can't be the later one.")
        seen.add(step)
        step = links.get(step)
    return later


@transaction.atomic
def update_term(term: OrderTerm, data: dict) -> OrderTerm:
    term = OrderTerm.objects.select_for_update(of=("self",)).select_related(
        "determination__application__proceeding", "determination__proceeding").get(pk=term.pk)
    proceeding = term.determination.case
    values = _read(proceeding, data, term)
    _check_kind(term.determination, values.get("kind", term.kind))

    status = choice(data["status"], OrderTerm.Status, "status") if "status" in data else term.status
    if "changed_by_id" in data:
        values["changed_by"] = later = _changer(proceeding, term, data["changed_by_id"])
        if later is not None and status not in CHANGES:
            if "status" in data:
                raise ValueError("Say what the later order did: more time, changed, replaced or set aside.")
            status = Status.REPLACED
        elif later is None and status in GONE and "status" not in data:
            status = Status.ACTIVE
    elif term.changed_by_id and status not in CHANGES:
        raise ValueError("A later order is recorded as having changed this one. Remove that first.")

    if "done_on" in data:
        done_on = parse_day(data["done_on"])
        if done_on is not None:
            if done_on > timezone.localdate():
                raise ValueError("The day it was done can't be in the future.")
            if status not in DONE:
                if "status" in data or term.changed_by_id or values.get("changed_by"):
                    raise ValueError("Only something marked as done has a day it was done.")
                status = Status.COMPLIED
        values["done_on"] = done_on
    elif status not in DONE and term.done_on and values.get("changed_by", term.changed_by) is None:
        values["done_on"] = None  # opened again, so the day no longer holds
    if status != term.status:
        values["status"] = status

    old_due = term.due_date
    for field, value in values.items():
        setattr(term, field, value)
    if values:
        pinpoints.check_linked(term)
        term.save(update_fields=list(values))
    task = term.linked_task
    if task is not None and term.due_date != old_due and task.is_open and task.due_date == old_due:
        task.due_date = term.due_date  # it still had the order's date, so nobody chose another
        task.save(update_fields=["due_date", "updated_at"])
    return OrderTerm.objects.select_related(*_LOADED).get(pk=term.pk)


@transaction.atomic
def remove(term: OrderTerm) -> None:
    """Takes out a term entered by mistake. Its task stays, because someone may be working on it. An order recorded
    without an application exists only for what it requires, so it goes with its last term."""
    if term.ruling_links.exists():
        raise ValueError("This is on a proof map. Remove its links on the map first.")
    if term.changes.exists():
        raise ValueError("An earlier requirement says that this one changed it. Remove that first.")
    det = term.determination
    term.delete()
    if det.application_id is None and not det.terms.exists():
        det.delete()


@transaction.atomic
def create_task_for_term(term: OrderTerm, user, data: dict | None = None) -> tuple[Task, OrderTerm, bool]:
    term = OrderTerm.objects.select_for_update(of=("self",)).select_related(
        "determination__application__proceeding",
        "determination__proceeding",
        "determination__order_family",
        "source_version__family",
        "party_bound__party",
        "request__claim",
        "linked_task",
        "compliance_family",
    ).get(pk=term.pk)

    if term.linked_task is not None:
        return term.linked_task, term, False

    app_id, proceeding = term.determination.application_id, term.determination.case
    data = data or {}
    # Someone else's duty is ours only to check on, so nobody is assigned until a person chooses.
    bound = shown(term.party_bound)
    ours = bound is not None and bound.side == ProceedingParty.Side.OURS
    custom_title = str(data.get("title", "")).strip()
    if custom_title:
        title = custom_title[:300]
    else:
        what = term.summary or term.exact_text.strip().splitlines()[0][:200]
        title = (f"Order term {term.term_number}: {what}" if ours or bound is None
                 else f"Check that {party_name(bound)} has done this: {what}")[:300]

    claim_local_id = term.request.claim.local_id if term.request and term.request.claim else ""
    task = Task.objects.create(
        proceeding=proceeding,
        title=title,
        description=term.exact_text,
        due_date=term.due_date,
        assignee=party_name(bound)[:120] if ours else "",
        source_kind="order_term",
        source_label=f"{pinpoints.belongs_to(term)[:180]} · Term {term.term_number}",
        source_url=f"/c/{proceeding.code}/applications/{app_id}" if app_id else pinpoints.term_url(proceeding.code, term),
        claim_local_id=claim_local_id,
        created_by=user,
    )
    term.linked_task = task
    term.save(update_fields=["linked_task"])
    return task, term, True


def serialize_task(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "assignee": task.assignee,
        "source_kind": task.source_kind,
        "source_label": task.source_label,
        "source_url": task.source_url,
        "claim_local_id": task.claim_local_id,
    }

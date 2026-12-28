"""Review handlers for agent-proposed tasks and chronology events."""

from datetime import date
from uuid import UUID

from caseorg_core.ai.models import Proposal
from caseorg_core.chronology.models import Event, EventAccount, Precision
from caseorg_core.citations.anchor_match import same_passage
from caseorg_core.citations.models import Anchor
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, uuid_for
from caseorg_core.tasks.models import Task

from .proposals import ProposalError, check_anchor_permitted, register_proposal_handler


def _text(value, *, label, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ProposalError(f"Enter {label} of at most {limit} characters.")
    return value.strip()


def _date(value):
    if value is None or value == "":
        return None
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return value
    except (TypeError, ValueError):
        pass
    raise ProposalError("Enter a date in YYYY-MM-DD format or leave it blank.")


def _validate_task(user, proceeding, payload, **_):
    priority = payload.get("priority", Task.Priority.NORMAL)
    if priority not in Task.Priority.values:
        raise ProposalError("Choose an existing task priority.")
    return {
        "description": _text(payload.get("description", ""), label="a task description", limit=4000),
        "priority": priority,
        "due_date": _date(payload.get("due_date")),
    }


def _accept_task(user, proceeding, payload, *, title):
    task = Task.objects.create(proceeding=proceeding, created_by=user, title=title, **payload)
    return "task", _identity(task), {"id": task.pk, "title": task.title}


def event_anchor_id(payload):
    try:
        return pk_for_uuid(Anchor, UUID(payload.get("anchor_uuid", "")))
    except (AttributeError, TypeError, ValueError):
        return None


def _validate_event(user, proceeding, payload, *, destination, privilege_override):
    anchor_id = event_anchor_id(payload) if "anchor_uuid" in payload else payload.get("anchor_id")
    if type(anchor_id) is not int or anchor_id <= 0:
        raise ProposalError("A chronology proposal requires a source passage anchor.")
    anchor = check_anchor_permitted(
        user, proceeding, anchor_id, destination=destination, privilege_override=privilege_override,
    )
    identity = uuid_for(anchor)
    if identity is None:
        raise ProposalError("The source passage could not be identified.", 409)
    return {
        "description": _text(payload.get("description", ""), label="an event description", limit=4000, required=True),
        "date_start": _date(payload.get("date_start")),
        "anchor_uuid": str(identity),
    }


def _accept_event(user, proceeding, payload):
    from caseorg_core.chronology.services import create_event

    day = payload["date_start"]
    anchor = check_anchor_permitted(user, proceeding, event_anchor_id(payload), destination=policy.UI)
    event = create_event(
        proceeding=proceeding, user=user, description=payload["description"],
        dates={"precision": Precision.DAY if day else Precision.UNKNOWN,
               "date_start": date.fromisoformat(day) if day else None},
        source={"anchor_id": anchor.pk, "this_case_only": True},
    )
    return event._meta.label, _identity(event), {"id": event.pk, "description": event.description}


def _identity(record):
    identity = uuid_for(record)
    if identity is None:
        raise ProposalError("Could not identify the created record.", 409)
    return str(identity)


def local_result(proposal):
    """Resolve a reviewed result on this replica only after checking the case and source."""
    try:
        identity = UUID(proposal.created_object_id)
    except (ValueError, AttributeError, TypeError):
        return ""
    if proposal.kind == Proposal.Kind.TASK and proposal.created_object_type == "task":
        pk = pk_for_uuid(Task, identity)
        if pk and Task.objects.filter(pk=pk, proceeding=proposal.proceeding).exists():
            return str(pk)
    elif proposal.kind == Proposal.Kind.EVENT and proposal.created_object_type == Event._meta.label:
        pk = pk_for_uuid(Event, identity)
        source = Anchor.objects.filter(pk=event_anchor_id(proposal.payload)).select_related("run").first()
        if pk and source:
            accounts = EventAccount.objects.filter(
                event_id=pk, event__links__proceeding=proposal.proceeding, event__archived_at__isnull=True,
                proceeding=proposal.proceeding, anchor__version_id=source.version_id,
            ).select_related("anchor__run")
            if any(same_passage(source, account.anchor) for account in accounts):
                return str(pk)
    return ""


def register():
    register_proposal_handler(Proposal.Kind.TASK, validate=_validate_task, accept=_accept_task, wants_title=True)
    register_proposal_handler(Proposal.Kind.EVENT, validate=_validate_event, accept=_accept_event)


def receive_event(values, users):
    """Resolve the source on this replica and rebuild the local citation."""
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.citations.services import verify_anchor
    from caseorg_core.sync import applier

    payload = values.get("payload") or {}
    try:
        identity = UUID(payload.get("anchor_uuid", ""))
    except (TypeError, ValueError, AttributeError) as exc:
        raise applier.Alarm(["anchor_uuid"]) from exc
    anchor_id = pk_for_uuid(Anchor, identity)
    if not anchor_id:
        raise applier.MissingReference("anchor", Anchor, identity)
    proceeding = Proceeding.objects.filter(pk=values.get("proceeding_id")).first()
    if not proceeding:
        raise applier.Skip("The event case is unavailable.")
    try:
        anchor = check_anchor_permitted(users.actor, proceeding, anchor_id, destination=policy.UI)
    except ProposalError as exc:
        raise applier.Skip("The event source is unavailable in this case.") from exc
    if verify_anchor(anchor)["status"] != "resolved":
        raise applier.Skip("The event source is unavailable in this reading.")
    values["citations"] = [{"anchor_id": anchor_id}]

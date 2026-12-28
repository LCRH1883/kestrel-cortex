"""The draft privilege list (BC Form 22 Part 4): rows built from the case's current privilege claims.

Public contract (keep names stable):

    start(proceeding, user) -> PrivilegeSchedule           version 1, or the next version after an approved one
    refresh(schedule) -> PrivilegeSchedule                 bring a draft's rows in line with the current claims
    problems(schedule) -> list[dict]                       what stops approval, one plain sentence each
    approve(schedule, user, *, checked) -> PrivilegeSchedule
    set_row_date(row, date) / remove_row(row)
    set_description(row, user, text) -> PrivilegeScheduleRow   appends a new assessment (review.services)
    build_snapshot(schedule) -> dict;  snapshot_sha256(snapshot) -> str

What a row may hold (owner decisions, plan §5): its own number 1, 2, 3… (never the EV label), the document date,
the description from ``PrivilegeAssessment.approved_public_description`` only, the grounds, and the date it was
first listed when a later version added it. Nothing here reads the item's title, file name, subject, people,
text, AI output, ``private_rationale``, restriction bases or anything of another case.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.documents import scope
from caseorg_core.review import policy
from caseorg_core.review.models import PrivilegeAssessment

from .models import PrivilegeSchedule, PrivilegeScheduleRow

SNAPSHOT_FORMAT = "cortex.privilege-schedule/1"
DESCRIPTION_NEEDED = "Description needed"
AUDIT_SCHEDULE_APPROVED = "production.privilege_schedule_approved"

GROUND_WORDS = {
    PrivilegeAssessment.Ground.SOLICITOR_CLIENT: "Solicitor-client privilege",
    PrivilegeAssessment.Ground.LITIGATION: "Litigation privilege",
    PrivilegeAssessment.Ground.SETTLEMENT: "Settlement privilege",
}


class ScheduleError(ValueError):
    """A requested change is not possible; the message is one plain sentence for the user."""


class ApprovalBlocked(ScheduleError):
    def __init__(self, problems: list[dict]):
        self.problems = problems
        n = len(problems)
        super().__init__(f"{n} {'problem stops' if n == 1 else 'problems stop'} this list being approved.")


def grounds_text(assessment: PrivilegeAssessment) -> str:
    parts = [GROUND_WORDS[g] for g in sorted(assessment.grounds) if g in GROUND_WORDS]
    if PrivilegeAssessment.Ground.OTHER in assessment.grounds and assessment.other_ground.strip():
        parts.append(assessment.other_ground.strip())
    return "; ".join(parts)


@dataclass(frozen=True)
class Claim:
    item_id: int
    version_id: int | None
    assessment: PrivilegeAssessment


def claims(proceeding) -> list[Claim]:
    """The case's current privilege claims: for each item (and version) visible in this case, the most specific
    current assessment that applies here, when its state is ASSERTED. Only this case's or case-wide assessments
    count; an assessment of another case never does."""
    visible_items, visible_versions = scope.visible_item_and_version_ids(proceeding)
    granted = set(policy.granted_acquisitions(proceeding).values_list("pk", flat=True))
    rows = (policy.current_assessments()
            .filter(item_id__in=visible_items)
            .filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding))
            .filter(Q(version__isnull=True) | Q(version_id__in=visible_versions))
            .filter(Q(acquisition__isnull=True) | Q(acquisition_id__in=granted)))
    chosen: dict[tuple[int, int | None], PrivilegeAssessment] = {}
    for a in rows.order_by("reviewed_at", "id"):
        key = (a.item_id, a.version_id)
        held = chosen.get(key)
        # Narrower wins (this case over every case, one copy over the item); else the later review.
        rank = (a.proceeding_id is not None, a.acquisition_id is not None)
        if held is None or rank >= (held.proceeding_id is not None, held.acquisition_id is not None):
            chosen[key] = a
    out = [Claim(k[0], k[1], a) for k, a in chosen.items() if a.state == PrivilegeAssessment.State.ASSERTED]
    return sorted(out, key=lambda c: (c.assessment.reviewed_at, c.assessment.id))


def _check_draft(schedule: PrivilegeSchedule) -> None:
    if schedule.is_approved:
        raise ScheduleError(f"Version {schedule.number} is approved and never changes. Start a new version to "
                            "change the list.")


def _next_number(schedule: PrivilegeSchedule) -> int:
    return (schedule.rows.aggregate(n=Max("doc_number"))["n"] or 0) + 1


@transaction.atomic
def start(proceeding, user) -> PrivilegeSchedule:
    """Version 1, or the next version, copying the last approved version's rows (numbers kept)."""
    from caseorg_core.cases.models import Proceeding

    Proceeding.objects.select_for_update().filter(pk=proceeding.pk).first()
    draft = proceeding.privilege_schedules.filter(status=PrivilegeSchedule.Status.DRAFT).first()
    if draft is not None:
        raise ScheduleError(f"Version {draft.number} is still a draft. Approve it or keep working in it.")
    last = proceeding.privilege_schedules.order_by("-number").first()
    schedule = PrivilegeSchedule.objects.create(proceeding=proceeding, number=(last.number + 1) if last else 1,
                                                based_on=last, created_by=user)
    if last is not None:
        for r in last.rows.order_by("order", "id"):
            PrivilegeScheduleRow.objects.create(
                schedule=schedule, order=r.order, item_id=r.item_id, version_id=r.version_id,
                assessment_id=r.assessment_id, doc_number=r.doc_number, doc_date=r.doc_date,
                description=r.description, grounds_text=r.grounds_text, listed_on=r.listed_on,
            )
    return refresh(schedule)


@transaction.atomic
def refresh(schedule: PrivilegeSchedule) -> PrivilegeSchedule:
    """Rows follow the current claims: a claim's newest assessment, description, grounds and date are copied in;
    a new claim becomes a new row with the next number (and today's listing date in a later version). A row
    whose claim was withdrawn stays, flagged, for the user to remove."""
    schedule = PrivilegeSchedule.objects.select_for_update().get(pk=schedule.pk)
    if schedule.is_approved:
        return schedule
    rows = {(r.item_id, r.version_id): r for r in schedule.rows.select_related("item")}
    order = (schedule.rows.aggregate(n=Max("order"))["n"] or 0)
    today = timezone.localdate()
    for claim in claims(schedule.proceeding):
        a = claim.assessment
        row = rows.get((claim.item_id, claim.version_id))
        if row is None:
            order += 1
            row = PrivilegeScheduleRow(schedule=schedule, order=order, item_id=claim.item_id,
                                       version_id=claim.version_id, doc_number=_next_number(schedule),
                                       listed_on=today if schedule.number > 1 else None)
        row.assessment = a
        row.description = a.approved_public_description.strip()
        row.grounds_text = grounds_text(a)
        item_date = row.item.document_date
        if item_date is not None:
            row.doc_date = item_date
        row.save()
    return schedule


def row_state(row: PrivilegeScheduleRow, current: set[int]) -> str:
    """"ready", "description_needed" or "claim_changed" (its claim is no longer current and asserted)."""
    if row.assessment_id not in current:
        return "claim_changed"
    if not row.description.strip():
        return "description_needed"
    return "ready"


def current_claim_ids(schedule: PrivilegeSchedule) -> set[int]:
    if schedule.is_approved:
        return set(schedule.rows.values_list("assessment_id", flat=True))
    return {c.assessment.id for c in claims(schedule.proceeding)}


def problems(schedule: PrivilegeSchedule) -> list[dict]:
    current = current_claim_ids(schedule)
    out = []
    for r in schedule.rows.order_by("order", "id"):
        state = row_state(r, current)
        if state == "description_needed":
            out.append({"code": state, "row_id": r.id, "message": f"Item {r.doc_number} has no approved "
                        "description. Write one that does not reveal what is privileged."})
        elif state == "claim_changed":
            out.append({"code": state, "row_id": r.id, "message": f"The privilege claim for item {r.doc_number} "
                        "has changed or been withdrawn. Remove the row, or claim privilege again."})
    return out


def build_snapshot(schedule: PrivilegeSchedule) -> dict:
    """What the approved list says. No database ids and no times, so every copy gives the same bytes and hash.
    The evidence label and version are kept for the user's own side; exports never print them."""
    return {
        "format": SNAPSHOT_FORMAT,
        "case": schedule.proceeding.code,
        "version": schedule.number,
        "rows": [
            {"doc_number": r.doc_number, "doc_date": r.doc_date.isoformat() if r.doc_date else None,
             "description": r.description, "grounds": r.grounds_text,
             "listed_on": r.listed_on.isoformat() if r.listed_on else None,
             "evidence_label": r.item.label, "evidence_version": r.version.number if r.version else None}
            for r in schedule.rows.select_related("item", "version").order_by("doc_number")
        ],
    }


def snapshot_sha256(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


@transaction.atomic
def approve(schedule: PrivilegeSchedule, user, *, checked: bool) -> PrivilegeSchedule:
    if not checked:
        raise ScheduleError("Tick “I have checked this list” to approve it.")
    schedule = refresh(schedule)
    _check_draft(schedule)
    found = problems(schedule)
    if found:
        raise ApprovalBlocked(found)
    snapshot = build_snapshot(schedule)
    schedule.snapshot, schedule.snapshot_sha256 = snapshot, snapshot_sha256(snapshot)
    schedule.status, schedule.approved_at, schedule.approved_by = (PrivilegeSchedule.Status.APPROVED,
                                                                   timezone.now(), user)
    schedule.save()
    audit.record(user, AUDIT_SCHEDULE_APPROVED, proceeding=schedule.proceeding,
                 target=("privilege list", schedule.id, f"version {schedule.number}"),
                 detail={"rows": len(snapshot["rows"]), "sha256": schedule.snapshot_sha256})
    return schedule


def set_row_date(row: PrivilegeScheduleRow, value) -> PrivilegeScheduleRow:
    _check_draft(row.schedule)
    if row.item.document_date is not None:
        raise ScheduleError("This document already has a date in its details. Change it there.")
    row.doc_date = value
    row.save(update_fields=["doc_date"])
    return row


@transaction.atomic
def remove_row(row: PrivilegeScheduleRow) -> None:
    schedule = row.schedule
    _check_draft(schedule)
    if row.assessment_id in current_claim_ids(schedule):
        raise ScheduleError("Privilege is still claimed for this document, so it stays on the list. Change its "
                            "privilege review first.")
    row.delete()
    if schedule.number == 1:  # nothing was listed yet: keep 1, 2, 3 without gaps
        for n, r in enumerate(schedule.rows.order_by("doc_number"), start=1):
            if r.doc_number != n:
                PrivilegeScheduleRow.objects.filter(pk=r.pk).update(doc_number=n)


def set_description(row: PrivilegeScheduleRow, user, text: str) -> PrivilegeScheduleRow:
    """A new approved description is a new assessment appended through the review service (never an edit in
    place). Everything else of the claim is carried over unchanged; the schedule itself never reads or returns
    the private reasons."""
    from caseorg_core.review import services as review_services

    _check_draft(row.schedule)
    a = row.assessment
    if row.assessment_id not in current_claim_ids(row.schedule):
        raise ScheduleError("The privilege claim for this document has changed. Check it in the evidence review.")
    review_services.record_assessment(
        item=a.item, user=user, state=a.state, grounds=a.grounds, other_ground=a.other_ground,
        private_rationale=a.private_rationale, approved_public_description=text.strip(),
        version=a.version, acquisition=a.acquisition, proceeding=a.proceeding,
    )
    refresh(row.schedule)
    return PrivilegeScheduleRow.objects.get(pk=row.pk)


def kept_uses(proceeding, item) -> list[dict]:
    """For ``documents.kept_uses``: approved privilege lists that list the item."""
    found = (PrivilegeSchedule.objects.filter(proceeding=proceeding, status=PrivilegeSchedule.Status.APPROVED,
                                              rows__item=item).distinct().order_by("number"))
    return [{"kind": "approved_privilege_list", "label": f"Privilege list, version {s.number}", "blocks_delete": True,
             "locked": True, "detail": f"Approved version {s.number} of the privilege list lists {item.label} and stays as it is."}
            for s in found]

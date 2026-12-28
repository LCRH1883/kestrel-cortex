"""The ``deadline`` AI proposal: a court date or deadline found in the case's correspondence.

Registered from ``CourtCalendarConfig.ready()`` so ``core/`` never imports ``caseorg_legal.*``. Accepting one adds a
court date that links back to the email or letter it came from (``source_label``), like Send to → Calendar date. A
date the AI worked out (for example "14 days after the email") is added as Tentative.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from django.http import Http404

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import left_out
from caseorg_core.ai.services.proposals import ProposalError, check_item_permitted, register_proposal_handler
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope as doc_scope
from caseorg_core.review import policy

from . import reply
from .models import CourtDate
from .times import DEFAULT_TZ, CourtTimeError, court_instant, court_zone


def _validate_deadline(
    user, proceeding: Proceeding, payload: dict[str, Any], *, destination=policy.LOCAL_AI, privilege_override=None,
) -> dict[str, Any]:
    raw_date = str(payload.get("date") or "").strip()
    try:
        when = date.fromisoformat(raw_date)
    except ValueError:
        raise ProposalError("Give the date as YYYY-MM-DD.", 400) from None
    time = str(payload.get("time") or "").strip()
    if time and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time):
        raise ProposalError("Give the time as HH:MM (24-hour), or leave it empty.", 400)
    kind = str(payload.get("kind") or CourtDate.Kind.DEADLINE).strip()
    if kind not in CourtDate.Kind.values:
        raise ProposalError(f"Unknown kind {kind!r}; use one of {', '.join(CourtDate.Kind.values)}.", 400)
    source = str(payload.get("from") or "").strip()
    if not source:
        raise ProposalError("Say which email or letter the date came from.", 400)
    try:
        item = doc_scope.item_or_404(proceeding, source)  # also finds an item by an old label
    except Http404:
        raise ProposalError(f"{source} is not in this case.", 404) from None
    source = item.label  # e.g. an email since moved to court documents keeps its link under its new label
    check_item_permitted(user, proceeding, source, destination=destination, privilege_override=privilege_override)
    return {
        "date": when.isoformat(),
        "time": time,
        "kind": kind,
        "from": source,
        "worked_out": re.sub(r"\s+", " ", str(payload.get("worked_out") or "")).strip()[:300],
        **({"left_out": unread} if (unread := left_out.listed(payload.get("left_out"))) else {}),
    }


def _accept_deadline(user, proceeding: Proceeding, payload: dict[str, Any], *, title: str = "") -> tuple[str, str, dict]:
    time = payload["time"]
    worked_out = payload["worked_out"]
    try:
        start = court_instant(f"{payload['date']}T{time or '00:00'}", court_zone(DEFAULT_TZ), "start_at")
    except CourtTimeError as exc:
        raise ProposalError(f"{exc} Check the original and enter the date in the court calendar.", 400) from exc
    court_date = CourtDate.objects.create(
        proceeding=proceeding,
        kind=payload["kind"],
        title=(title or "Deadline")[:240],
        status=CourtDate.Status.TENTATIVE if worked_out else CourtDate.Status.SCHEDULED,
        start_at=start,
        all_day=not time,
        timezone=DEFAULT_TZ,
        # Court notes go to outside calendars: the letter and the working stay in the fields that never do.
        court_notes="Found by AI.",
        source_label=payload["from"],
        created_by=user,
        **reply.from_ai(date.fromisoformat(payload["date"]), worked_out),
    )
    return "court_date", str(court_date.id), {"id": court_date.id, "date": payload["date"], "from": payload["from"]}


def register_deadline_proposal_handler() -> None:
    register_proposal_handler(
        Proposal.Kind.DEADLINE, validate=_validate_deadline, accept=_accept_deadline, wants_title=True,
    )

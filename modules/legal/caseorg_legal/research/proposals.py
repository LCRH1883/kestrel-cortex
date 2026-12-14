"""The user's review of authorities an AI assistant proposed: list, accept, reject.

Accepting reuses the step-2 save (an authority already saved is reused, never
duplicated), then adds the pinpoints the user kept (unanchored, no quotation)
and, if asked, pins them to the proposal's claim or argument as supporting.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from caseorg_legal.authorities import services as authority_services
from caseorg_legal.authorities.models import PinpointUse
from caseorg_core.cases.models import Proceeding

from . import a2aj, services
from .ai_tools import existing_for
from .models import AuthorityProposal

STATUSES = ("pending", "accepted", "rejected", "all")


class ProposalError(a2aj.ResearchError):
    status = 400
    code = ""


def _date(d) -> str | None:
    return d.isoformat() if d else None


def proposal_out(p: AuthorityProposal) -> dict:
    existing = existing_for(p)
    meta = p.metadata if isinstance(p.metadata, dict) else {}
    return {
        "id": p.id,
        "citation": p.citation,
        "name": p.name,
        "court": p.court,
        "date": _date(p.date),
        "why": p.why,
        "suggested_pinpoints": [
            {"start": s.get("start", ""), "end": s.get("end", ""), "proposition": s.get("proposition", "")}
            for s in (p.suggested_pinpoints or []) if isinstance(s, dict)
        ],
        "claim": {"local_id": p.claim.local_id, "title": p.claim.title} if p.claim_id else None,
        "argument": {"id": p.argument.id, "title": p.argument.title} if p.argument_id else None,
        "status": p.status,
        "provider_name": p.provider_name,
        "model_id": p.model_id,
        "created_at": p.created_at.isoformat(),
        "decided_at": p.decided_at.isoformat() if p.decided_at else None,
        "authority_id": p.authority_id,
        "canlii_url": services._canlii(p.citation, "en")["canlii_url"],
        "official_url": meta.get("url") or "",
        "existing": {"id": existing.id, "citation": existing.citation} if existing else None,
    }


def list_proposals(proceeding: Proceeding, status: str = "pending") -> list[dict]:
    qs = AuthorityProposal.objects.filter(proceeding=proceeding).select_related("claim", "argument")
    if status != "all":
        qs = qs.filter(status=status)
    return [proposal_out(p) for p in qs.order_by("-created_at", "-id")]


def pending_count(proceeding: Proceeding) -> int:
    return AuthorityProposal.objects.filter(proceeding=proceeding, status=AuthorityProposal.Status.PENDING).count()


def _locked_pending(proceeding: Proceeding, proposal_id: int) -> AuthorityProposal:
    p = (AuthorityProposal.objects.select_for_update().filter(proceeding=proceeding, id=proposal_id).first())
    if p is None:
        raise a2aj.NotFound("No such proposal in this proceeding.")
    if p.status != AuthorityProposal.Status.PENDING:
        err = ProposalError(f"This proposal was already {p.status}.")
        err.status = 409
        raise err
    return p


def accept(*, user, proceeding: Proceeding, proposal_id: int, pinpoints: list[int], case_note: str,
           general_notes: str, import_copy: bool, attach: bool) -> tuple[AuthorityProposal, dict]:
    with transaction.atomic():
        p = _locked_pending(proceeding, proposal_id)
        suggested = [s for s in (p.suggested_pinpoints or []) if isinstance(s, dict)]
        bad = [i for i in pinpoints if not 0 <= i < len(suggested)]
        if bad:
            raise ProposalError(f"No suggested pinpoint number {bad[0]}.")
        case_note = case_note.strip()
        authority = existing_for(p)
        if authority is not None:
            # Already saved: works offline, nothing fetched.
            if case_note:
                authority_services.create_note(proceeding=proceeding, authority=authority, user=user,
                                               body=case_note)
        else:
            payload, _ = services.save(user=user, proceeding=proceeding, citation=p.citation, doc_type="cases",
                                       case_note=case_note, general_notes=general_notes,
                                       import_copy=import_copy, lang="en")
            authority = authority_services.Authority.objects.get(id=payload["authority"]["id"])
        try:
            for i in dict.fromkeys(pinpoints):  # keep order, drop repeats
                s = suggested[i]
                pin = authority_services.create_pinpoint(
                    proceeding=proceeding, authority=authority, user=user,
                    data={"start": str(s.get("start", ""))[:20], "end": str(s.get("end") or "")[:20],
                          "proposition": str(s.get("proposition", "")), "quote": ""},
                )
                if attach and (p.claim_id or p.argument_id):
                    authority_services.attach_pinpoint(
                        proceeding=proceeding, pinpoint=pin, user=user,
                        claim=None if p.argument_id else p.claim, argument=p.argument,
                        role=PinpointUse.Role.SUPPORTING,
                    )
        except authority_services.AuthorityError as exc:
            err = ProposalError(str(exc))
            err.status = exc.status
            raise err from exc
        p.status = AuthorityProposal.Status.ACCEPTED
        p.authority = authority
        p.decided_by = user
        p.decided_at = timezone.now()
        p.save(update_fields=["status", "authority", "decided_by", "decided_at"])
    return p, authority_services.authority_detail(authority, proceeding)


def reject(*, user, proceeding: Proceeding, proposal_id: int, reason: str) -> AuthorityProposal:
    with transaction.atomic():
        p = _locked_pending(proceeding, proposal_id)
        p.status = AuthorityProposal.Status.REJECTED
        p.decided_by = user
        p.decided_at = timezone.now()
        p.decision_reason = reason.strip()
        p.save(update_fields=["status", "decided_by", "decided_at", "decision_reason"])
    return p

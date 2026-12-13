"""How the cases linked to this one use an evidence item: read-only, and only what each case may see.

Each linked case's records stay its own; this only reads them. A linked case appears with detail only when
the item is used there too (visible through its own scope). "Differs" marks the item being used in opposite
directions (supports here, contradicts there, or the reverse), or the same passage dated differently in the
two chronologies.
"""

from collections import defaultdict

from django.db.models import Q

from caseorg_core.cases.links import case_ref, linked_cases
from caseorg_core.cases.models import Position, Proceeding
from caseorg_core.chronology.models import EventAccount
from caseorg_core.citations.models import SourceComment
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review.models import ItemTag

from .models import ArgumentEvidence, EvidenceUse
from .services import visible_uses

OPPOSITE = {"supports": "contradicts", "contradicts": "supports"}
QUOTE_LIMIT = 300


def _target(u: EvidenceUse) -> dict:
    if u.claim_id:
        return {"kind": "claim", "local_id": u.claim.local_id, "title": u.claim.title}
    return {"kind": "proposition", "local_id": u.proposition.local_id, "title": u.proposition.text}


def _accounts(proceeding: Proceeding, item: EvidenceItem, uses: list[EvidenceUse]) -> list[EventAccount]:
    versions = scope.visible_versions(proceeding, item)
    return list(
        EventAccount.objects.filter(proceeding=proceeding)
        .filter(Q(anchor__version__in=versions) | Q(evidence_use__in=[u.id for u in uses]))
        .select_related("event", "party", "anchor", "evidence_use__anchor")
        .order_by("date_start", "id")
    )


def _anchor_of(acc: EventAccount):
    return acc.anchor if acc.anchor_id else acc.evidence_use.anchor


def _dates_by_passage(accounts: list[EventAccount]) -> dict[str, set[str]]:
    """Passage key (the anchor, or the same quoted text) → the dates given to it."""
    out: dict[str, set[str]] = defaultdict(set)
    for acc in accounts:
        a = _anchor_of(acc)
        if a is None:
            continue
        date = acc.date_label or "Date unknown"
        out[f"a{a.id}"].add(date)
        if a.quote_sha256:
            out[f"q{a.quote_sha256}"].add(date)
    return out


def _differences(here_uses, there_uses, here_accounts, there_accounts) -> list[str]:
    reasons = []
    for direction, opposite in OPPOSITE.items():
        mine = sorted({_target(u)["local_id"] for u in here_uses if u.direction == direction})
        theirs = sorted({_target(u)["local_id"] for u in there_uses if u.direction == opposite})
        if mine and theirs:
            reasons.append(f"{direction.capitalize()} {', '.join(mine)} here; {opposite} {', '.join(theirs)} there.")
    here_dates = _dates_by_passage(here_accounts)
    there_dates = _dates_by_passage(there_accounts)
    for key in sorted(here_dates.keys() & there_dates.keys()):
        if here_dates[key] != there_dates[key]:
            reasons.append(
                f"The same passage is dated {' / '.join(sorted(here_dates[key]))} here and "
                f"{' / '.join(sorted(there_dates[key]))} there."
            )
            break
    return reasons


def _account_row(acc: EventAccount) -> dict:
    a = _anchor_of(acc)
    return {
        "event": acc.event.description,
        "date": acc.date_label or "Date unknown",
        "relation": acc.get_relation_display(),
        "party": acc.party.name if acc.party_id else "",
        "wording": acc.wording,
        "page": a.page_start if a else None,
    }


def item_in_linked_cases(proceeding: Proceeding, item: EvidenceItem) -> list[dict]:
    """One row per linked case. The caller has already checked the item is visible in `proceeding`."""
    here_uses = visible_uses(proceeding, evidence_item=item)
    here_accounts = _accounts(proceeding, item, here_uses)
    rows = []
    for link, other in linked_cases(proceeding):
        row = {
            "link_id": link.id,
            "case": case_ref(other),
            "kind_label": link.get_kind_display() if link.kind else "",
            "used": False,
        }
        if not scope.visible_items(other).filter(pk=item.pk).exists():
            rows.append(row)
            continue
        uses = visible_uses(other, evidence_item=item)
        accounts = _accounts(other, item, uses)
        claim_ids = {u.claim_id for u in uses if u.claim_id}
        positions = defaultdict(list)
        if claim_ids:
            for pos in Position.objects.filter(claim_id__in=claim_ids).select_related("party__party"):
                positions[pos.claim_id].append(
                    {"party": pos.party.party.name, "stance": pos.stance, "stance_label": pos.get_stance_display()}
                )
        arguments = (
            ArgumentEvidence.objects.filter(evidence_use__in=[u.id for u in uses])
            .select_related("argument__claim", "argument__party__party", "evidence_use")
            .order_by("argument__claim__local_id", "argument__order", "argument_id")
        )
        versions = scope.visible_versions(other, item)
        notes = SourceComment.objects.filter(proceeding=other, anchor__version__in=versions).select_related("anchor")
        tags = ItemTag.objects.filter(proceeding=other, item=item).select_related("tag")
        row.update(
            used=True,
            uses=[
                {
                    "id": u.id,
                    "target": _target(u),
                    "direction": u.direction,
                    "direction_label": u.get_direction_display(),
                    "quote": u.anchor.quote[:QUOTE_LIMIT],
                    "page": u.anchor.page_start,
                    "version": u.anchor.version.number,
                    "anchor_id": u.anchor_id,
                    "explanation": u.explanation,
                    "positions": positions.get(u.claim_id, []),
                }
                for u in uses
            ],
            arguments=[
                {
                    "id": ae.argument_id,
                    "claim": ae.argument.claim.local_id,
                    "title": ae.argument.title,
                    "side": ae.argument.get_side_display(),
                    "party": ae.argument.party.party.name if ae.argument.party_id else "",
                    "role": ae.get_role_display(),
                    "status": ae.argument.get_status_display(),
                }
                for ae in arguments
            ],
            events=[_account_row(acc) for acc in accounts],
            notes=[
                {"body": c.body, "category": c.get_category_display(), "resolved": c.resolved, "page": c.anchor.page_start}
                for c in notes
            ],
            tags=sorted({t.tag.name for t in tags}),
            differs=_differences(here_uses, uses, here_accounts, accounts),
        )
        rows.append(row)
    return rows

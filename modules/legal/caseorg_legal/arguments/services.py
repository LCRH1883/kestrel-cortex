"""Create, list and remove evidence uses. All reads apply documents.scope at read time."""

from collections import defaultdict

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition

from .models import EvidenceUse


class UseError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _locator_label(anchor) -> str:
    """Human locator ("PDF p. 5", "lines 3–4 (§ Site visit)") for any source kind."""
    from caseorg_core.citations.services import anchor_locator, locator_label

    return locator_label(anchor.version, anchor, anchor_locator(anchor))


def visible_uses(proceeding: Proceeding, **filters) -> list[EvidenceUse]:
    """Uses in this proceeding whose copy and passage are still permitted here."""
    return list(
        EvidenceUse.objects.filter(proceeding=proceeding, **filters)
        .filter(
            acquisition__in=scope.visible_acquisitions(proceeding),
            acquisition__evidence_item_id=F("evidence_item_id"),
            anchor__version__evidence_item_id=F("evidence_item_id"),
            anchor__version__blob_id=F("acquisition__blob_id"),
        )
        .select_related("claim", "proposition", "evidence_item", "anchor__version__evidence_item", "author")
        .order_by("created_at", "id")
    )


def counts_by_claim(proceeding: Proceeding) -> dict[int, dict[str, int]]:
    counts: dict[int, dict[str, int]] = defaultdict(lambda: {"supports": 0, "contradicts": 0, "context": 0})
    for use in visible_uses(proceeding, claim__isnull=False):
        counts[use.claim_id][use.direction] += 1
    return counts


@transaction.atomic
def create_use(
    *, proceeding: Proceeding, claim: ClaimIssue | None = None, anchor: Anchor, direction: str,
    explanation: str, user, acquisition_id: int | None = None, proposition=None,
) -> EvidenceUse:
    """Link a passage to a claim or to a factual proposition (analysis app) in this proceeding."""
    if claim is None and proposition is None:
        raise UseError("Choose an allegation or a proposition.")
    if claim is not None and claim.proceeding_id != proceeding.id:
        raise UseError("That allegation belongs to another proceeding.", 404)
    if proposition is not None and proposition.proceeding_id != proceeding.id:
        raise UseError("That proposition belongs to another proceeding.", 404)
    version = anchor.version
    item = version.evidence_item
    # Two tabs can select the same passage under distinct anchor IDs. Serialize writes for
    # this permitted version so both cannot pass the location check at the same time.
    get_object_or_404(scope.visible_versions(proceeding, item).select_for_update(no_key=True), pk=version.pk)
    if item.area:
        # Only evidence supports or contradicts a claim. Correspondence and court documents stay what they are;
        # converting one makes a separate evidence copy that can be marked and linked.
        raise UseError(f"{item.label} is not evidence. Convert it to evidence first (that makes a separate copy), "
                       "then link a passage of the copy.", 400)

    copies = scope.visible_acquisitions(proceeding).filter(evidence_item=item, blob_id=version.blob_id)
    if acquisition_id is not None:
        acquisition = copies.filter(id=acquisition_id).first()
        if acquisition is None:
            if Acquisition.objects.filter(id=acquisition_id, evidence_item=item, blob_id=version.blob_id).exists():
                raise UseError("That copy is not permitted in this proceeding.", 400)
            raise UseError("That copy does not hold this passage's source version.", 400)
    else:
        acquisition = copies.order_by("created_at", "id").first()
        if acquisition is None:
            raise UseError("No copy of this source version is permitted in this proceeding.", 400)

    if anchor.segments and anchor.kind in (Anchor.Kind.TEXT, Anchor.Kind.REGION):
        # The server resolves segments against the pinned blocks. The same words at a
        # different offset, or another description of a region, are distinct passages.
        existing = EvidenceUse.objects.filter(
            proceeding=proceeding, acquisition__in=copies, anchor__version=version,
            anchor__kind=anchor.kind, anchor__segments=anchor.segments, anchor__description=anchor.description,
        )
        targets = Q(claim=claim) if claim is not None else Q()
        if proposition is not None:
            targets |= Q(proposition=proposition)
        if existing.filter(targets).exists():
            raise UseError("This passage is already linked to that target.", 409)

    try:
        with transaction.atomic():
            return EvidenceUse.objects.create(
                proceeding=proceeding, claim=claim, proposition=proposition, evidence_item=item,
                acquisition=acquisition, anchor=anchor, direction=direction, explanation=explanation.strip(),
                author=user,
            )
    except IntegrityError as exc:
        target = "allegation" if claim is not None else "proposition"
        raise UseError(f"This passage is already linked to that {target}.", 409) from exc


def use_payload(use: EvidenceUse, user=None) -> dict:
    anchor = use.anchor
    prop = use.proposition
    return {
        "id": use.id,
        # Null when the use is linked to a proposition only.
        "claim": use.claim.local_id if use.claim_id else None,
        "claim_title": use.claim.title if use.claim_id else None,
        "proposition": {"id": prop.id, "local_id": prop.local_id, "text": prop.text} if prop else None,
        "target": use.target_label,
        "direction": use.direction,
        "direction_label": use.get_direction_display(),
        "explanation": use.explanation,
        "review_status": use.review_status,
        "quote": anchor.quote or anchor.description,
        "label": anchor.version.evidence_item.label,
        "version": anchor.version.number,
        "page_start": anchor.page_start,
        "page_end": anchor.page_end,
        "locator_label": _locator_label(anchor),
        "anchor_id": anchor.id,
        "anchor_kind": anchor.kind,
        "origin": anchor.origin,
        "segments": anchor.segments,
        "acquisition_id": use.acquisition_id,
        "author": use.author.get_username(),
        "can_delete": user is not None and use.author_id == user.id,
        "created_at": use.created_at,
    }


def claim_uses_for_page(proceeding: Proceeding, version, page: int | None) -> list[dict]:
    """Provider for binders: claim uses in this proceeding citing `version` (on `page`, if given).

    Proposition-only uses are left out: the binder desk links each row to a claim."""
    out = []
    for use in visible_uses(proceeding, anchor__version=version, claim__isnull=False):
        a = use.anchor
        if page is not None and not (a.page_start or 0) <= page <= (a.page_end or a.page_start or 0):
            continue
        out.append({
            "claim": use.claim.local_id,
            "title": use.claim.title,
            "direction": use.direction,
            "quote": a.quote or a.description,
            "anchor_id": a.id,
            "use_id": use.id,
            "page_start": a.page_start,
        })
    return out


# ------------------------------------------------------------------ paper location


def paper_for(proceeding: Proceeding, version, page: int | None) -> list[dict]:
    """Binder leaves in this proceeding that print `version` page `page` ([] without binders)."""
    try:
        from caseorg_legal.binders.services import placements_for
    except ImportError:
        return []
    rows = placements_for(proceeding, version, page)
    keys = ("edition", "binder", "volume", "tab", "leaf", "printed_label", "source_page", "frozen", "alias", "passage")
    return [{k: r.get(k) for k in keys} for r in rows]


def use_payload_with_paper(use: EvidenceUse, user=None) -> dict:
    out = use_payload(use, user)
    out["paper"] = paper_for(use.proceeding, use.anchor.version, use.anchor.page_start)
    return out


# ------------------------------------------------------------------ arguments


class ArgumentError(UseError):
    pass


def _check_party(proceeding: Proceeding, party_id: int | None):
    from caseorg_core.cases.models import ProceedingParty

    if party_id is None:
        return None
    party = ProceedingParty.objects.select_related("party").filter(id=party_id, proceeding=proceeding).first()
    if party is None:
        raise ArgumentError("That party is not in this proceeding.")
    return party


@transaction.atomic
def create_argument(*, proceeding: Proceeding, claim: ClaimIssue, user, data: dict):
    from .models import Argument

    if claim.proceeding_id != proceeding.id:
        raise ArgumentError("That allegation belongs to another proceeding.", 404)
    party = _check_party(proceeding, data.pop("party_id", None))
    side = data.pop("side", None) or (party.side if party else Argument.Side.OURS)
    if "order" not in data:
        last = Argument.objects.filter(claim=claim, side=side).order_by("-order").first()
        data["order"] = (last.order + 1) if last else 0
    return Argument.objects.create(proceeding=proceeding, claim=claim, party=party, side=side, author=user, **data)


@transaction.atomic
def update_argument(*, argument, data: dict):
    if "party_id" in data:
        argument.party = _check_party(argument.proceeding, data.pop("party_id"))
    for k, v in data.items():
        setattr(argument, k, v)
    argument.save()
    return argument


def link_argument_evidence(*, argument, use_id: int, role: str, note: str = ""):
    from .models import ArgumentEvidence

    use = next(iter(visible_uses(argument.proceeding, id=use_id)), None)
    if use is None:
        # Another proceeding's use, a revoked one, or none at all: same answer.
        raise ArgumentError("No such evidence use in this proceeding.", 404)
    try:
        with transaction.atomic():
            return ArgumentEvidence.objects.create(argument=argument, evidence_use=use, role=role, note=note.strip())
    except IntegrityError as exc:
        raise ArgumentError("That passage is already linked to this argument.", 409) from exc


def argument_payload(argument, uses_by_id: dict[int, EvidenceUse], sc, user=None, with_paper: bool = True) -> dict:
    """One argument with only the evidence and pinpoints visible in its proceeding."""
    evidence = []
    for link in argument.evidence_links.all():
        use = uses_by_id.get(link.evidence_use_id)
        if use is None:
            continue  # revoked or no longer permitted: hidden, not deleted
        payload = use_payload(use, user)
        if with_paper:
            payload["paper"] = paper_for(argument.proceeding, use.anchor.version, use.anchor.page_start)
        evidence.append({"link_id": link.id, "role": link.role, "note": link.note, "use": payload})
    try:
        from caseorg_legal.authorities.services import uses_for_argument

        pinpoints = uses_for_argument(argument.proceeding, argument, sc)
    except ImportError:
        pinpoints = []
    party = argument.party
    return {
        "id": argument.id,
        "claim": argument.claim.local_id,
        "claim_title": argument.claim.title,
        "side": argument.side,
        "side_label": argument.get_side_display(),
        "party": (
            {"id": party.id, "name": party.party.name, "short_name": party.party.display_name,
             "role_label": party.get_role_display()}
            if party else None
        ),
        "title": argument.title,
        "text": argument.text,
        "open_questions": argument.open_questions,
        "status": argument.status,
        "order": argument.order,
        "author": argument.author.get_username(),
        "updated_at": argument.updated_at,
        "evidence": evidence,
        "authorities": pinpoints,
    }


def arguments_for(proceeding: Proceeding, user=None, **filters) -> list[dict]:
    from .models import Argument
    from .sources import SourceScope

    sc = SourceScope(proceeding)
    qs = (
        Argument.objects.filter(proceeding=proceeding, **filters)
        .select_related("claim", "party__party", "author", "proceeding")
        .prefetch_related("evidence_links")
    )
    uses = {u.id: u for u in visible_uses(proceeding)}
    side_rank = {Argument.Side.OURS: 0, Argument.Side.OPPOSING: 1, Argument.Side.NEUTRAL: 2}
    rows = sorted(qs, key=lambda a: (a.claim.order, side_rank.get(a.side, 9), a.order, a.id))
    return [argument_payload(a, uses, sc, user) for a in rows]


def argument_search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Arguments are this proceeding's own work product; other proceedings never see them."""
    from caseorg_core.extraction.pdf import normalize_for_search

    from .models import Argument

    tokens = normalized.split()
    if not tokens:
        return []
    hits = []
    for a in Argument.objects.filter(proceeding=proceeding).select_related("claim"):
        text = normalize_for_search(" ".join((a.title, a.text, a.open_questions)))
        if not all(t in text for t in tokens):
            continue
        body = a.text or a.title
        hits.append({
            "kind": "argument",
            "id": a.id,
            "title": f"{a.claim.local_id} · {a.title}",
            "snippet": body[:240],
            "url": f"/c/{proceeding.code}/claims/{a.claim.local_id}?tab=arguments",
            "score": sum(text.count(t) for t in tokens),
        })
        if len(hits) >= limit:
            break
    return hits

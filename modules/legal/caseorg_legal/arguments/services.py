"""Create, list and remove evidence uses. All reads apply documents.scope at read time."""

from collections import defaultdict
from contextlib import nullcontext
from hashlib import sha256
import json
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet
from django.shortcuts import get_object_or_404

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import origin_label
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, UseGrant
from caseorg_core.sync.identity import insert_with_uuid
from caseorg_core.transcripts import places

from .models import EvidenceUse


class UseError(Exception):
    def __init__(self, message: str, status: int = 400, existing=None):
        super().__init__(message)
        self.status = status
        # The use that already cites the same passage of the same file, for "open the existing link".
        self.existing = existing


# ------------------------------------------------------------------ identical bytes received separately


def source_identity(anchor) -> list:
    """A located passage without replica-local block ids: equal for the same bytes in any item or copy."""
    return [
        anchor.kind, anchor.page_start, anchor.page_end,
        anchor.quote_sha256 or sha256(json.dumps(anchor.quote, ensure_ascii=False).encode()).hexdigest(),
        anchor.description,
        [{key: value for key, value in segment.items() if key != "block_id"} for segment in anchor.segments],
    ]


def passage_key(anchor) -> tuple:
    """The same bytes and the same located passage, whichever evidence item received them.

    Separate acquisitions of identical bytes stay separate items (different custodians and provenance), but
    they cite one passage. Blobs are merged by sha256 on every copy, so the blob row stands for the content."""
    digest = sha256(json.dumps(source_identity(anchor), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return anchor.version.blob_id, digest


def twins(rows, anchor) -> list:
    """Rows citing ``anchor``'s passage through another evidence item that holds the same bytes."""
    rows = rows.filter(anchor__version__blob_id=anchor.version.blob_id, anchor__kind=anchor.kind).exclude(
        anchor__version_id=anchor.version_id,
    )
    source = source_identity(anchor)
    return [row for row in rows if source_identity(row.anchor) == source]


def twin_labels(rows) -> str:
    return ", ".join(sorted({row.anchor.version.evidence_item.label for row in rows}))


def fold_twins(uses) -> list[tuple]:
    """One entry per target, direction and passage of identical bytes: ``[(use, also_received_as), ...]``.

    Uses of the same passage through other items fold into the first one. Uses within one item stay separate."""
    out, first = [], {}
    for use in uses:
        key = (use.claim_id, use.proposition_id, use.direction, passage_key(use.anchor))
        label = use.anchor.version.evidence_item.label
        seen = first.get(key)
        if seen is not None and label != seen[0].anchor.version.evidence_item.label:
            if label not in seen[1]:
                seen[1].append(label)
            continue
        entry = (use, [])
        first.setdefault(key, entry)
        out.append(entry)
    return out


def also_received(labels) -> dict:
    """Payload fields for a use that stands for the same passage received as other items."""
    return {"also_received_as": labels, "also_received_note": f"Also received as {', '.join(labels)}"} if labels else {}


def _locator_label(anchor) -> str:
    """Human locator ("PDF p. 5", "lines 3–4 (§ Site visit)") for any source kind."""
    from caseorg_core.citations.services import anchor_locator, locator_label

    return locator_label(anchor.version, anchor, anchor_locator(anchor))


def accepted_link_basis(proceeding: Proceeding):
    from caseorg_legal.analysis.models import LinkBasis

    return LinkBasis.objects.filter(
        proceeding=proceeding, proposition_id=OuterRef("proposition_id"), acquisition_id=OuterRef("acquisition_id"),
        anchor_id=OuterRef("anchor_id"), proposal__status="accepted",
    )


def scoped_uses(proceeding: Proceeding, *conditions: Q, **filters) -> QuerySet[EvidenceUse]:
    """Uses in this proceeding whose copy and passage are still permitted here."""
    from caseorg_legal.analysis.services.propositions import visible_propositions

    # A separate hearing grant cannot substitute for the preparation grant
    # that authorized a typed proposal. Preserve ordinary manual-use policy.
    linked = accepted_link_basis(proceeding)
    grants = scope.approved_grants(proceeding).filter(
        acquisition_id=OuterRef("acquisition_id"), purpose=UseGrant.Purpose.LITIGATION,
    )
    return EvidenceUse.objects.filter(*conditions, proceeding=proceeding, **filters).exclude(
        review_status=EvidenceUse.ReviewStatus.CONFLICT,
    ).filter(
        ~Exists(linked) | Exists(grants),
        Q(proposition__isnull=True) | Q(proposition__in=visible_propositions(proceeding)),
        acquisition__in=scope.visible_acquisitions(proceeding),
        acquisition__evidence_item_id=F("evidence_item_id"),
        anchor__version__evidence_item_id=F("evidence_item_id"),
        anchor__version__blob_id=F("acquisition__blob_id"),
    )


def visible_uses(proceeding: Proceeding, *conditions: Q, **filters) -> list[EvidenceUse]:
    uses = list(
        scoped_uses(proceeding, *conditions, **filters)
        .select_related("claim", "proposition", "evidence_item", "anchor__version__evidence_item", "author")
        .order_by("created_at", "id")
    )
    places.prime([use.anchor for use in uses])
    return uses


def chat_reading_uses(*, proceeding, version, run):
    """Use the reader's scoped lookup and return only the target and original anchor."""
    for use in visible_uses(proceeding, anchor__version=version, anchor__run=run):
        yield {
            "id": use.id,
            "anchor_id": use.anchor_id,
            "claim": use.claim.local_id if use.claim_id else None,
            "target": use.target_label,
            "direction_label": use.get_direction_display(),
        }


def worksheet_evidence(claim, user):
    """Show a shared fact once even when several elements refer to it."""
    from caseorg_legal.analysis.services.link_targets import claim_branches, read_claim_targets
    from caseorg_legal.register.models import DocumentFamily

    target = read_claim_targets(claim.proceeding, claim_local_id=claim.local_id)
    targets = [target] if target else []
    if target is None:
        # A whole-claim search cannot safely mix pleading branches. Display
        # only facts the reader can resolve against a single operative branch.
        for branch in sorted(claim_branches(claim)):
            located = read_claim_targets(claim.proceeding, claim_local_id=claim.local_id, branch=branch)
            if located:
                targets.append(located)
    choices, facts = [], {}
    for group in targets:
        for fact in group["propositions"]:
            if fact["id"] in facts:
                continue
            facts[fact["id"]] = fact
            choice = {"local_id": fact["local_id"], "text": fact["text"]}
            if target is None:
                choice["branch_label"] = DocumentFamily.Branch(group["branch"]).label
            choices.append(choice)
    direct = visible_uses(claim.proceeding, claim=claim)
    derived = visible_uses(claim.proceeding, proposition_id__in=list(facts), claim__isnull=True)
    # Identical bytes received separately are listed and counted once per passage.
    direct, derived = fold_twins(direct), fold_twins(derived)
    rows = [{**use_payload_with_paper(use, user), **also_received(labels)} for use, labels in direct]
    for use, labels in derived:
        # Removing a shared fact's source would also change the other allegations.
        rows.append({**use_payload_with_paper(use, user), "can_delete": False,
                     "ledger_row": use.anchor.version.kind in ("csv", "xlsx"), **also_received(labels)})
    return choices, rows, [use for use, _ in direct + derived], target is None


def counts_by_claim(proceeding: Proceeding) -> dict[int, dict[str, int]]:
    counts: dict[int, dict[str, int]] = defaultdict(lambda: {"supports": 0, "contradicts": 0, "context": 0})
    for use, _ in fold_twins(visible_uses(proceeding, claim__isnull=False)):
        counts[use.claim_id][use.direction] += 1
    return counts


@transaction.atomic
def create_use(
    *, proceeding: Proceeding, claim: ClaimIssue | None = None, anchor: Anchor, direction: str,
    explanation: str, user, acquisition_id: int | None = None, proposition=None,
    row_uuid: UUID | None = None,
) -> EvidenceUse:
    """Link a passage to a claim or to a factual proposition (analysis app) in this proceeding."""
    if claim is None and proposition is None:
        raise UseError("Choose an allegation or a proposition.")
    if claim is not None and claim.proceeding_id != proceeding.id:
        raise UseError("That allegation belongs to another proceeding.", 404)
    if proposition is not None and proposition.proceeding_id != proceeding.id:
        raise UseError("That proposition belongs to another proceeding.", 404)
    if proposition is not None:
        from caseorg_legal.analysis.services.propositions import visible_propositions

        if not visible_propositions(proceeding).filter(pk=proposition.pk).exists():
            raise UseError("This proposition is unavailable in this proceeding.", 404)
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

    # Identical bytes received separately (e.g. imported on two devices) are one piece of evidence: never
    # link the same passage to the same target twice through another item. The caller may open the existing use.
    for target_filter, word in ((dict(claim=claim), "allegation"), (dict(proposition=proposition), "proposition")):
        if next(iter(target_filter.values())) is None:
            continue
        linked = twins(scoped_uses(proceeding, **target_filter).select_related("anchor__version__evidence_item"), anchor)
        if linked:
            raise UseError(
                f"This passage is already linked to that {word} through {twin_labels(linked)}, which holds the same "
                "file. Open the existing link instead.", 409, existing=min(linked, key=lambda use: use.pk),
            )

    identity = insert_with_uuid(row_uuid) if row_uuid is not None else nullcontext()
    try:
        with transaction.atomic(), identity:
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
        **places.words_field(anchor),
        "label": anchor.version.evidence_item.label,
        "version": anchor.version.number,
        "page_start": anchor.page_start,
        "page_end": anchor.page_end,
        "locator_label": _locator_label(anchor),
        "anchor_id": anchor.id,
        "anchor_kind": anchor.kind,
        "origin": anchor.origin,
        "origin_label": origin_label(anchor),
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


def argument_evidence_options(argument) -> list[EvidenceUse]:
    """Visible uses of the claim and its linked propositions available to this argument."""
    from caseorg_legal.analysis.models import ElementProposition

    propositions = ElementProposition.objects.filter(
        claim_id=argument.claim_id, proposition__proceeding_id=argument.proceeding_id,
    ).values("proposition_id")
    return visible_uses(
        argument.proceeding,
        Q(claim_id=argument.claim_id) | Q(proposition_id__in=propositions),
        ~Q(argument_links__argument=argument),
    )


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
    rows = list(qs)
    show_kept((rows, "party"))
    rows.sort(key=lambda a: (a.claim.order, side_rank.get(a.side, 9), a.order, a.id))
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

"""Allegations, facts and answers that follow a paragraph into the amended version, and undoing that.

The earlier version's own rows never change: carrying adds rows to the new version, marked with the comparison that
added them. That mark is what lets an unticked link, or a whole comparison, be taken back without touching anything
the user linked by hand.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Q

from caseorg_core import audit
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.cases.roles import kept_roles, shown

from .models import (
    DocumentFamily,
    DocumentFamilyVersion,
    ParagraphAnchor,
    ParagraphClaimLink,
    ParagraphFactLink,
    ParagraphMapping,
    ResponseMatch,
    ReviewQueueItem,
)
from .visibility import visible_paragraphs

UNDONE = "register.comparison_undone"
SAME_WORDING = frozenset({ParagraphMapping.Kind.UNCHANGED, ParagraphMapping.Kind.RENUMBERED})


@dataclass
class Held:
    """What one paragraph of the earlier version holds."""

    claims: list = field(default_factory=list)  # ParagraphClaimLink
    facts: list = field(default_factory=list)  # FactualProposition
    responses: list = field(default_factory=list)  # ResponseMatch (answers to this paragraph)


@dataclass
class Plan:
    """What the user wants moved for one mapping. None means every link of that kind."""

    mapping: ParagraphMapping
    claims: set[int] | None = None
    facts: set[int] | None = None
    responses: set[int] | None = None


def held_by(proceeding, paragraphs) -> dict[int, Held]:
    """{old paragraph id: what it holds}, limited to what may be read in this case."""
    from caseorg_legal.analysis.services.propositions import visible_propositions

    paragraphs = [p for p in paragraphs if p is not None]
    out = {p.id: Held() for p in paragraphs}
    if not out:
        return out
    for link in (
        ParagraphClaimLink.objects.filter(paragraph_id__in=out, claim__proceeding=proceeding)
        .select_related("claim").order_by("claim__local_id", "id")
    ):
        out[link.paragraph_id].claims.append(link)

    by_legacy = defaultdict(set)
    for p in paragraphs:
        if p.pleading_paragraph_id:
            by_legacy[p.pleading_paragraph_id].add(p.id)
    at = defaultdict(set)  # fact id -> paragraph ids
    for link in ParagraphFactLink.objects.filter(paragraph_id__in=out):
        at[link.proposition_id].add(link.paragraph_id)
    facts = visible_propositions(proceeding).filter(Q(id__in=at) | Q(paragraph_id__in=by_legacy)).order_by("id")
    for fact in facts:
        for pid in at[fact.id] | by_legacy.get(fact.paragraph_id, set()):
            out[pid].facts.append(fact)

    permitted = visible_paragraphs(proceeding)
    for match in (
        ResponseMatch.objects.filter(
            Q(responding_paragraph__isnull=True) | Q(responding_paragraph__in=permitted),
            source_paragraph_id__in=out, responding_party__proceeding=proceeding,
        ).select_related("responding_party__party").order_by("id")
    ):
        out[match.source_paragraph_id].responses.append(match)
    return out


def _take_back(plan: Plan, held: Held) -> None:
    """Remove links this comparison added earlier that the user has now unticked."""
    mapping = plan.mapping
    if plan.claims is not None:
        ids = [c.claim_id for c in held.claims if c.claim_id not in plan.claims]
        for link in ParagraphClaimLink.objects.filter(carried_by=mapping, claim_id__in=ids):
            link.delete()
    if plan.facts is not None:
        ids = [f.id for f in held.facts if f.id not in plan.facts]
        for link in ParagraphFactLink.objects.filter(carried_by=mapping, proposition_id__in=ids):
            link.delete()
    if plan.responses is not None:
        ids = [r.responding_party_id for r in held.responses if r.id not in plan.responses]
        for match in ResponseMatch.objects.filter(carried_by=mapping, responding_party_id__in=ids):
            match.delete()


def _copy_response(match: ResponseMatch, paragraph_id: int, mapping: ParagraphMapping, user) -> None:
    # The party answered the earlier wording. When that changed, nobody has yet said the answer fits the new one.
    basis = match.basis_kind if mapping.kind in SAME_WORDING else ResponseMatch.BasisKind.UNREVIEWED
    ResponseMatch.objects.get_or_create(
        source_paragraph_id=paragraph_id, responding_party_id=match.responding_party_id,
        defaults={
            "responding_paragraph_id": match.responding_paragraph_id, "target_claim_id": match.target_claim_id,
            "stance": match.stance, "basis_kind": basis, "rule_reference": match.rule_reference,
            "qualification_text": match.qualification_text, "summary": match.summary,
            "carried_by": mapping, "reviewed_by": user,
        },
    )


def carry(plans: list[Plan], held: dict[int, Held], user) -> dict[int, list[str]]:
    """Add the chosen links to the new paragraphs. Returns {mapping id: allegation IDs now on its new paragraph}.

    Two old paragraphs joined into one may have been answered differently by the same party. Neither answer is
    right for the joined paragraph, so neither is copied; both stay listed as not moved.
    """
    answers = defaultdict(list)  # (new paragraph, party) -> [(match, mapping)]
    carried: dict[int, list[str]] = {}
    for plan in plans:
        mapping, new_pid = plan.mapping, plan.mapping.new_paragraph_id
        if mapping.old_paragraph_id is None:
            continue
        mine = held[mapping.old_paragraph_id]
        _take_back(plan, mine)
        if new_pid is None:
            continue
        for link in mine.claims:
            if plan.claims is not None and link.claim_id not in plan.claims:
                continue
            ParagraphClaimLink.objects.get_or_create(
                paragraph_id=new_pid, claim_id=link.claim_id,
                defaults={"role": link.role, "note": link.note, "carried_by": mapping, "created_by": user},
            )
            carried.setdefault(mapping.id, []).append(link.claim.local_id)
        for fact in mine.facts:
            if plan.facts is None or fact.id in plan.facts:
                ParagraphFactLink.objects.get_or_create(
                    paragraph_id=new_pid, proposition_id=fact.id,
                    defaults={"carried_by": mapping, "created_by": user},
                )
        for match in mine.responses:
            if plan.responses is None or match.id in plan.responses:
                answers[(new_pid, match.responding_party_id)].append((match, mapping))
    for (new_pid, _party), rows in answers.items():
        if len({match.stance for match, _ in rows}) == 1:
            _copy_response(rows[0][0], new_pid, rows[0][1], user)
    return carried


# --------------------------------------------------------------------------- what is left behind


def _placed(to_version_id: int) -> tuple[set[int], set[int], list[tuple]]:
    """(claim ids, fact ids, [(paragraph, party, mapping)]) already on the new version."""
    claims = set(ParagraphClaimLink.objects.filter(paragraph__family_version_id=to_version_id)
                 .values_list("claim_id", flat=True))
    facts = set(ParagraphFactLink.objects.filter(paragraph__family_version_id=to_version_id)
                .values_list("proposition_id", flat=True))
    legacy = ParagraphAnchor.objects.filter(
        family_version_id=to_version_id, pleading_paragraph__isnull=False,
    ).values("pleading_paragraph_id")
    from caseorg_legal.analysis.models import FactualProposition

    facts |= set(FactualProposition.objects.filter(paragraph_id__in=legacy).values_list("id", flat=True))
    answers = list(ResponseMatch.objects.filter(source_paragraph__family_version_id=to_version_id)
                   .values_list("source_paragraph_id", "responding_party_id", "carried_by_id"))
    return claims, facts, answers


def pending(proceeding, mappings) -> dict[int, Held]:
    """{old paragraph id: links not on the new version}. ``mappings`` must share one pair of versions."""
    mappings = [m for m in mappings if m.old_paragraph_id]
    if not mappings:
        return {}
    first = mappings[0]
    claims, facts, answers = _placed(first.to_version_id)
    targets, ids = defaultdict(set), defaultdict(set)
    for old, new, pk in ParagraphMapping.objects.filter(
        from_version_id=first.from_version_id, to_version_id=first.to_version_id,
        old_paragraph_id__in={m.old_paragraph_id for m in mappings},
    ).exclude(status=ParagraphMapping.Status.DISMISSED).values_list("old_paragraph_id", "new_paragraph_id", "id"):
        ids[old].add(pk)
        if new is not None:
            targets[old].add(new)
    held = held_by(proceeding, {m.old_paragraph_id: m.old_paragraph for m in mappings}.values())
    out = {}
    for old, mine in held.items():
        answered = {party for para, party, by in answers if para in targets[old] or by in ids[old]}
        out[old] = Held(
            claims=[c for c in mine.claims
                    if c.claim_id not in claims and c.claim.status not in ClaimIssue.NOT_ADVANCED],
            facts=[f for f in mine.facts if f.id not in facts],
            responses=[r for r in mine.responses if r.responding_party_id not in answered],
        )
    return out


def serialize_all(held: dict[int, Held]) -> dict[int, dict]:
    kept = kept_roles(r.responding_party for h in held.values() for r in h.responses)
    return {pk: serialize_held(h, kept) for pk, h in held.items()}


def serialize_held(held: Held, kept: dict | None = None) -> dict:
    """An answer recorded for a merged person's own role has the kept one's name (``cases.roles.kept_roles``)."""
    kept = kept_roles(r.responding_party for r in held.responses) if kept is None else kept
    return {
        "claims": [{"id": c.claim_id, "local_id": c.claim.local_id, "title": c.claim.title} for c in held.claims],
        "facts": [{"id": f.id, "local_id": f.local_id, "title": f.text} for f in held.facts],
        "responses": [
            {"id": r.id, "party_id": r.responding_party_id, "title": kept.get(r.responding_party_id, r.responding_party).party.display_name,
             "stance": r.stance, "stance_label": r.get_stance_display()}
            for r in held.responses
        ],
    }


def is_empty(held: Held | None) -> bool:
    return held is None or not (held.claims or held.facts or held.responses)


def accounting(proceeding, mappings) -> dict:
    """Every link of the earlier version's compared paragraphs, counted once each by where it ended up."""
    olds = {m.old_paragraph_id: m.old_paragraph for m in mappings if m.old_paragraph_id}
    out = {kind: {"before": 0, "moved": 0, "history": 0, "withdrawn": 0, "unresolved": 0}
           for kind in ("claims", "facts", "responses")}
    if not olds:
        return out
    held, left = held_by(proceeding, olds.values()), pending(proceeding, mappings)
    history = {m.old_paragraph_id for m in mappings if m.outcome.get("removed_disposition") == "retain_historical"}
    placed_claims, _facts, _answers = _placed(mappings[0].to_version_id)
    for old, mine in held.items():
        for kind in out:
            rows, waiting = getattr(mine, kind), {r.id for r in getattr(left[old], kind)}
            for row in rows:
                if row.id in waiting:
                    end = "history" if old in history else "unresolved"
                elif kind == "claims" and row.claim_id not in placed_claims:
                    end = "withdrawn"
                else:
                    end = "moved"
                out[kind]["before"] += 1
                out[kind][end] += 1
    return out


# --------------------------------------------------------------------------- relink from Document checks


def relink_options(item: ReviewQueueItem) -> dict:
    """What can still be moved for a document check, and the paragraphs it can move to (likely ones marked)."""
    from .amendment_match import similar_paragraphs
    from .services import _format_para_locator

    mapping = item.mapping
    if mapping is None or mapping.old_paragraph_id is None or item.to_version_id is None:
        return {"left": serialize_held(Held()), "targets": []}
    news = list(
        visible_paragraphs(item.proceeding)
        .filter(family_version_id=item.to_version_id, kind=ParagraphAnchor.Kind.PARAGRAPH).order_by("order", "id")
    )
    likely = set(
        ParagraphMapping.objects.filter(
            from_version_id=mapping.from_version_id, to_version_id=mapping.to_version_id,
            old_paragraph_id=mapping.old_paragraph_id, new_paragraph__isnull=False,
        ).exclude(status=ParagraphMapping.Status.DISMISSED).values_list("new_paragraph_id", flat=True)
    ) or {p.id for p in similar_paragraphs(mapping.old_paragraph, news)}
    return {
        "left": serialize_held(pending(item.proceeding, [mapping]).get(mapping.old_paragraph_id, Held())),
        "targets": [
            {"id": p.id, "label": _format_para_locator(p), "text": p.effective_text, "likely": p.id in likely}
            for p in news
        ],
    }


def _ids(data: dict, key: str) -> set[int]:
    raw = data.get(key) or []
    if not isinstance(raw, list) or any(isinstance(v, bool) or not isinstance(v, int) for v in raw):
        raise ValueError(f"{key} must be a list of IDs.")
    return set(raw)


@transaction.atomic
def relink(item: ReviewQueueItem, data: dict, user) -> bool:
    """Move the chosen links to the chosen paragraph. True when nothing is left behind for this check."""
    options = relink_options(item)
    target = data.get("to_paragraph_id")
    if target not in {t["id"] for t in options["targets"]}:
        raise ValueError("Choose a paragraph of the new version to link to.")
    chosen = {kind: _ids(data, key) for kind, key in
              (("claims", "claim_ids"), ("facts", "fact_ids"), ("responses", "response_ids"))}
    if not any(chosen.values()):
        raise ValueError("Choose at least one allegation, fact or response to link.")
    for kind, ids in chosen.items():
        if ids - {row["id"] for row in options["left"][kind]}:
            raise ValueError("Some of these are already linked or no longer on the earlier paragraph. Reload and try again.")
    mapping = item.mapping
    held = held_by(item.proceeding, [mapping.old_paragraph])[mapping.old_paragraph_id]
    for link in held.claims:
        if link.claim_id in chosen["claims"]:
            ParagraphClaimLink.objects.get_or_create(
                paragraph_id=target, claim_id=link.claim_id,
                defaults={"role": link.role, "note": link.note, "carried_by": mapping, "created_by": user},
            )
    for fact in held.facts:
        if fact.id in chosen["facts"]:
            ParagraphFactLink.objects.get_or_create(
                paragraph_id=target, proposition_id=fact.id, defaults={"carried_by": mapping, "created_by": user},
            )
    for match in held.responses:
        if match.id not in chosen["responses"]:
            continue
        if ResponseMatch.objects.filter(
            source_paragraph_id=target, responding_party_id=match.responding_party_id
        ).exists():
            raise ValueError(
                f"{shown(match.responding_party).party.display_name} already has an answer recorded on that paragraph."
            )
        _copy_response(match, target, mapping, user)
    return is_empty(pending(item.proceeding, [mapping]).get(mapping.old_paragraph_id))


# --------------------------------------------------------------------------- undo


def can_undo(to_version: DocumentFamilyVersion, mappings) -> bool:
    confirmed = [m for m in mappings if m.status == ParagraphMapping.Status.CONFIRMED]
    return bool(confirmed) and not _in_effect(to_version) and all(m.outcome.get("undoable") for m in confirmed)


def _in_effect(version: DocumentFamilyVersion) -> bool:
    return version.is_current or version.status == DocumentFamilyVersion.Status.ACTIVE


@transaction.atomic
def undo(family: DocumentFamily, from_version, to_version, user) -> dict:
    """Take back a confirmed comparison: its links, its document checks and any claims it withdrew."""
    family = DocumentFamily.objects.select_for_update().get(pk=family.pk)
    to_version = family.versions.get(pk=to_version.pk)
    mappings = list(ParagraphMapping.objects.filter(
        family=family, from_version=from_version, to_version=to_version, status=ParagraphMapping.Status.CONFIRMED,
    ))
    if not mappings:
        raise ValueError("There is no confirmed comparison of these versions to undo.")
    if _in_effect(to_version):
        raise ValueError(f"Version {to_version.version_number} is already current, so its comparison can't be undone.")
    if not all(m.outcome.get("undoable") for m in mappings):
        raise ValueError("This comparison was confirmed before undo was available. Change the links by hand instead.")
    ids = [m.id for m in mappings]
    removed = 0
    for model in (ParagraphClaimLink, ParagraphFactLink, ResponseMatch):
        for row in model.objects.filter(carried_by_id__in=ids):
            row.delete()
            removed += 1
    for mapping in mappings:
        restore_withdrawn(family.proceeding, mapping)
    checks = ReviewQueueItem.objects.filter(mapping_id__in=ids)
    check_count = checks.count()
    for item in checks:
        item.delete()
    for mapping in mappings:
        mapping.status, mapping.outcome = ParagraphMapping.Status.PROPOSED, {}
        mapping.reviewed_by = mapping.reviewed_at = None
        mapping.save(update_fields=["status", "outcome", "reviewed_by", "reviewed_at"])
    audit.record(
        user, UNDONE, target=("document_version", to_version.id, str(to_version)), proceeding=family.proceeding,
        detail={"from_version": from_version.version_number, "to_version": to_version.version_number,
                "links": removed, "checks": check_count},
    )
    return {"links_removed": removed, "checks_removed": check_count}


def restore_withdrawn(proceeding, mapping: ParagraphMapping, keep: set[str] = frozenset()) -> None:
    """Give back the status of claims this comparison withdrew, unless someone has changed it since."""
    for local_id, status in (mapping.outcome.get("withdrawn") or {}).items():
        if local_id in keep:
            continue
        claim = ClaimIssue.objects.filter(
            proceeding=proceeding, local_id=local_id, status__in=ClaimIssue.NOT_ADVANCED
        ).first()
        if claim is not None:
            claim.status = status
            claim.save(update_fields=["status"])

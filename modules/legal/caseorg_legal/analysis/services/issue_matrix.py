"""Claim-element evidence matrix.

Rows: each claim, its legal elements (nested), and the factual propositions
linked to the claim or to one element. For every row: what is pleaded and each
party's position, supporting / contrary / qualifying evidence uses with the
exact passage and this proceeding's binder leaves, authority pinpoints, and
recorded gaps.

Everything is computed for one proceeding at request time from the same scope
as the claim worksheet:

- evidence is ``arguments.services.visible_uses`` (grant + policy checked now);
- pinpoints withhold quotes from copies not permitted here (authorities);
- paper locations come from this proceeding's binders only.

Counts are navigation aids. A row with no supporting source shows a coverage
gap, never a finding that the proposition is false. Adverse evidence is always
returned; the UI may emphasise one side but the server hides nothing visible.
"""

from __future__ import annotations

from collections import defaultdict

from caseorg_legal.arguments.services import also_received, fold_twins, paper_for, passage_key, use_payload, visible_uses
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.api import ParagraphRefSerializer, PositionSerializer, ProceedingPartySerializer
from caseorg_core.cases.groups import claim_side_texts
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.cases.roles import counted, show_kept

from caseorg_legal.register.visibility import visible_legacy_pleadings

from ..models import ElementProposition, FactualProposition, LegalElement, ReviewStatus
from .elements import element_payload
from .link_targets import name_the_kept, read_claim_pleadings
from .propositions import position_payload, proposition_summary

DIRECTIONS = ("supports", "contradicts", "context")


class _Paper:
    """Binder lookups, cached per (version, page) for one request."""

    def __init__(self, proceeding: Proceeding):
        self.proceeding = proceeding
        self.has_binders = proceeding.binders.exists()
        self._cache: dict[tuple[int, int | None], list[dict]] = {}

    def __call__(self, version, page) -> list[dict]:
        key = (version.id, page)
        if key not in self._cache:
            self._cache[key] = paper_for(self.proceeding, version, page) if self.has_binders else []
        return self._cache[key]


def _evidence(uses: list, paper: _Paper, user) -> dict:
    """One entry per passage of identical bytes: separately received copies list as ``also_received_as``."""
    groups: dict[str, list] = {d: [] for d in DIRECTIONS}
    for use, labels in fold_twins(uses):
        payload = {**use_payload(use, user), **also_received(labels)}
        payload["paper"] = paper(use.anchor.version, use.anchor.page_start)
        groups[use.direction].append(payload)
    return groups


def _source_counts(uses: list) -> dict:
    """Occurrences vs distinct originals: identical bytes are one original, however many copies cite it.
    ``origins`` also counts items in one reviewed source-origin group of this proceeding once."""
    from .origins import origins_count

    out = {}
    for d in DIRECTIONS:
        group = [u for u in uses if u.direction == d]
        out[d] = {
            # Identical bytes received separately cite one passage: count it once.
            "uses": len({passage_key(u.anchor) for u in group}),
            "distinct_sources": len({u.anchor.version.blob_id for u in group}),
            "origins": origins_count(group),
        }
    return out


def _draft_link_gaps(uses: list) -> list[dict]:
    if any(u.review_status == "draft" for u in uses):
        return [{"code": "unreviewed_link", "message": "Some linked passages are still drafts"}]
    return []


def _evidence_gaps(uses: list, groups: dict, paper: _Paper) -> list[dict]:
    gaps = []
    if not groups["supports"]:
        gaps.append({"code": "no_support", "message": "No supporting source recorded (a coverage gap, not proof it is false)"})
    gaps.extend(_draft_link_gaps(uses))
    if paper.has_binders and any(not p["paper"] for d in DIRECTIONS for p in groups[d]):
        gaps.append({"code": "no_paper", "message": "A cited page has no binder placement in this proceeding"})
    return gaps


def _proposition_row(prop: FactualProposition, uses: list, sc: SourceScope, paper: _Paper, user, legacy_ids) -> dict:
    groups = _evidence(uses, paper, user)
    positions = [
        position_payload(p, sc) for p in prop.positions.all()
        if p.paragraph_id is None or p.paragraph_id in legacy_ids
    ]
    gaps = _evidence_gaps(uses, groups, paper)
    if prop.dispute_state == FactualProposition.DisputeState.DISPUTED and not groups["contradicts"]:
        gaps.append({"code": "disputed_no_contrary", "message": "Disputed, but no contrary source linked: what does the other side rely on?"})
    if not positions:
        gaps.append({"code": "no_position", "message": "No party's position recorded"})
    if prop.review_status == ReviewStatus.PROPOSED:
        gaps.append({"code": "unreviewed", "message": "Proposition not yet reviewed"})
    return {
        **proposition_summary(prop),
        "positions": positions,
        "evidence": groups,
        "counts": _source_counts(uses),
        "gaps": gaps,
    }


def _link_row(link: ElementProposition, prop_rows: dict[int, dict]) -> dict:
    return {
        "link_id": link.id,
        "role": link.role,
        "role_label": link.get_role_display(),
        "reasoning": link.reasoning,
        "review_status": link.review_status,
        "proposition": prop_rows[link.proposition_id],
    }


def _pinpoints(proceeding: Proceeding, claim_ids: list[int], sc: SourceScope) -> dict:
    """Pinpoint uses on each claim (claim-level) and on each element, keyed for lookup."""
    try:
        from caseorg_legal.authorities.models import PinpointUse
        from caseorg_legal.authorities.services import use_payload as pin_payload
    except ImportError:
        return {"claim": {}, "element": {}}
    by_claim: dict[int, list] = defaultdict(list)
    by_element: dict[int, list] = defaultdict(list)
    # Pinpoints on a reasoning step belong to the step (proof map), not to the claim's own list.
    qs = PinpointUse.objects.filter(
        proceeding=proceeding, claim_id__in=claim_ids, argument__isnull=True, inference__isnull=True
    ).select_related(
        "claim", "argument__claim", "pinpoint__authority__evidence_item", "pinpoint__anchor__version__evidence_item"
    )
    for pin in qs:
        payload = pin_payload(pin, sc)
        if pin.element_id:
            by_element[pin.element_id].append(payload)
        else:
            by_claim[pin.claim_id].append(payload)
    return {"claim": by_claim, "element": by_element}


def _inferences(proceeding: Proceeding) -> dict:
    """Shown reasoning steps concluding on each element and claim, with their review prompts."""
    from .reasoning_flags import load

    r = load(proceeding)
    by_claim: dict[int, list] = defaultdict(list)
    by_element: dict[int, list] = defaultdict(list)
    for step in r.steps.values():
        row = {
            "local_id": step.local_id,
            "reasoning": _clip(step.reasoning, 160),
            "review_status": step.review_status,
            "flags": r.flags.get(step.id, []),
        }
        if step.conclusion_element_id:
            by_element[step.conclusion_element_id].append(row)
        elif step.conclusion_claim_id:
            by_claim[step.conclusion_claim_id].append(row)
    return {"claim": by_claim, "element": by_element}


def _clip(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def issue_matrix(proceeding: Proceeding, *, user=None, claim_local_id: str | None = None, include_register=False) -> dict:
    claims_qs = ClaimIssue.objects.filter(proceeding=proceeding).select_related("advanced_by__party")
    if claim_local_id:
        claims_qs = claims_qs.filter(local_id=claim_local_id)
    claims = list(claims_qs)
    claim_ids = [c.id for c in claims]

    sc = SourceScope(proceeding)
    paper = _Paper(proceeding)
    uses = visible_uses(proceeding)
    uses_by_claim: dict[int, list] = defaultdict(list)
    uses_by_prop: dict[int, list] = defaultdict(list)
    for u in uses:
        if u.claim_id:
            uses_by_claim[u.claim_id].append(u)
        if u.proposition_id:
            uses_by_prop[u.proposition_id].append(u)

    elements = list(
        LegalElement.objects.filter(claim_id__in=claim_ids).select_related("claim", "burden_party__party")
    )
    links = list(
        ElementProposition.objects.filter(claim_id__in=claim_ids)
        .select_related("proposition")
        .order_by("claim_id", "element_id", "id")
    )
    props = {
        p.id: p
        for p in FactualProposition.objects.filter(id__in={l.proposition_id for l in links}, proceeding=proceeding)
        .select_related("advanced_by__party", "paragraph__version", "event")
        .prefetch_related("positions__party__party", "positions__paragraph__version", "positions__anchor__version__evidence_item")
    }
    legacy_ids = {
        row.paragraph_id
        for prop in props.values()
        for row in (prop, *prop.positions.all())
        if row.paragraph_id
    }
    if not include_register:
        legacy_ids.update(
            row.paragraph_id for claim in claims
            for row in (*claim.paragraph_links.all(), *claim.positions.all())
            if row.paragraph_id
        )
    legacy_ids = set(visible_legacy_pleadings(proceeding, legacy_ids).values_list("pk", flat=True))
    props = {pid: prop for pid, prop in props.items() if prop.paragraph_id is None or prop.paragraph_id in legacy_ids}
    links = [l for l in links if l.proposition_id in props]
    show_kept((claims, "advanced_by"), (elements, "burden_party"), (props.values(), "advanced_by"),
              ([x for prop in props.values() for x in prop.positions.all()], "party"))
    prop_rows = {pid: _proposition_row(p, uses_by_prop[pid], sc, paper, user, legacy_ids) for pid, p in props.items()}
    pins = _pinpoints(proceeding, claim_ids, sc)
    steps = _inferences(proceeding)

    out_claims = []
    for claim in claims:
        claim_elements = [e for e in elements if e.claim_id == claim.id]
        claim_links = [l for l in links if l.claim_id == claim.id]
        element_rows = []
        for e in claim_elements:
            e_links = [_link_row(l, prop_rows) for l in claim_links if l.element_id == e.id]
            gaps = []
            if not any(
                link["review_status"] != ReviewStatus.REJECTED
                and link["role"] in (ElementProposition.Role.SUPPORTS, ElementProposition.Role.NECESSARY)
                for link in e_links
            ):
                gaps.append({"code": "element_unsupported", "message": "No proposition recorded that establishes this element"})
            if e.review_status != ReviewStatus.REVIEWED:
                gaps.append({"code": "element_unreviewed", "message": "Element not yet checked against current law for this proceeding"})
            if not pins["element"].get(e.id):
                gaps.append({"code": "no_authority", "message": "No authority pinpoint for this element"})
            element_rows.append({
                **element_payload(e),
                "authorities": pins["element"].get(e.id, []),
                "inferences": steps["element"].get(e.id, []),
                "propositions": e_links,
                "gaps": gaps,
            })
        direct = uses_by_claim[claim.id]
        if include_register:
            paragraphs, register_paragraphs, positions = read_claim_pleadings(claim, branch=None)
        else:
            paragraphs = ParagraphRefSerializer(
                [link.paragraph for link in claim.paragraph_links.select_related("paragraph__version")
                 if link.paragraph_id in legacy_ids and link.paragraph.version.is_current], many=True,
            ).data
            register_paragraphs = []
            positions = PositionSerializer(
                [position for position in claim.positions.all()
                 if position.paragraph_id is None or position.paragraph_id in legacy_ids], many=True,
            ).data
        claim_gaps = []
        if not claim_elements:
            claim_gaps.append({"code": "no_elements", "message": "No legal elements recorded for this allegation"})
        if not direct and not claim_links:
            claim_gaps.append({"code": "no_evidence", "message": "No evidence or proposition linked yet"})
        claim_gaps.extend(_draft_link_gaps(direct))
        out_claims.append({
            "id": claim.id,
            "local_id": claim.local_id,
            "title": claim.title,
            "status": claim.status,
            "advanced_by": ProceedingPartySerializer(claim.advanced_by).data if claim.advanced_by_id else None,
            # Both sides as chosen (groups by name), and how the parties against are joined.
            **claim_side_texts(claim),
            "pleaded": paragraphs,
            "register_pleaded": register_paragraphs,
            "positions": positions,
            "evidence": _evidence(direct, paper, user),
            "counts": _source_counts(direct),
            "authorities": pins["claim"].get(claim.id, []),
            "inferences": steps["claim"].get(claim.id, []),
            "elements": element_rows,
            "propositions": [_link_row(l, prop_rows) for l in claim_links if l.element_id is None],
            "gaps": claim_gaps,
        })

    name_the_kept([row["party"] for claim in out_claims for row in claim["positions"]])
    return {
        "proceeding": proceeding.code,
        "has_binders": paper.has_binders,
        "parties": ProceedingPartySerializer(
            counted(proceeding.parties.select_related("party")).order_by("id"), many=True
        ).data,
        "claims": out_claims,
    }

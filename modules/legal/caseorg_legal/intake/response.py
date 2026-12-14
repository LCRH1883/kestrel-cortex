"""Path B: answer a pleading served on us (Response to Civil Claim, Form 2; Response to Counterclaim, Form 4).

Each fact paragraph of the served pleading is answered once per responding party (register ResponseMatch, which
also keeps the claims' positions in step). Each relief item is answered once per responding party
(ReliefResponse). Relief items can be taken from the served pleading's relief part, for confirmation.
"""

from __future__ import annotations

import re

from django.db import transaction
from django.db.models import Q

from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_legal.register import paragraph_detect
from caseorg_legal.register import services as register_services
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ResponseMatch
from caseorg_legal.relief import services as relief_services
from caseorg_legal.relief.models import ReliefParty, ReliefResponse, ReliefSought

from .models import PleadingDraft
from .suggest import text_version

# Served pleading type -> our response's register type.
RESPONSE_TYPE = {"nocc": "response_civil_claim", "counterclaim": "response_counterclaim"}
FACT_STANCES = (ResponseMatch.Stance.ADMITS, ResponseMatch.Stance.DENIES, ResponseMatch.Stance.NO_KNOWLEDGE)
RELIEF_STANCES = (ReliefResponse.Stance.CONSENTS, ReliefResponse.Stance.OPPOSES, ReliefResponse.Stance.NO_POSITION)
PART_RE = re.compile(r"^part\s+(\d+)", re.IGNORECASE)


class ResponseError(ValueError):
    """A step the rules refuse; the message is shown to the user."""


def part_kind(part: str) -> str:
    """Form 1 / Form 3: Part 1 facts, Part 2 relief, Part 3 legal basis."""
    m = PART_RE.match(part or "")
    return {"1": "facts", "2": "relief", "3": "legal"}.get(m.group(1) if m else "", "other")


def can_answer(family: DocumentFamily) -> bool:
    if family.doc_type.code not in RESPONSE_TYPE or family.filed_by == DocumentFamily.FiledBy.US:
        return False
    return not (family.party_id and family.party.side == ProceedingParty.Side.OURS)


def open_response(family: DocumentFamily) -> PleadingDraft | None:
    return family.response_drafts.filter(filed_version__isnull=True).first()


def served_version(family: DocumentFamily) -> DocumentFamilyVersion | None:
    """The served pleading's version whose paragraphs are answered: one with paragraphs, else the text version."""
    with_paras = family.versions.filter(paragraphs__isnull=False).distinct()
    return with_paras.filter(is_current=True).first() or with_paras.order_by("-version_number").first() or text_version(family)


def ensure_paragraphs(proceeding: Proceeding, family: DocumentFamily, user) -> DocumentFamilyVersion | None:
    """Find the served pleading's numbered paragraphs if none are recorded yet. Failures leave it to the user."""
    version = served_version(family)
    if version is not None and not version.paragraphs.exists() and version.document_version_id:
        try:
            paragraph_detect.detect_and_store(proceeding, family.id, version.id, user)
        except ValueError:
            pass
    return version


def responding_parties(draft: PleadingDraft) -> list[ProceedingParty]:
    return [link.party for link in draft.party_links.select_related("party__party")]


def _check_parties(proceeding: Proceeding, party_ids) -> list[ProceedingParty]:
    if not isinstance(party_ids, list) or not party_ids or not all(isinstance(x, int) for x in party_ids):
        raise ResponseError("Choose who the response is for.")
    parties = list(
        ProceedingParty.objects.filter(proceeding=proceeding, id__in=party_ids)
        .exclude(status=ProceedingParty.Status.REMOVED)
        .select_related("party")
    )
    if len(parties) != len(set(party_ids)):
        raise ResponseError("Choose parties from this case.")
    if any(p.side != ProceedingParty.Side.OURS for p in parties):
        raise ResponseError("A response is made for parties on our side.")
    return sorted(parties, key=lambda p: party_ids.index(p.id))


@transaction.atomic
def create_response(proceeding: Proceeding, family: DocumentFamily, user, party_ids) -> PleadingDraft:
    from . import services  # the shared draft plumbing

    if not can_answer(family):
        raise ResponseError("Only a notice of civil claim or counterclaim filed by another party can be answered here.")
    if open_response(family) is not None:
        raise ResponseError("This pleading already has a response draft.")
    parties = _check_parties(proceeding, party_ids)
    ensure_paragraphs(proceeding, family, user)
    draft = services.start_draft(
        proceeding,
        user,
        form=PleadingDraft.Form.RESPONSE,
        doc_type_code=RESPONSE_TYPE[family.doc_type.code],
        lead=parties[0],
        answers=family,
        parties=parties,
    )
    return draft


def _common(values: list[str]) -> str:
    """One answer when every responding party gives the same one; 'mixed' when they differ; '' if none."""
    if not values or all(v == "" for v in values):
        return ""
    return values[0] if len(set(values)) == 1 else "mixed"


def paragraphs(family: DocumentFamily | None) -> list[ParagraphAnchor]:
    """The served pleading's recorded paragraphs, in order."""
    version = served_version(family) if family is not None else None
    if version is None:
        return []
    return list(version.paragraphs.prefetch_related("claim_links__claim").order_by("order", "id"))


def relief_items(proceeding_id: int, paras: list[ParagraphAnchor]) -> list[ReliefSought]:
    """Relief taken from the served pleading, plus relief another party seeks that names no paragraph."""
    ids = [p.id for p in paras]
    opposing_seeks = ReliefParty.objects.filter(
        relation=ReliefParty.Relation.SOUGHT_BY, party__side=ProceedingParty.Side.OPPOSING
    ).values("relief_id")
    return list(
        ReliefSought.objects.filter(proceeding_id=proceeding_id)
        .exclude(status=ReliefSought.Status.ABANDONED)
        .filter(Q(source_paragraph_id__in=ids) | Q(source_paragraph__isnull=True, id__in=opposing_seeks))
        .select_related("source_paragraph")
        .order_by("order", "id")
    )


def answers_payload(draft: PleadingDraft) -> dict:
    return {
        "draft_id": draft.id,
        "filed": draft.filed_version_id is not None,
        **answers_for(draft.proceeding_id, draft.answers, responding_parties(draft)),
    }


def answers_for(proceeding_id: int, family: DocumentFamily, parties: list[ProceedingParty]) -> dict:
    """The served pleading's paragraphs and relief with the answers the parties have recorded."""
    party_ids = [p.id for p in parties]
    paras = paragraphs(family)
    matches: dict[tuple[int, int], str] = {
        (m.source_paragraph_id, m.responding_party_id): m.stance
        for m in ResponseMatch.objects.filter(source_paragraph__in=paras, responding_party_id__in=party_ids)
    }
    items = relief_items(proceeding_id, paras)
    answers: dict[tuple[int, int], str] = {
        (r.relief_id, r.party_id): ("" if r.stance == ReliefResponse.Stance.NOT_ANSWERED else r.stance)
        for r in ReliefResponse.objects.filter(relief__in=items, party_id__in=party_ids)
    }
    sourced = {r.source_paragraph_id for r in items if r.source_paragraph_id}
    rows = []
    for p in paras:
        kind = part_kind(p.part)
        rows.append({
            "id": p.id,
            "part": p.part,
            "kind": kind,
            "label": p.label,
            "text": (p.corrected_text or p.text)[:1200],
            "claims": sorted({link.claim.local_id for link in p.claim_links.all()}),
            "stance": _common([matches.get((p.id, pid), "") for pid in party_ids]),
            "relief_recorded": p.id in sourced,
        })
    facts = [r for r in rows if r["kind"] == "facts"]
    relief_rows = [
        {
            "id": r.id,
            "local_id": r.local_id,
            "wording": r.wording,
            "paragraph": r.source_paragraph.label if r.source_paragraph_id else "",
            "stance": _common([answers.get((r.id, pid), "") for pid in party_ids]),
        }
        for r in items
    ]
    return {
        "parties": [{"id": p.id, "name": p.party.name, "role_label": p.get_role_display()} for p in parties],
        "paragraphs": rows,
        "relief": relief_rows,
        "counts": {
            "facts": len(facts),
            "facts_answered": sum(1 for r in facts if r["stance"] and r["stance"] != "mixed"),
            "relief": len(relief_rows),
            "relief_answered": sum(1 for r in relief_rows if r["stance"] and r["stance"] != "mixed"),
        },
    }


def _editable(draft: PleadingDraft) -> None:
    if draft.filed_version_id:
        raise ResponseError("This response has been filed; its answers are kept as filed.")


@transaction.atomic
def set_paragraph_stance(draft: PleadingDraft, paragraph_ids, stance: str, user) -> None:
    _editable(draft)
    if stance not in (*FACT_STANCES, ""):
        raise ResponseError("Answer Admitted, Denied or Outside knowledge.")
    valid = {p.id for p in paragraphs(draft.answers)}
    if not isinstance(paragraph_ids, list) or not paragraph_ids or not set(paragraph_ids) <= valid:
        raise ResponseError("Choose paragraphs of the pleading being answered.")
    parties = responding_parties(draft)
    if stance == "":
        ResponseMatch.objects.filter(
            source_paragraph_id__in=paragraph_ids, responding_party__in=parties
        ).delete()
        return
    for party in parties:
        register_services.match_response_to_paragraphs(
            draft.proceeding,
            user,
            {
                "source_paragraph_ids": paragraph_ids,
                "responding_party_id": party.id,
                "stance": stance,
                "basis_kind": ResponseMatch.BasisKind.EXPRESS,
            },
        )


@transaction.atomic
def set_relief_stance(draft: PleadingDraft, relief_id, stance: str) -> None:
    _editable(draft)
    if stance not in (*RELIEF_STANCES, ""):
        raise ResponseError("Answer Consents, Opposes or Takes no position.")
    item = next((r for r in relief_items(draft.proceeding_id, paragraphs(draft.answers)) if r.id == relief_id), None)
    if item is None:
        raise ResponseError("Choose relief sought in the pleading being answered.")
    for party in responding_parties(draft):
        if stance == "":
            ReliefResponse.objects.filter(relief=item, party=party).delete()
        else:
            ReliefResponse.objects.update_or_create(relief=item, party=party, defaults={"stance": stance})


@transaction.atomic
def relief_from_paragraphs(draft: PleadingDraft, paragraph_ids) -> list[ReliefSought]:
    """Record the served pleading's relief paragraphs as relief items (sought by its filer, against us)."""
    _editable(draft)
    paras = {p.id: p for p in paragraphs(draft.answers) if part_kind(p.part) == "relief"}
    if not isinstance(paragraph_ids, list) or not paragraph_ids or not set(paragraph_ids) <= set(paras):
        raise ResponseError("Choose paragraphs from the pleading's relief part.")
    taken = set(ReliefSought.objects.filter(source_paragraph_id__in=paragraph_ids).values_list("source_paragraph_id", flat=True))
    filer = draft.answers.party_id
    against = [p.id for p in responding_parties(draft)]
    created = []
    for pid in paragraph_ids:
        if pid in taken:
            continue
        p = paras[pid]
        item = relief_services.create_relief(
            draft.proceeding, {"wording": (p.corrected_text or p.text)[:4000], "source_paragraph": p}
        )
        if filer:
            relief_services.set_side(item, ReliefParty.Relation.SOUGHT_BY, party_ids=[filer], group_ids=[], joinder=None)
        relief_services.set_side(item, ReliefParty.Relation.AGAINST, party_ids=against, group_ids=[], joinder=None)
        created.append(item)
    return created

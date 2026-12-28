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
from caseorg_core.cases.roles import kept_roles, own_first, standing
from caseorg_legal.register import answer_progress, paragraph_detect
from caseorg_legal.register import services as register_services
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ResponseMatch
from caseorg_legal.register.visibility import current_pleading_versions, permitted_pleading_paragraphs
from caseorg_legal.relief import services as relief_services
from caseorg_legal.relief.models import ReliefParty, ReliefResponse, ReliefSought

from .models import PleadingDraft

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


def ensure_paragraphs(proceeding: Proceeding, family: DocumentFamily, user) -> None:
    """Read the pleading and its additions. Do not fall back to an earlier amendment."""
    versions = current_pleading_versions(proceeding).filter(family_id=family.id)
    if not versions:
        raise ResponseError("There is no current pleading available to answer.")
    for version in versions:
        if version.document_version_id and not version.paragraphs.exists():
            try:
                paragraph_detect.detect_and_store(proceeding, family.id, version.id, user)
            except ValueError:
                pass  # a scan or unnumbered pleading can still be transcribed by hand


def responding_parties(draft: PleadingDraft) -> list[ProceedingParty]:
    return [link.party for link in draft.party_links.filter(recipient=False).select_related("party__party")]


def _check_parties(proceeding: Proceeding, party_ids) -> list[ProceedingParty]:
    if not isinstance(party_ids, list) or not party_ids or not all(type(x) is int and 0 < x < 2**63 for x in party_ids):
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
    if family is None:
        return []
    case = family.proceeding
    versions = current_pleading_versions(case).filter(family=family)
    rows = permitted_pleading_paragraphs(case, versions).filter(left_out=False, kind=ParagraphAnchor.Kind.PARAGRAPH)
    rows = rows.prefetch_related("claim_links__claim").order_by("family_version__version_number", "order", "id")
    return [p for p in rows if p.effective_text.strip()]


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


def _one_each(rows, orders: dict[int, list[int]], about: str, by: str) -> tuple[list, list]:
    """(the answer that stands for each person, their other ones). ``orders``: {person: ``cases.roles.own_first``}. The
    rows are only for showing: ``by`` is put on the person, and none may be saved."""
    found = {(getattr(r, about), getattr(r, by)): r for r in rows}
    taken, others = [], []
    for subject in dict.fromkeys(key[0] for key in found):
        for person, order in orders.items():
            theirs = [found[subject, pk] for pk in order if (subject, pk) in found]
            for row in theirs:
                setattr(row, by, person)
            taken += theirs[:1]
            others += theirs[1:]
    return taken, others


def answers_for(proceeding_id: int, family: DocumentFamily, parties: list[ProceedingParty]) -> dict:
    """The served pleading's paragraphs and relief with the answers the parties have recorded."""
    # Everything recorded for a person counts, also for a record merged into theirs: one answer each, their own first.
    orders = {p.id: own_first(p) for p in standing(parties)}
    party_ids = list(orders)
    everyone = [pk for order in orders.values() for pk in order]
    paras = paragraphs(family)
    # One count for the whole app (register/answer_progress.py). An answer that does not count is not shown as given.
    recorded = list(
        answer_progress.visible_matches(Proceeding(pk=proceeding_id)).filter(
            source_paragraph__in=paras, responding_party_id__in=everyone
        )
    )
    recorded, others = _one_each(recorded, orders, "source_paragraph_id", "responding_party_id")
    matches: dict[tuple[int, int], str] = {
        (m.source_paragraph_id, m.responding_party_id): m.stance
        for m in recorded if answer_progress.counts_as(m) == answer_progress.ANSWERED
    }
    to_check = {m.source_paragraph_id for m in recorded if answer_progress.counts_as(m) == answer_progress.TO_CHECK}
    differs = {
        m.source_paragraph_id for m in others
        if answer_progress.counts_as(m) in (answer_progress.ANSWERED, answer_progress.TO_CHECK)
        and matches.get((m.source_paragraph_id, m.responding_party_id)) != m.stance
    }
    progress = answer_progress.measure(paras, recorded, party_ids)
    items = relief_items(proceeding_id, paras)
    given, more = _one_each(
        ReliefResponse.objects.filter(relief__in=items, party_id__in=everyone).exclude(
            stance=ReliefResponse.Stance.NOT_ANSWERED), orders, "relief_id", "party_id")
    answers: dict[tuple[int, int], str] = {(r.relief_id, r.party_id): r.stance for r in given}
    relief_differs = {r.relief_id for r in more if answers[r.relief_id, r.party_id] != r.stance}
    sourced = {r.source_paragraph_id for r in items if r.source_paragraph_id}
    rows = []
    for p in paras:
        kind = part_kind(p.part)
        rows.append({
            "id": p.id,
            "part": p.part,
            "kind": kind,
            "label": p.label,
            "text": p.effective_text[:1200],
            "claims": sorted({link.claim.local_id for link in p.claim_links.all()}),
            "stance": _common([matches.get((p.id, pid), "") for pid in party_ids]),
            "to_check": p.id in to_check,
            "merged_differ": p.id in differs,
            "relief_recorded": p.id in sourced,
        })
    # With no part that states facts, nothing is offered here to answer, so nothing is counted.
    has_facts = progress.unit == "facts"
    relief_rows = [
        {
            "id": r.id,
            "local_id": r.local_id,
            "wording": r.wording,
            "paragraph": r.source_paragraph.label if r.source_paragraph_id else "",
            "stance": _common([answers.get((r.id, pid), "") for pid in party_ids]),
            "merged_differ": r.id in relief_differs,
        }
        for r in items
    ]
    kept = kept_roles(parties)
    return {
        "parties": [{"id": p.id, "name": kept.get(p.id, p).party.name, "role_label": p.get_role_display()} for p in parties],
        "paragraphs": rows,
        "relief": relief_rows,
        "counts": {
            "facts": len(progress.counted) if has_facts else 0,
            "facts_answered": progress.answered_by_all(party_ids) if has_facts else 0,
            "relief": len(relief_rows),
            "relief_answered": sum(1 for r in relief_rows if r["stance"] and r["stance"] != "mixed"),
        },
    }


def _editable(draft: PleadingDraft) -> None:
    if draft.filed_version_id:
        raise ResponseError("This response has been filed; its answers are kept as filed.")


def _clear(rows, party: ProceedingParty, about: str, by: str) -> None:
    """Take off the answer shown for this person; one held under another of their records stays."""
    order = own_first(party)
    shown, _ = _one_each(rows.filter(**{f"{by}__in": order}), {party.pk: order}, about, by)
    rows.model.objects.filter(pk__in=[r.pk for r in shown]).delete()


@transaction.atomic
def set_paragraph_stance(draft: PleadingDraft, paragraph_ids, stance: str, user) -> None:
    _editable(draft)
    if stance not in (*FACT_STANCES, ""):
        raise ResponseError("Answer Admitted, Denied or Outside knowledge.")
    valid = {p.id for p in paragraphs(draft.answers)}
    if not isinstance(paragraph_ids, list) or not paragraph_ids or any(
        type(pk) is not int or pk not in valid for pk in paragraph_ids
    ):
        raise ResponseError("Choose paragraphs of the pleading being answered.")
    parties = standing(responding_parties(draft))
    if stance == "":
        for party in parties:
            rows = answer_progress.visible_matches(draft.proceeding).filter(source_paragraph_id__in=paragraph_ids)
            _clear(rows, party, "source_paragraph_id", "responding_party_id")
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
    for party in standing(responding_parties(draft)):
        if stance == "":
            _clear(item.responses.all(), party, "relief_id", "party_id")
        else:
            held = set(item.responses.values_list("party_id", flat=True))
            holder = next((pk for pk in own_first(party) if pk in held), party.pk)
            ReliefResponse.objects.update_or_create(relief=item, party_id=holder, defaults={"stance": stance})


@transaction.atomic
def relief_from_paragraphs(draft: PleadingDraft, paragraph_ids) -> list[ReliefSought]:
    """Record the served pleading's relief paragraphs as relief items (sought by its filer, against us)."""
    _editable(draft)
    paras = {p.id: p for p in paragraphs(draft.answers) if part_kind(p.part) == "relief"}
    if not isinstance(paragraph_ids, list) or not paragraph_ids or any(
        type(pk) is not int or pk not in paras for pk in paragraph_ids
    ):
        raise ResponseError("Choose paragraphs from the pleading's relief part.")
    taken = set(ReliefSought.objects.filter(source_paragraph_id__in=paragraph_ids).values_list("source_paragraph_id", flat=True))
    filer = draft.answers.party_id
    against = [p.id for p in responding_parties(draft)]
    created = []
    for pid in dict.fromkeys(paragraph_ids):
        if pid in taken:
            continue
        p = paras[pid]
        item = relief_services.create_relief(
            draft.proceeding, {"wording": p.effective_text[:4000], "source_paragraph": p}
        )
        if filer:
            relief_services.set_side(item, ReliefParty.Relation.SOUGHT_BY, party_ids=[filer], group_ids=[], joinder=None)
        relief_services.set_side(item, ReliefParty.Relation.AGAINST, party_ids=against, group_ids=[], joinder=None)
        created.append(item)
    return created

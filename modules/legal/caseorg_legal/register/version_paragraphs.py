"""The paragraphs of a pleading version, their allegations and the answers to them."""

from __future__ import annotations

import re

from django.db import transaction
from django.db.models import Prefetch, prefetch_related_objects
from django.http import Http404

from caseorg_core.cases.models import ClaimIssue, Position, Proceeding, ProceedingParty
from caseorg_core.cases.roles import kept_roles, own_first, shown
from caseorg_core.citations.models import Anchor

from . import (
    answer_progress, filers, paragraph_detect, paragraph_edit, paragraph_marks, paragraph_numbering, paragraph_pages,
)
from .match_suggestions import require_current_review
from .visibility import permitted_pleading_paragraphs, visible_family_versions
from .models import ParagraphAnchor, ParagraphClaimLink, ResponseMatch
from .service_shared import _int_or_none


def _fill_marks(proceeding: Proceeding, dfv, paras: list[ParagraphAnchor]) -> None:
    """Paragraphs recorded before marks were kept get theirs worked out once, here."""
    if any(p.marks is None for p in paras):
        paragraph_marks.refresh(proceeding, dfv, paras, only_missing=True)
        ParagraphAnchor.objects.bulk_update(paras, ["marks"])


def list_version_paragraphs(proceeding: Proceeding, family_id: int, version_id: int) -> dict:
    dfv = (
        visible_family_versions(proceeding).filter(family_id=family_id, id=version_id)
        .select_related("family__doc_type", "document_version__evidence_item")
        .prefetch_related(
            Prefetch(
                "paragraphs",
                queryset=ParagraphAnchor.objects.prefetch_related(
                    Prefetch("claim_links", queryset=ParagraphClaimLink.objects.select_related("claim")),
                    Prefetch(
                        "response_matches",
                        queryset=answer_progress.visible_matches(proceeding).select_related(
                            "responding_party__party",
                            "responding_paragraph__family_version__family",
                            "target_claim",
                        ),
                    ),
                ).order_by("order", "id"),
            )
        )
        .first()
    )
    if dfv is None:
        raise Http404("Document version not found.")

    # An answer recorded for a merged person's own role is shown under the name of the person kept.
    kept = kept_roles(rm.responding_party for p in dfv.paragraphs.all() for rm in p.response_matches.all())
    _fill_marks(proceeding, dfv, list(dfv.paragraphs.all()))
    paragraphs = []
    for p in dfv.paragraphs.all():
        paragraphs.append(
            {
                "id": p.id,
                # Struck-out (removed) and underlined (added) text as printed in an amended pleading.
                "marks": paragraph_marks.shown(p),
                # Kept in the list but not part of the content: not searched, counted or compared.
                "left_out": p.left_out,
                "part": p.part,
                "kind": p.kind,
                "level": p.level,
                "label": p.label,
                "label_pinned": p.label_pinned,
                "source_label": p.source_label,
                "order": p.order,
                "text": p.text,
                "corrected_text": p.corrected_text,
                "page": p.page,
                "page_end": p.page_end,
                "page_manual": p.page_manual,
                "page_verified": bool(p.page_manual or p.page_spans),
                "anchor_id": p.anchor_id,
                "claims": [
                    {
                        "id": cl.id,
                        "claim_id": cl.claim_id,
                        "local_id": cl.claim.local_id,
                        "title": cl.claim.title,
                        "role": cl.role,
                        "role_label": cl.get_role_display(),
                        "note": cl.note,
                    }
                    for cl in p.claim_links.all()
                ],
                "responses": [
                    {
                        "id": rm.id,
                        "responding_party_id": rm.responding_party_id,
                        "responding_party": kept.get(rm.responding_party_id, rm.responding_party).party.display_name,
                        "stance": rm.stance,
                        "stance_label": rm.get_stance_display(),
                        "basis_kind": rm.basis_kind,
                        "basis_kind_label": rm.get_basis_kind_display(),
                        "rule_reference": rm.rule_reference,
                        "qualification_text": rm.qualification_text,
                        "summary": rm.summary,
                        "responding_paragraph_id": rm.responding_paragraph_id,
                        "responding_locator": (
                            f"{rm.responding_paragraph.family_version.family.display_label} ¶ {rm.responding_paragraph.label}"
                            if rm.responding_paragraph_id
                            else None
                        ),
                    }
                    for rm in p.response_matches.all()
                ],
            }
        )

    return {
        "family_id": dfv.family_id,
        "family_label": dfv.family.display_label,
        "version_id": dfv.id,
        "version_number": dfv.version_number,
        "evidence": (
            {"label": dfv.document_version.evidence_item.label, "version": dfv.document_version.number}
            if dfv.document_version_id
            else None
        ),
        "paragraph_styles": {
            part: paragraph_numbering.style_for(dfv.paragraph_styles, part)
            for part in dict.fromkeys(p["part"] for p in paragraphs)
        },
        "answers": answer_progress.annotate(dfv.paragraphs.all(), paragraphs),
        "paragraphs": paragraphs,
    }


def create_paragraph(
    proceeding: Proceeding, family_id: int, version_id: int, actor, payload: dict, *, dry_run: bool = False
) -> list[dict]:
    """Add a paragraph where it belongs in the document. Returns the label changes it caused.

    Placement: `after_id` (0 = at the start), else by PDF position (`page`, `offset`), else at the end.
    A typed `label` is kept as given (pinned); without one the paragraph is numbered automatically.
    `parse_label` reads a printed label ("9.", "(c)") off the start of the text.
    """
    text = (payload.get("text") or "").strip()
    if not text:
        raise ValueError("Paragraph text is required.")
    level = payload.get("level")
    source_label = (payload.get("source_label") or "").strip()[:30]
    if payload.get("parse_label"):
        guessed, printed, rest = paragraph_numbering.guess_level_and_label(text, None)
        if printed and rest:
            text, source_label = rest, printed
            level = guessed if level is None else level
    page = _int_or_none(payload.get("page"))
    offset = _int_or_none(payload.get("offset"))
    fields = {
        "text": text,
        "label": (payload.get("label") or "").strip(),
        "source_label": source_label,
        "corrected_text": (payload.get("corrected_text") or "").strip(),
        "level": max(0, min(int(level or 0), paragraph_numbering.MAX_LEVEL)),
        "page": page,
        "source_offset": offset,
    }
    if payload.get("part") is not None and str(payload.get("part")).strip():
        fields["part"] = str(payload["part"]).strip()[:80]
    if payload.get("anchor_id"):
        fields["anchor"] = Anchor.objects.filter(id=payload["anchor_id"]).first()
    after_id = _int_or_none(payload.get("after_id"))
    pages: list[tuple[int, str]] = []
    if page and after_id is None:
        try:  # to place it in PDF order, rows without an offset are looked up in the page text
            pages = paragraph_detect.version_pages(proceeding, family_id, version_id)[1]
        except ValueError:
            pages = []

    def change(edit):
        if after_id == 0:
            new = edit.insert(fields, at_start=True)
        elif after_id:
            new = edit.insert(fields, after=edit.get(after_id))
        elif page:
            paragraph_pages.fill_offsets(edit.paras, pages)
            new = edit.insert(fields, position=(page, offset))
        else:
            new = edit.insert(fields)
        prev = edit.paras[edit.index(new) - 1] if edit.index(new) > 0 else None
        if new.level and (prev is None or prev.part != new.part):
            new.level = 0
        elif prev is not None and new.level > prev.level + 1:
            new.level = prev.level + 1

    return paragraph_edit.run(proceeding, family_id, version_id, actor, change, dry_run=dry_run)


def _next_claim_local_id(proceeding: Proceeding) -> str:
    existing = ClaimIssue.objects.filter(proceeding=proceeding).values_list("local_id", flat=True)
    max_num = 0
    for lid in existing:
        m = re.match(r"^A(\d+)$", lid)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"A{max_num + 1}"


def _valid_id(value):
    return type(value) is int and 0 < value < 2**63


def _selected(proceeding, ids):
    if not isinstance(ids, list) or not ids or not all(_valid_id(pk) for pk in ids):
        raise ValueError("Select one or more paragraphs.")
    rows = list(permitted_pleading_paragraphs(proceeding).filter(
        pk__in=ids, left_out=False, kind=ParagraphAnchor.Kind.PARAGRAPH,
    ).select_related("family_version__family__party").select_for_update(of=("self",)).order_by("pk"))
    if len(rows) != len(set(ids)) or any(not row.effective_text.strip() for row in rows):
        raise ValueError("One or more paragraphs are no longer available. Review the current wording.")
    return rows


@transaction.atomic
def link_paragraphs_to_claim(proceeding: Proceeding, actor, payload: dict) -> dict:
    """Link one or more ParagraphAnchors to an existing ClaimIssue or create a new ClaimIssue."""
    paragraphs = _selected(proceeding, payload.get("paragraph_ids"))
    if "review_key" in payload and (len(paragraphs) != 1 or not payload.get("claim_local_id")):
        raise ValueError("Choose the proposed allegation and paragraph.")

    claim = None
    if payload.get("claim_local_id"):
        claim = ClaimIssue.objects.select_for_update().filter(
            proceeding=proceeding, local_id=payload["claim_local_id"],
        ).first()
        if claim is None:
            raise ValueError("Claim not found in this proceeding.")
        if "review_key" in payload:
            require_current_review(proceeding, payload["review_key"], paragraphs[0], claim_id=claim.id)
    else:
        title = (payload.get("new_claim_title") or "").strip()
        if not title:
            raise ValueError("Provide either claim_local_id or new_claim_title.")
        advanced_by = None
        if payload.get("advanced_by_id"):
            advanced_by = ProceedingParty.objects.filter(
                proceeding=proceeding, id=payload["advanced_by_id"]
            ).first()
        if advanced_by is None:
            advanced_by = paragraphs[0].family_version.family.party or ProceedingParty.objects.filter(
                proceeding=proceeding
            ).first()
        if advanced_by is None:
            raise ValueError("Add at least one party to the proceeding before creating a claim.")
        claim = ClaimIssue.objects.create(
            proceeding=proceeding,
            local_id=_next_claim_local_id(proceeding),
            title=title,
            advanced_by=shown(advanced_by),
            order=(ClaimIssue.objects.filter(proceeding=proceeding).count() + 1),
            notes=(payload.get("note") or "").strip(),
        )

    role = payload.get("role") or ParagraphClaimLink.Role.MATERIAL_FACT
    if role not in ParagraphClaimLink.Role.values:
        role = ParagraphClaimLink.Role.MATERIAL_FACT

    linked = 0
    for p in paragraphs:
        _, created = ParagraphClaimLink.objects.get_or_create(
            paragraph=p,
            claim=claim,
            defaults={"role": role, "note": (payload.get("note") or "").strip(), "created_by": actor},
        )
        if created:
            linked += 1

    return {"claim": {"id": claim.id, "local_id": claim.local_id, "title": claim.title}, "linked": linked}


@transaction.atomic
def match_response_to_paragraphs(proceeding: Proceeding, actor, payload: dict) -> list[dict]:
    """Record a responding party's stance across one or more source paragraphs (range expansion supported)."""
    para_ids = payload.get("source_paragraph_ids")
    response_id = payload.get("responding_paragraph_id")
    if response_id is not None and not _valid_id(response_id):
        raise ValueError("Choose a responding paragraph.")
    if not _valid_id(payload.get("responding_party_id")):
        raise ValueError("Choose a responding party.")
    if not isinstance(para_ids, list) or not para_ids or response_id in para_ids:
        raise ValueError("Choose the paragraphs being answered.")
    rows = _selected(proceeding, [*para_ids, response_id] if response_id else para_ids)
    source_paras = [row for row in rows if row.id != response_id]
    resp_para = next((row for row in rows if row.id == response_id), None)
    if "review_key" in payload:
        if not resp_para:
            raise ValueError("Choose a responding paragraph.")
        require_current_review(proceeding, payload["review_key"], resp_para, target_ids=para_ids)

    party = ProceedingParty.objects.filter(proceeding=proceeding, id=payload["responding_party_id"]).exclude(
        status=ProceedingParty.Status.REMOVED,
    ).first()
    if party is None:
        raise ValueError("Choose a responding party in this case.")

    stance = payload.get("stance")
    if stance not in ResponseMatch.Stance.values:
        raise ValueError("Invalid stance.")

    basis_kind = payload.get("basis_kind") or ResponseMatch.BasisKind.EXPRESS
    if basis_kind not in ResponseMatch.BasisKind.values:
        basis_kind = ResponseMatch.BasisKind.EXPRESS

    prefetch_related_objects(source_paras, "claim_links__claim")

    # Map register stances to legacy ClaimIssue Position stances when syncing claims.
    legacy_stance_map = {
        ResponseMatch.Stance.ADMITS: Position.Stance.ADMITS,
        ResponseMatch.Stance.DENIES: Position.Stance.DENIES,
        ResponseMatch.Stance.PARTLY: Position.Stance.PARTLY,
        ResponseMatch.Stance.NO_KNOWLEDGE: Position.Stance.NO_KNOWLEDGE,
        ResponseMatch.Stance.CONSENTS: Position.Stance.ADMITS,
        ResponseMatch.Stance.OPPOSES: Position.Stance.DENIES,
        ResponseMatch.Stance.NO_POSITION: Position.Stance.NO_KNOWLEDGE,
    }

    out, name = [], filers.name_of(party)
    # An answer held under any record of the same person is the one to change (``cases.roles.own_first``).
    order = own_first(party)
    held = set(answer_progress.visible_matches(proceeding).filter(
        source_paragraph__in=source_paras, responding_party__in=order,
    ).values_list("source_paragraph_id", "responding_party_id"))
    stated = set(Position.objects.filter(
        claim__register_paragraph_links__paragraph__in=source_paras, party__in=order,
    ).values_list("claim_id", "party_id"))
    for sp in source_paras:
        holder = next((pk for pk in order if (sp.id, pk) in held), party.pk)
        # What it was matched to in a filed response stays, unless this request says otherwise.
        untouched = set() if holder == party.pk else {
            f for f in ("responding_paragraph", "rule_reference", "qualification_text", "summary")
            if f not in payload and f"{f}_id" not in payload}
        rm, _ = ResponseMatch.objects.update_or_create(
            source_paragraph=sp,
            responding_party_id=holder,
            defaults={k: v for k, v in {
                "responding_paragraph": resp_para,
                "stance": stance,
                "basis_kind": basis_kind,
                "rule_reference": (payload.get("rule_reference") or "").strip(),
                "qualification_text": (payload.get("qualification_text") or "").strip(),
                "summary": (payload.get("summary") or "").strip(),
                "reviewed_by": actor,
            }.items() if k not in untouched},
        )
        answer = rm.responding_paragraph
        # Sync linked ClaimIssue positions when express or rule-reviewed
        if basis_kind in (ResponseMatch.BasisKind.EXPRESS, ResponseMatch.BasisKind.DEEMED_RULE):
            legacy_stance = legacy_stance_map.get(stance)
            if legacy_stance:
                for cl in sp.claim_links.all():
                    Position.objects.update_or_create(
                        claim=cl.claim,
                        party_id=next((pk for pk in (holder, *order) if (cl.claim_id, pk) in stated), holder),
                        defaults={
                            "stance": legacy_stance,
                            "summary": (rm.summary or rm.qualification_text or rm.rule_reference)[:500],
                            "paragraph": answer.pleading_paragraph if answer and answer.pleading_paragraph_id else None,
                        },
                    )
        out.append(
            {
                "id": rm.id,
                "source_paragraph_id": sp.id,
                "responding_party": name,
                "stance": rm.stance,
                "stance_label": rm.get_stance_display(),
                "basis_kind": rm.basis_kind,
                "basis_kind_label": rm.get_basis_kind_display(),
                "rule_reference": rm.rule_reference,
            }
        )
    return out

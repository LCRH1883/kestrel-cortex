"""Register paragraphs linked to an allegation, for the allegation (claim) brief.

Paragraphs found in an imported pleading (worksheet "Find paragraphs") are linked to allegations
through ParagraphClaimLink. The claim brief lists them under "Pleaded" next to the older
PleadingParagraph links. Only families of the claim's own proceeding are read.
"""

from caseorg_core.cases.models import ClaimIssue

from .models import ParagraphClaimLink
from .operative import STANDING_LABELS, InForce, in_force_by_family, standing
from .visibility import permitted_pleading_paragraphs, permitted_pleading_versions, visible_legacy_pleadings


def claim_paragraph_links(claim: ClaimIssue, *, paragraphs=None):
    if paragraphs is None:
        paragraphs = permitted_pleading_paragraphs(claim.proceeding)
    links = ParagraphClaimLink.objects.filter(
        claim=claim, paragraph__in=paragraphs, paragraph__family_version__family__proceeding=claim.proceeding,
    )
    return links.select_related(
        "paragraph__family_version__family__doc_type",
        "paragraph__family_version__document_version__evidence_item",
    ).order_by("paragraph__family_version__family_id", "paragraph__order", "paragraph_id")


def claim_source_ids(proceeding, claims):
    """Compute scoped source IDs for a batch whose claim links and positions are prefetched."""
    legacy_ids = set()
    register_ids = set()
    for claim in claims:
        legacy_ids.update(row.paragraph_id for row in claim.paragraph_links.all())
        legacy_ids.update(row.paragraph_id for row in claim.positions.all() if row.paragraph_id)
        register_ids.update(row.paragraph_id for row in claim.register_paragraph_links.all())
    legacy = visible_legacy_pleadings(proceeding, legacy_ids)
    register = permitted_pleading_paragraphs(proceeding).filter(pk__in=register_ids)
    return set(legacy.values_list("pk", flat=True)), set(register.values_list("pk", flat=True))


def claim_register_paragraphs(claim: ClaimIssue, skip_pleading_paragraph_ids: set[int] | None = None) -> list[dict]:
    skip = skip_pleading_paragraph_ids or set()
    links = list(claim_paragraph_links(claim))
    in_force = in_force_by_family(link.paragraph.family_version.family_id for link in links) if links else {}
    permitted = set(permitted_pleading_versions(claim.proceeding).filter(
        id__in=[state.operative.id for state in in_force.values() if state.operative]).values_list("id", flat=True)) if in_force else set()
    out = []
    for link in links:
        para = link.paragraph
        if para.pleading_paragraph_id in skip:
            continue
        dfv = para.family_version
        fam = dfv.family
        dv = dfv.document_version
        state = in_force.get(fam.id, InForce())
        operative, stands = state.operative, standing(dfv, state)
        out.append(
            {
                "id": para.id,
                "label": para.label,
                "part": para.part,
                "text": para.effective_text,
                "page": para.page,
                "role": link.role,
                "role_label": link.get_role_display(),
                "family_id": fam.id,
                "family_title": fam.display_label,
                "doc_type": fam.doc_type.name,
                "version_id": dfv.id,
                "version_number": dfv.version_number,
                "is_current": stands in ("in_force", "added") or (state.last is None and dfv.is_current),
                "standing": stands,
                "standing_label": STANDING_LABELS[stands],
                # The link keeps its own version; this only says which one is in force instead.
                "in_force": {
                    "version_id": operative.id,
                    "version_number": operative.version_number,
                    "title": operative.title or fam.display_label,
                    "filed_on": operative.meaningful_date.isoformat() if operative.meaningful_date else None,
                } if operative is not None and stands not in ("in_force", "added") and operative.id in permitted else None,
                "filed_on": dfv.meaningful_date.isoformat() if dfv.meaningful_date else None,
                "evidence_label": dv.evidence_item.label if dv else None,
                "evidence_version": dv.number if dv else None,
            }
        )
    return out

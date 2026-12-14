"""Register paragraphs linked to an allegation, for the allegation (claim) brief.

Paragraphs found in an imported pleading (worksheet "Find paragraphs") are linked to allegations
through ParagraphClaimLink. The claim brief lists them under "Pleaded" next to the older
PleadingParagraph links. Only families of the claim's own proceeding are read.
"""

from caseorg_core.cases.models import ClaimIssue

from .models import ParagraphClaimLink
from .visibility import visible_family_versions


def claim_register_paragraphs(claim: ClaimIssue, skip_pleading_paragraph_ids: set[int] | None = None) -> list[dict]:
    skip = skip_pleading_paragraph_ids or set()
    links = (
        ParagraphClaimLink.objects.filter(claim=claim, paragraph__family_version__in=visible_family_versions(claim.proceeding))
        .select_related(
            "paragraph__family_version__family__doc_type",
            "paragraph__family_version__document_version__evidence_item",
        )
        .order_by("paragraph__family_version__family_id", "paragraph__order", "paragraph__id")
    )
    out = []
    for link in links:
        para = link.paragraph
        if para.pleading_paragraph_id in skip:
            continue
        dfv = para.family_version
        fam = dfv.family
        dv = dfv.document_version
        out.append(
            {
                "id": para.id,
                "label": para.label,
                "part": para.part,
                "text": para.corrected_text or para.text,
                "page": para.page,
                "role": link.role,
                "role_label": link.get_role_display(),
                "family_id": fam.id,
                "family_title": fam.display_label,
                "doc_type": fam.doc_type.name,
                "version_id": dfv.id,
                "version_number": dfv.version_number,
                "is_current": dfv.is_current,
                "filed_on": dfv.meaningful_date.isoformat() if dfv.meaningful_date else None,
                "evidence_label": dv.evidence_item.label if dv else None,
                "evidence_version": dv.number if dv else None,
            }
        )
    return out

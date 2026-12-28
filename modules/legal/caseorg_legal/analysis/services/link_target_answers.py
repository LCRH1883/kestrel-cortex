"""Which paragraph of an answering pleading (response, reply…) an answer stands at, after that pleading is amended."""

from collections import defaultdict

from django.db.models import F, Q

from caseorg_legal.register.endings import is_addition
from caseorg_legal.register.operative import BRANCH_BY_TYPE, took_effect
from caseorg_legal.register.paragraph_lineage import STATE_LABELS, follow_confirmed
from caseorg_legal.register.visibility import permitted_pleading_paragraphs


def same_branch():
    """An answer counts in the branch of the paragraph it answers: by its own branch, by the only branch its type can
    belong to, or because it is recorded as answering that very document."""
    source, answer = "source_paragraph__family_version__family", "responding_paragraph__family_version__family"
    types = defaultdict(list)
    for code, branch in BRANCH_BY_TYPE.items():
        types[branch].append(code)
    same = Q(**{f"{answer}__branch": F(f"{source}__branch")}) | Q(**{f"{answer}__related_family": F(source)})
    for branch, codes in types.items():
        same |= Q(**{f"{source}__branch": branch, f"{answer}__doc_type__code__in": codes})
    return same


def answering_paragraphs(matches, pleadings, include_earlier):
    """{match id: (paragraph in force or exactly as answered, what happened to it since)}; stale answers left out.

    A response can be amended after its answers were recorded. Where a confirmed comparison says the wording is the
    same, the answer now stands at the new paragraph. Otherwise nobody has said it still does.
    """
    answers = {match.id: match.responding_paragraph for match in matches if match.responding_paragraph_id}
    if not answers:
        return {}
    standing_now = list(pleadings.every_branch.filter(
        family_id__in={p.family_version.family_id for p in answers.values()},
    ))
    current_ids = {version.id for version in standing_now}
    # A supplement stands beside the version it adds to; an answer moves to the version, not to the supplement.
    in_force = {version.family_id: version.id for version in standing_now if not is_addition(version)}
    out, moved = {}, {}
    for pk, paragraph in answers.items():
        version = paragraph.family_version
        if version.id in current_ids:
            out[pk] = (paragraph, None)
        elif version.family_id in in_force and took_effect(version):
            moved[pk] = paragraph
    if not moved:
        return out
    followed = follow_confirmed({p.id for p in moved.values()}, in_force.values())
    rows = {row.id: row for row in permitted_pleading_paragraphs(pleadings.proceeding, pleadings.every_branch).filter(
        id__in={pk for _, now in followed.values() for pk in now},
    ).select_related(
        "family_version__family__doc_type", "family_version__document_version__evidence_item", "anchor",
    ).order_by("order", "id")}
    numbers = dict(pleadings.every_branch.filter(id__in=in_force.values()).values_list("id", "version_number"))
    for pk, paragraph in moved.items():
        state, now = followed[paragraph.id]
        now = [rows[i] for i in now if i in rows]
        if state == "same" and now:
            out[pk] = (now[0], None)
        elif include_earlier:
            version_id = in_force[paragraph.family_version.family_id]
            out[pk] = (paragraph, {
                "state": state, "state_label": STATE_LABELS.get(state, "Not compared with the newer version yet"),
                "version_id": version_id, "version_number": numbers[version_id],
                "labels": [row.label for row in now],
            })
    return out

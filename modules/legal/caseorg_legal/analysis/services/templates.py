"""Claim templates: the library, a preview of each element tree, applying one to a case, saving a claim as one.

Applying adds a new claim (the next A-number) whose elements arrive "proposed" (to review) with
``template_source`` set to the template's name. Applying a template a case already has asks first: the call is
refused with code ``already_applied`` unless ``confirm`` is true.
"""

from __future__ import annotations

from django.db import transaction

from caseorg_core.cases.api import next_claim_local_id
from caseorg_core.cases.models import ClaimIssue, Proceeding

from ..models import LegalElement, ReviewStatus
from ..template_library import BUILT_IN, REVIEWED_ON
from ..template_models import ClaimTemplate, ClaimTemplateElement
from .common import AnalysisError


def ensure_built_ins() -> None:
    """Add any built-in template that is missing (matched by name). Built-ins are never edited here."""
    have = set(ClaimTemplate.objects.filter(built_in=True).values_list("name", flat=True))
    for spec in BUILT_IN:
        if spec["name"] in have:
            continue
        with transaction.atomic():
            template, created = ClaimTemplate.objects.get_or_create(
                name=spec["name"],
                defaults={"jurisdiction": spec["jurisdiction"], "source_note": spec["source_note"],
                          "reviewed_on": REVIEWED_ON, "built_in": True},
            )
            if created:
                _write_tree(template, _from_spec(spec["elements"]))


def _from_spec(items) -> list[dict]:
    out = []
    for item in items:
        text, children = (item, []) if isinstance(item, str) else item
        out.append({"text": text, "children": _from_spec(children)})
    return out


def _write_tree(template: ClaimTemplate, tree: list[dict]) -> None:
    order = 0

    def walk(nodes, parent):
        nonlocal order
        for node in nodes:
            order += 1
            row = ClaimTemplateElement.objects.create(template=template, parent=parent, order=order,
                                                      text=node["text"][:300])
            walk(node.get("children") or [], row)

    walk(tree, None)


def element_tree(template: ClaimTemplate) -> list[dict]:
    rows = list(template.elements.all())
    by_parent: dict[int | None, list] = {}
    for row in rows:
        by_parent.setdefault(row.parent_id, []).append(row)

    def build(parent_id):
        return [{"text": r.text, "children": build(r.id)} for r in by_parent.get(parent_id, [])]

    return build(None)


def template_payload(template: ClaimTemplate, *, with_tree: bool = True) -> dict:
    out = {
        "id": template.id,
        "name": template.name,
        "jurisdiction": template.jurisdiction,
        "source_note": template.source_note,
        "reviewed_on": template.reviewed_on.isoformat() if template.reviewed_on else None,
        "built_in": template.built_in,
        "add_to_new_cases": template.add_to_new_cases,
        "element_count": len(template.elements.all()),
    }
    if with_tree:
        out["elements"] = element_tree(template)
    return out


def list_templates() -> list[dict]:
    ensure_built_ins()
    return [template_payload(t) for t in ClaimTemplate.objects.prefetch_related("elements")]


def template_or_404(template_id: int) -> ClaimTemplate:
    template = ClaimTemplate.objects.filter(id=template_id).first()
    if template is None:
        raise AnalysisError("No such template.", 404, "not_found")
    return template


def already_applied(proceeding: Proceeding, template: ClaimTemplate) -> list[str]:
    """Claims in this case that already carry elements from this template."""
    return sorted(set(
        LegalElement.objects.filter(claim__proceeding=proceeding, template_source=template.name)
        .values_list("claim__local_id", flat=True)
    ))


@transaction.atomic
def apply_template(*, proceeding: Proceeding, template: ClaimTemplate, user, confirm: bool = False,
                   title: str | None = None) -> ClaimIssue:
    found = already_applied(proceeding, template)
    if found and not confirm:
        raise AnalysisError(
            f"{template.name} is already in this case ({', '.join(found)}). Add it again?", 409, "already_applied"
        )
    Proceeding.objects.select_for_update().filter(pk=proceeding.pk).first()
    claim = ClaimIssue.objects.create(
        proceeding=proceeding,
        local_id=next_claim_local_id(proceeding),
        title=(title or template.name).strip()[:300] or template.name,
        order=ClaimIssue.objects.filter(proceeding=proceeding).count() + 1,
    )
    made: dict[int, LegalElement] = {}
    siblings: dict[int | None, int] = {}
    for row in template.elements.all():  # tree order: a parent always comes before its children
        parent = made.get(row.parent_id) if row.parent_id else None
        key = parent.id if parent else None
        siblings[key] = siblings.get(key, -1) + 1
        made[row.id] = LegalElement.objects.create(
            claim=claim, parent=parent, label=row.text, order=siblings[key],
            jurisdiction=template.jurisdiction[:60], template_source=template.name[:300],
            review_status=ReviewStatus.PROPOSED, created_by=user,
        )
    return claim


def _claim_tree(claim: ClaimIssue) -> list[dict]:
    rows = list(claim.elements.exclude(review_status=ReviewStatus.REJECTED).order_by("order", "id"))
    by_parent: dict[int | None, list] = {}
    for row in rows:
        by_parent.setdefault(row.parent_id, []).append(row)

    def build(parent_id):
        return [{"text": r.label, "children": build(r.id)} for r in by_parent.get(parent_id, [])]

    return build(None)


@transaction.atomic
def save_as_template(*, claim: ClaimIssue, name: str, add_to_new_cases: bool = False) -> ClaimTemplate:
    name = (name or "").strip()
    if not name:
        raise AnalysisError("Give the template a name.")
    if len(name) > 200:
        raise AnalysisError("The name must be at most 200 characters.")
    if ClaimTemplate.objects.filter(name__iexact=name).exists():
        raise AnalysisError("A template with that name already exists.", 409, "name_taken")
    tree = _claim_tree(claim)
    if not tree:
        raise AnalysisError("This claim has no elements to save. Add its elements first.")
    jurisdictions = set(claim.elements.values_list("jurisdiction", flat=True))
    template = ClaimTemplate.objects.create(
        name=name,
        jurisdiction=jurisdictions.pop() if len(jurisdictions) == 1 else "",
        source_note=f"Saved from {claim.proceeding.code} {claim.local_id} {claim.title}"[:1000],
        add_to_new_cases=add_to_new_cases,
    )
    _write_tree(template, tree)
    return template


def update_template(template: ClaimTemplate, data: dict) -> ClaimTemplate:
    if "add_to_new_cases" in data:
        if not isinstance(data["add_to_new_cases"], bool):
            raise AnalysisError("add_to_new_cases must be true or false.")
        template.add_to_new_cases = data["add_to_new_cases"]
    if "name" in data:
        if template.built_in:
            raise AnalysisError("A built-in template cannot be renamed. Save a copy as your own instead.")
        name = (data["name"] or "").strip() if isinstance(data["name"], str) else ""
        if not name or len(name) > 200:
            raise AnalysisError("Give the template a name of at most 200 characters.")
        if ClaimTemplate.objects.filter(name__iexact=name).exclude(pk=template.pk).exists():
            raise AnalysisError("A template with that name already exists.", 409, "name_taken")
        template.name = name
    template.save()
    return template


def delete_template(template: ClaimTemplate) -> None:
    if template.built_in:
        raise AnalysisError("Built-in templates cannot be deleted. Untick \"Also add to every new case\" instead.")
    template.delete()


def apply_to_new_case(proceeding: Proceeding, user) -> list[ClaimIssue]:
    """Called when a case is started: add every template marked "Also add to every new case"."""
    if user is None or not getattr(user, "is_authenticated", False):
        return []
    return [apply_template(proceeding=proceeding, template=t, user=user, confirm=True)
            for t in ClaimTemplate.objects.filter(add_to_new_cases=True).order_by("name", "id")]

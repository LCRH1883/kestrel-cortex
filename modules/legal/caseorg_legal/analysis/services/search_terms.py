"""Reviewed search terms (aliases, synonyms, tags) for ordinary search.

A SearchTerm is primary data: a word or phrase a user accepted (by hand, or by accepting a ``search_term``
suggestion) that makes one record easier to find. It is matched with plain string normalisation, never a
model, so it works with every AI profile disabled. The hit is the TARGET record, returned only while that
target is visible to the proceeding; a term whose target became hidden is skipped without a trace.
Unaccepted or rejected suggestions are never search terms.

Targets use the opaque reference forms of the suggestion candidate schema: ``event:<id>``, ``prop:<local id>``,
``incident:<local id>``, ``claim:<local id>``, ``element:<id>``, ``item:<label>``, ``inference:<local id>``.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote

from django.db import IntegrityError, transaction

from caseorg_core.cases.models import ClaimIssue, Proceeding

from ..models import FactualProposition, Incident, LegalElement, ReviewStatus, SearchTerm
from .common import AnalysisError

NOT_FOUND = "No such record in this proceeding."
TARGET_KINDS = ("event", "prop", "incident", "claim", "element", "item", "inference")
ALIASES = {"proposition": "prop", "evidence_item": "item"}
KIND_LABELS = {
    "event": "Event", "prop": "Proposition", "incident": "Incident", "claim": "Allegation",
    "element": "Legal element", "item": "Evidence item", "inference": "Reasoning step",
}
MAX_TERM = 200
MAX_NOTE = 300


@dataclass
class Target:
    kind: str
    id: int
    label: str
    href: str

    def as_dict(self) -> dict:
        return {"kind": self.kind, "id": self.id, "label": self.label, "href": self.href}


def _not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def split_ref(ref) -> tuple[str, str]:
    """``"event:12"`` -> ("event", "12"); ``{"kind": "event", "id": 12}`` -> ("event", "12")."""
    if isinstance(ref, dict):
        kind, value = ref.get("kind"), ref.get("id")
    elif isinstance(ref, str) and ":" in ref:
        kind, value = ref.split(":", 1)
    else:
        raise AnalysisError("Name the record as kind:id, e.g. event:12 or prop:P3.")
    kind = ALIASES.get(str(kind).strip(), str(kind).strip())
    value = str(value).strip() if value is not None else ""
    if kind not in TARGET_KINDS or not value:
        raise AnalysisError("Name the record as kind:id, e.g. event:12 or prop:P3.")
    return kind, value


def _by_id_or_local(qs, value: str, *, local_field: str | None = "local_id"):
    if value.isdigit():
        obj = qs.filter(id=int(value)).first()
        if obj is not None or local_field is None:
            return obj
    if local_field:
        return qs.filter(**{local_field: value}).first()
    return None


def resolve_target(proceeding: Proceeding, kind: str, value) -> Target:
    """The target if this proceeding may see it now; otherwise the generic 404 (unknown and hidden alike)."""
    value = str(value)
    code = proceeding.code
    if kind == "event":
        from caseorg_core.chronology.services import visible_events

        event = visible_events(proceeding).filter(id=int(value)).first() if value.isdigit() else None
        if event is None:
            raise _not_found()
        return Target("event", event.id, f"{event.date_label} · {event.description[:120]}",
                      f"/c/{code}/chronology?event={event.id}")
    if kind == "prop":
        prop = _by_id_or_local(
            FactualProposition.objects.filter(proceeding=proceeding).exclude(review_status=ReviewStatus.REJECTED),
            value,
        )
        if prop is None:
            raise _not_found()
        return Target("prop", prop.id, f"{prop.local_id} · {prop.text[:120]}",
                      f"/c/{code}/analysis/matrix?proposition={quote(prop.local_id)}")
    if kind == "incident":
        inc = _by_id_or_local(Incident.objects.filter(proceeding=proceeding), value)
        if inc is None:
            raise _not_found()
        return Target("incident", inc.id, f"{inc.local_id} · {inc.label[:120]}",
                      f"/c/{code}/analysis/incidents/{quote(inc.local_id)}")
    if kind == "claim":
        claim = _by_id_or_local(ClaimIssue.objects.filter(proceeding=proceeding), value)
        if claim is None:
            raise _not_found()
        return Target("claim", claim.id, f"{claim.local_id} · {claim.title[:120]}",
                      f"/c/{code}/claims/{quote(claim.local_id)}")
    if kind == "element":
        el = _by_id_or_local(LegalElement.objects.select_related("claim").filter(claim__proceeding=proceeding),
                             value, local_field=None)
        if el is None:
            raise _not_found()
        return Target("element", el.id, f"{el.claim.local_id}: {el.label[:120]}",
                      f"/c/{code}/analysis/matrix?claim={quote(el.claim.local_id)}")
    if kind == "item":
        from caseorg_legal.arguments.sources import SourceScope
        from caseorg_core.documents.models import EvidenceItem

        item = _by_id_or_local(EvidenceItem.objects.all(), value, local_field="label")
        if item is None or not SourceScope(proceeding).item_visible(item.id):
            raise _not_found()
        title = f"{item.label} · {item.title[:120]}" if item.title else item.label
        return Target("item", item.id, title, f"/c/{code}/read/{quote(item.label)}")
    if kind == "inference":
        from .inferences import Reasoning

        from ..models import InferenceStep

        step = _by_id_or_local(InferenceStep.objects.filter(proceeding=proceeding), value)
        if step is None or step.id not in Reasoning(proceeding).step_ids:
            raise _not_found()
        return Target("inference", step.id, f"{step.local_id} · {step.reasoning[:120]}",
                      f"/c/{code}/analysis/proof?inference={quote(step.local_id)}")
    raise _not_found()


def resolve_ref(proceeding: Proceeding, ref) -> Target:
    kind, value = split_ref(ref)
    return resolve_target(proceeding, kind, value)


def _visible_target(proceeding: Proceeding, term: SearchTerm, cache: dict) -> Target | None:
    key = (term.target_kind, term.target_id)
    if key not in cache:
        try:
            cache[key] = resolve_target(proceeding, term.target_kind, term.target_id)
        except AnalysisError:
            cache[key] = None
    return cache[key]


# ------------------------------------------------------------------ writes


def _clean_term(value) -> str:
    term = " ".join(value.split()) if isinstance(value, str) else ""
    if not term:
        raise AnalysisError("Enter the search term.")
    if len(term) > MAX_TERM:
        raise AnalysisError(f"Keep the search term under {MAX_TERM} characters.")
    return term


def add_term(*, proceeding: Proceeding, user, term, kind, target, note: str = "", suggestion=None) -> SearchTerm:
    """Store a reviewed term for a target this proceeding may see now (generic 404 otherwise)."""
    term = _clean_term(term)
    kind = kind or SearchTerm.Kind.ALIAS
    if kind not in SearchTerm.Kind.values:
        raise AnalysisError("Choose alias, synonym or tag.")
    note = (note or "").strip() if isinstance(note, str) else ""
    if len(note) > MAX_NOTE:
        raise AnalysisError(f"Keep the note under {MAX_NOTE} characters.")
    resolved = resolve_ref(proceeding, target)
    if SearchTerm.objects.filter(proceeding=proceeding, term__iexact=term, target_kind=resolved.kind,
                                 target_id=resolved.id).exists():
        raise AnalysisError("That search term is already recorded for this record.", 409, "duplicate")
    try:
        with transaction.atomic():
            return SearchTerm.objects.create(
                proceeding=proceeding, term=term, kind=kind, target_kind=resolved.kind, target_id=resolved.id,
                note=note, suggestion=suggestion, created_by=user,
            )
    except IntegrityError as exc:
        raise AnalysisError("That search term is already recorded for this record.", 409, "duplicate") from exc


def term_or_404(proceeding: Proceeding, term_id: int) -> SearchTerm:
    term = SearchTerm.objects.select_related("suggestion").filter(proceeding=proceeding, id=term_id).first()
    if term is None or _visible_target(proceeding, term, {}) is None:
        raise _not_found()
    return term


# ------------------------------------------------------------------ reads


def row(term: SearchTerm, target: Target) -> dict:
    return {
        "id": term.id,
        "term": term.term,
        "kind": term.kind,
        "target": target.as_dict(),
        "note": term.note,
        "suggestion": term.suggestion.local_id if term.suggestion_id else None,
        "created_at": term.created_at.isoformat(),
    }


def list_terms(proceeding: Proceeding) -> list[dict]:
    """``SearchTermRow[]`` for terms whose target is visible now; others are left out without a count."""
    cache: dict = {}
    out = []
    for term in SearchTerm.objects.filter(proceeding=proceeding).select_related("suggestion").order_by("term", "id"):
        target = _visible_target(proceeding, term, cache)
        if target is not None:
            out.append(row(term, target))
    return out


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Records found through a reviewed term (all query tokens in the normalised term). One hit per target."""
    from caseorg_core.extraction.pdf import normalize_for_search

    tokens = normalized.split()
    if not tokens:
        return []
    cache: dict = {}
    seen: set[tuple[str, int]] = set()
    hits = []
    for term in SearchTerm.objects.filter(proceeding=proceeding).order_by("term", "id"):
        text = normalize_for_search(term.term)
        if not all(t in text for t in tokens):
            continue
        key = (term.target_kind, term.target_id)
        if key in seen:
            continue
        target = _visible_target(proceeding, term, cache)
        if target is None:
            continue
        seen.add(key)
        hits.append({
            "kind": "analysis_term",
            "id": term.id,
            "title": target.label,
            "snippet": f"{KIND_LABELS.get(target.kind, target.kind)} found by the {term.get_kind_display().lower()} "
                       f"“{term.term}”",
            "url": target.href,
            "target_kind": target.kind,
            "target_id": target.id,
            "term": term.term,
            "score": 2 if text == " ".join(tokens) else 1,
        })
        if len(hits) >= limit:
            break
    return hits

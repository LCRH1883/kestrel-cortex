"""Relief and court rulings on the proof map.

- A **relief** node is an existing ``relief.ReliefSought``. What it rests on is drawn as links: its claims
  (``ReliefClaim``), and its legal elements and factual propositions (``ReliefBasis``). How its amount is worked out is
  a separate text on the relief itself.
- A **ruling** node is an existing ``applications.OrderTerm`` that has everything ``pinpoints.missing`` asks for: the
  order or reasons, the exact page or paragraph, and the scope. Without them the server refuses the link and the
  projection leaves the term out, so no link, review state or synced row can put an unsupported ruling on a map.

A ruling node therefore carries no review state. Its links do: "reviewed" means that a person checked the link.
"""

from __future__ import annotations

from urllib.parse import quote

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_legal.applications import pinpoints
from caseorg_legal.applications.models import OrderTerm
from caseorg_legal.relief.models import ReliefClaim, ReliefSought

from ..models import ReliefBasis, ReviewStatus, RulingLink
from . import inferences as inference_services
from .common import AnalysisError, bump, check_revision
from .propositions import visible_propositions

RULING_WORDS = {
    OrderTerm.Kind.FACTUAL_FINDING: "Court finding of fact",
    OrderTerm.Kind.LEGAL_RULING: "Court ruling on law",
    OrderTerm.Kind.OPERATIVE_TERM: "Court order term",
    OrderTerm.Kind.DIRECTION: "Court direction",
}
# The outcome field on a relief item is the user's own note, so it never reads as the court's.
RELIEF_STATUS_WORDS = {
    ReliefSought.Status.SOUGHT: "Sought",
    ReliefSought.Status.ABANDONED: "Abandoned",
    ReliefSought.Status.GRANTED: "Marked granted in this app",
    ReliefSought.Status.GRANTED_IN_PART: "Marked granted in part in this app",
    ReliefSought.Status.REFUSED: "Marked refused in this app",
}
NODE_OF = {"claim": "claim", "element": "element", "proposition": "prop", "inference": "inference", "relief": "relief"}
FIELD_OF = {v: k for k, v in NODE_OF.items()}


# ------------------------------------------------------------------ words


def amount_text(relief: ReliefSought) -> str:
    return "" if relief.amount is None else f"{relief.currency} {relief.amount:,.2f}".strip()


def context_text(term: OrderTerm) -> str:
    """The procedural context: what the court was dealing with, when, before whom, and what became of the term."""
    det = term.determination
    app = det.application
    parts = [app.title, app.get_route_display()] if app else [pinpoints.order_name(term), "Made without an application"]
    if det.hearing_id:
        when = det.hearing.scheduled_for
        parts.append(f"Hearing {det.hearing.sequence_number}"
                     + (f" on {timezone.localtime(when).date().isoformat()}" if when else ""))
    if det.judicial_officer:
        parts.append(det.judicial_officer)
    for label, day in (("pronounced", det.pronounced_on), ("entered", det.entered_on),
                       ("reasons released", det.reasons_released_on)):
        if day:
            parts.append(f"{label} {day.isoformat()}")
    if term.party_bound_id:
        parts.append(f"binds {term.party_bound.party.display_name}")
    if term.status != OrderTerm.Status.ACTIVE:
        parts.append(f"term marked {term.get_status_display().lower()}")
    return " · ".join(parts)


def where_text(term: OrderTerm) -> str:
    return f"{pinpoints.document_label(term.source_version)}, {pinpoints.pinpoint_label(term)}"


def _clip(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ------------------------------------------------------------------ projection


def visible_bases(proceeding: Proceeding):
    return (
        ReliefBasis.objects.filter(relief__proceeding=proceeding)
        .filter(Q(element__claim__proceeding=proceeding) | Q(proposition__in=visible_propositions(proceeding)))
        .select_related("relief", "element__claim", "proposition").order_by("id")
    )


def add_relief(m, proceeding: Proceeding, scope_claim) -> None:
    """Relief that rests on something already on the map, then the rest of what that relief depends on."""
    claims = list(ReliefClaim.objects.filter(relief__proceeding=proceeding, claim__proceeding=proceeding)
                  .select_related("relief").order_by("relief__order", "relief_id", "id"))
    bases = list(visible_bases(proceeding))

    def target(b: ReliefBasis) -> str:
        return f"element:{b.element_id}" if b.element_id else f"prop:{b.proposition_id}"

    found = {link.relief_id: link.relief for link in claims if f"claim:{link.claim_id}" in m.nodes}
    for b in bases:
        if target(b) in m.nodes:
            found.setdefault(b.relief_id, b.relief)
    for relief in found.values():
        m.node("relief", relief)
    for link in claims:
        if link.relief_id in found and f"claim:{link.claim_id}" in m.nodes:
            m.edge(f"reliefclaim:{link.id}", f"claim:{link.claim_id}", f"relief:{link.relief_id}", "RELIEF_CLAIM",
                   ("relief_claim", link.id))
    for b in bases:
        if b.relief_id not in found:
            continue
        if b.proposition_id:
            m.node("prop", b.proposition)
        elif target(b) not in m.nodes:
            # Another claim's element would pull that whole claim in; the relief's details list it instead.
            if scope_claim is not None and b.element.claim_id != scope_claim.id:
                continue
            m.node("element", b.element)
        m.edge(f"reliefbasis:{b.id}", target(b), f"relief:{b.relief_id}", "RELIEF_BASIS", ("relief_basis", b.id),
               label=f"{b.kind.capitalize()} basis for", role=b.kind, review_status=b.review_status)


def add_rulings(m, proceeding: Proceeding) -> None:
    """Rulings linked to something on the map; only those with their document, pinpoint and scope."""
    terms = {t.id: t for t in pinpoints.usable_terms(proceeding)}
    if not terms:
        return
    show_kept((terms.values(), "party_bound"))
    for link in RulingLink.objects.filter(term_id__in=terms).order_by("id"):
        kind = link.target_kind
        tgt = f"{NODE_OF[kind]}:{getattr(link, f'{kind}_id')}"
        if tgt in m.nodes:
            src = m.node("ruling", terms[link.term_id])
            m.edge(f"ruling:{link.id}", src, tgt, "RULING_ON", ("ruling_link", link.id),
                   review_status=link.review_status)


def node_payload(kind: str, obj, proceeding: Proceeding) -> dict:
    code = proceeding.code
    if kind == "relief":
        status = RELIEF_STATUS_WORDS[obj.status]
        return {
            "label": _clip(f"{obj.local_id} {obj.wording}", 160),
            "sublabel": " · ".join(x for x in (obj.get_kind_display(), amount_text(obj), status) if x),
            "href": f"/c/{code}/case/relief?relief={quote(obj.local_id, safe='')}",
            "record": {"type": "relief", "id": obj.id, "local_id": obj.local_id},
            "detail": {"wording": _clip(obj.wording, 2000), "status": status},
        }
    return {
        "label": _clip(obj.exact_text, 160),
        "sublabel": f"Made by the court · {where_text(obj)}",
        "href": pinpoints.term_url(code, obj),
        "source": pinpoints.readers(proceeding, [obj])[obj.id],
        "record": {"type": "order_term", "id": obj.id, "local_id": None},
        "detail": {"kind_label": RULING_WORDS[obj.kind], "exact_text": _clip(obj.exact_text, 2000),
                   "where": where_text(obj), "scope": obj.scope, "context": context_text(obj)},
    }


# ------------------------------------------------------------------ lists for the panel


def _target_label(kind: str, obj) -> str:
    if kind == "element":
        return f"{obj.claim.local_id}: {obj.label}"
    text = {"claim": "title", "proposition": "text", "inference": "reasoning", "relief": "wording"}[kind]
    return _clip(f"{obj.local_id} {getattr(obj, text)}", 160)


def basis_payload(b: ReliefBasis) -> dict:
    kind = "element" if b.element_id else "proposition"
    obj = getattr(b, kind)
    return {"id": b.id, "relief": b.relief.local_id, "kind": b.kind,
            "target": {"kind": NODE_OF[kind], "id": obj.id, "label": _target_label(kind, obj)},
            "note": b.note, "review_status": b.review_status, "revision": b.revision}


def link_payload(link: RulingLink) -> dict:
    kind = link.target_kind
    obj = getattr(link, kind)
    return {"id": link.id, "term_id": link.term_id,
            "target": {"kind": NODE_OF[kind], "id": obj.id, "label": _target_label(kind, obj)},
            "note": link.note, "review_status": link.review_status, "revision": link.revision}


def _visible_links(proceeding: Proceeding):
    rs = inference_services.Reasoning(proceeding)
    links = (RulingLink.objects.filter(term__in=pinpoints.case_terms(proceeding))
             .select_related("claim", "element__claim", "proposition", "inference", "relief").order_by("id"))
    props = set(visible_propositions(proceeding).values_list("id", flat=True))
    return [x for x in links if (not x.proposition_id or x.proposition_id in props)
            and (not x.inference_id or x.inference_id in rs.step_ids)]


def court_records(proceeding: Proceeding) -> dict:
    """Every relief item with what it depends on, and every recorded term with what it still needs, if anything."""
    bases: dict[int, list] = {}
    for b in visible_bases(proceeding):
        bases.setdefault(b.relief_id, []).append(basis_payload(b))
    links: dict[int, list] = {}
    for link in _visible_links(proceeding):
        links.setdefault(link.term_id, []).append(link_payload(link))
    relief = [
        {"id": r.id, "local_id": r.local_id, "wording": r.wording, "kind_label": r.get_kind_display(),
         "amount": amount_text(r), "status": RELIEF_STATUS_WORDS[r.status], "calculation": r.calculation,
         "claims": [{"id": c.claim_id, "local_id": c.claim.local_id, "title": c.claim.title}
                    for c in r.claim_links.all()],
         "bases": bases.get(r.id, [])}
        for r in ReliefSought.objects.filter(proceeding=proceeding).prefetch_related("claim_links__claim")
    ]
    rulings, terms = [], list(pinpoints.case_terms(proceeding))
    show_kept((terms, "party_bound"))
    for t in terms:
        need = pinpoints.missing(t)
        rulings.append({
            "id": t.id, "application_id": t.determination.application_id,
            "kind_label": RULING_WORDS.get(t.kind, t.get_kind_display()), "decided": t.kind in pinpoints.DECIDED,
            "exact_text": t.exact_text, "where": None if need else where_text(t), "context": context_text(t),
            "missing": need, "links": links.get(t.id, []), **pinpoints.payload(t),
        })
    return {"relief": relief, "rulings": rulings}


# ------------------------------------------------------------------ writes


def _relief_in(proceeding: Proceeding, ref) -> ReliefSought:
    relief = inference_services._lookup(ReliefSought.objects.filter(proceeding=proceeding), ref)
    if relief is None:
        raise inference_services.not_found()
    return relief


def _target_in(proceeding: Proceeding, target: dict, allowed: tuple[str, ...]) -> dict:
    kind, ref = target.get("kind"), target.get("id")
    if kind not in allowed:
        raise AnalysisError("That kind of record can't be linked here.")
    find = {
        "claim": inference_services.claim_in, "element": inference_services.element_in,
        "prop": inference_services.proposition_in, "relief": _relief_in,
        "inference": lambda p, r: inference_services.step_in(inference_services.Reasoning(p), r),
    }[kind]
    return {FIELD_OF[kind]: find(proceeding, ref)}


def _review(data: dict) -> str:
    value = data.get("review_status", ReviewStatus.PROPOSED)
    if value not in ReviewStatus.values:
        raise AnalysisError("Unknown review state.")
    return value


@transaction.atomic
def create_basis(*, proceeding: Proceeding, user, data: dict) -> ReliefBasis:
    relief = ReliefSought.objects.select_for_update().get(id=_relief_in(proceeding, data["relief"]).id)
    target = _target_in(proceeding, data["target"], ("element", "prop"))
    if ReliefBasis.objects.filter(relief=relief, **target).exists():
        raise AnalysisError(f"{relief.local_id} already rests on that.", 409, "duplicate")
    return ReliefBasis.objects.create(relief=relief, note=data.get("note", "").strip(), created_by=user,
                                      review_status=_review(data), **target)


@transaction.atomic
def create_link(*, proceeding: Proceeding, user, data: dict) -> RulingLink:
    term = pinpoints.case_terms(proceeding).filter(id=data["term_id"]).first()
    if term is None:
        raise inference_services.not_found()
    OrderTerm.objects.select_for_update().get(id=term.id)  # its pinpoint can't be cleared while the link is made
    term = pinpoints.case_terms(proceeding).get(id=term.id)
    need = pinpoints.missing(term)
    if need:
        raise AnalysisError(f"This can't go on the map as a court ruling yet. {need}", 400, "pinpoint_required")
    target = _target_in(proceeding, data["target"], tuple(FIELD_OF))
    if RulingLink.objects.filter(term=term, **target).exists():
        raise AnalysisError("That ruling is already linked to this record.", 409, "duplicate")
    return RulingLink.objects.create(term=term, note=data.get("note", "").strip(), created_by=user,
                                     review_status=_review(data), **target)


def basis_or_404(proceeding: Proceeding, basis_id: int) -> ReliefBasis:
    row = visible_bases(proceeding).filter(id=basis_id).first()
    if row is None:
        raise inference_services.not_found()
    return row


def link_or_404(proceeding: Proceeding, link_id: int) -> RulingLink:
    row = next((x for x in _visible_links(proceeding) if x.id == link_id), None)
    if row is None:
        raise inference_services.not_found()
    return row


@transaction.atomic
def update_row(row, data: dict):
    """The note and review state of a basis or a ruling link. Nothing else, on it or on what it links, changes."""
    row = type(row).objects.select_for_update().get(id=row.id)
    check_revision(row, data.get("revision"))
    if "note" in data:
        row.note = data["note"].strip()
    if "review_status" in data:
        row.review_status = _review(data)
    bump(row)
    row.save()
    return row

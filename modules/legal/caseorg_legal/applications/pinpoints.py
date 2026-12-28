"""Where in an order or reasons the court said something: the document, the page or paragraph, and its scope.

A term recorded from memory or a clerk's note is useful for tracking compliance, but it is not enough to show as a
finding or ruling of the court. ``missing`` says in words what a term still needs; ``usable_terms`` lists the terms a
proof map may show. Only terms whose document this case may read are ever listed.
"""

from __future__ import annotations

from django.db.models import Exists, OuterRef, Q

from caseorg_core.cases.models import Proceeding
from caseorg_legal.register.models import DocumentClass, DocumentFamily, DocumentFamilyVersion, ParagraphAnchor
from caseorg_legal.register.visibility import permitted_pleading_paragraphs, permitted_pleading_versions

from .models import CourtDetermination, OrderTerm

FIELDS = ("source_version_id", "source_page", "source_paragraph", "scope")
# What the court decided. An observation is something it said without deciding it.
DECIDED = (
    OrderTerm.Kind.OPERATIVE_TERM, OrderTerm.Kind.FACTUAL_FINDING, OrderTerm.Kind.LEGAL_RULING, OrderTerm.Kind.DIRECTION,
)
_NOT_MADE = Q(status__in=("draft", "proposed", "returned", "withdrawn")) | Q(role__in=("proposed", "draft_letter"))


def of_case(proceeding: Proceeding, result: str = "") -> Q:
    """Results of this case, through their application or, for an order made without one, directly. ``result`` is the
    lookup that leads to the result, e.g. ``"determination__"`` from a term."""
    return Q(**{f"{result}application__proceeding": proceeding}) | Q(**{f"{result}proceeding": proceeding})


def readable_orders(proceeding: Proceeding):
    """Versions of this case's orders and reasons that may be read here, whatever their status."""
    return permitted_pleading_versions(proceeding).filter(
        Q(family__home_class=DocumentClass.DECISIONS) | Q(family__doc_type__is_order=True))


def order_versions(proceeding: Proceeding):
    """Those that were made: drafts and proposed orders are not orders."""
    return readable_orders(proceeding).exclude(_NOT_MADE)


def document_label(version: DocumentFamilyVersion) -> str:
    return f"{version.family.display_label} (version {version.version_number})"


def pinpoint_label(term: OrderTerm) -> str:
    parts = [f"p. {term.source_page}"] if term.source_page else []
    if term.source_paragraph:
        parts.append(f"para. {term.source_paragraph}")
    return ", ".join(parts)


def order_documents(proceeding: Proceeding) -> list[dict]:
    rows = (order_versions(proceeding).select_related("family__doc_type", "document_version__evidence_item")
            .order_by("family_id", "-version_number"))
    return [{"version_id": v.id, "label": document_label(v), "type": v.family.doc_type.name, "family_id": v.family_id,
             "date": v.meaningful_date.isoformat() if v.meaningful_date else None,
             "reader": {"label": v.document_version.evidence_item.label, "version": v.document_version.number}
             if v.document_version else None} for v in rows]


def _page_count(version: DocumentFamilyVersion) -> int | None:
    from caseorg_core.extraction.models import ExtractionRun

    if version.document_version_id is None:
        return None
    return (ExtractionRun.objects.filter(version_id=version.document_version_id, page_count__isnull=False)
            .order_by("-generation").values_list("page_count", flat=True).first())


def read(proceeding: Proceeding, data: dict, term: OrderTerm | None = None) -> dict:
    """The pinpoint fields to save, checked together. ValueError says what is wrong; nothing sent, nothing changes."""
    if not any(f in data for f in FIELDS):
        return {}

    def value(name):
        return data[name] if name in data else getattr(term, name, None)

    out = {"scope": str(value("scope") or "").strip(), "source_paragraph": str(value("source_paragraph") or "").strip()}
    if len(out["source_paragraph"]) > 30:
        raise ValueError("Keep the paragraph number under 30 characters, e.g. 42 or 7(a).")
    page = value("source_page")
    if page in (None, ""):
        page = None
    elif isinstance(page, bool) or not str(page).isdigit() or not 1 <= int(page) <= 100000:
        raise ValueError("The page must be a whole number from 1.")
    else:
        page = int(page)
    out["source_page"] = page
    version_id = value("source_version_id")
    if version_id in (None, ""):
        if page or out["source_paragraph"]:
            raise ValueError("Choose the order or reasons that page or paragraph is in.")
        return {**out, "source_version": None}
    if isinstance(version_id, bool) or not str(version_id).isdigit():
        raise ValueError("Choose the order or reasons from this case's court documents.")
    version = order_versions(proceeding).filter(id=int(version_id)).first()
    if version is None:
        raise ValueError("Choose a made order or reasons from this case's court documents. Drafts can't be used.")
    if not page and not out["source_paragraph"]:
        raise ValueError("Give the exact page or paragraph.")
    count = _page_count(version) if page else None
    if count and page > count:
        raise ValueError(f"That document has {count} pages.")
    return {**out, "source_version": version}


def missing(term: OrderTerm) -> str | None:
    """What a term needs before it can be shown as decided by the court, or None."""
    if term.kind not in DECIDED:
        return "An observation is not a finding or ruling."
    if term.source_version_id is None:
        return "Choose the order or reasons it is written in, and the exact page or paragraph."
    if not term.source_page and not term.source_paragraph.strip():
        return "Give the exact page or paragraph."
    if not term.scope.strip():
        return "Say what the ruling covers (its scope)."
    return None


def check_linked(term: OrderTerm) -> None:
    """A ruling already on a proof map keeps its pinpoint and scope."""
    if missing(term) and term.ruling_links.exists():
        raise ValueError("This ruling is on a proof map, so it must keep its document, its page or paragraph and its "
                         "scope. Remove its links on the map first.")


def case_terms(proceeding: Proceeding):
    """Terms of this case with their document, leaving out any written in a document this case may not read."""
    return (
        OrderTerm.objects.filter(of_case(proceeding, "determination__"))
        .filter(Q(source_version__isnull=True) | Q(source_version__in=order_versions(proceeding)))
        .select_related("determination__application", "determination__order_family", "determination__hearing", "source_version__family__doc_type",
                        "source_version__document_version__evidence_item", "party_bound__party")
        .order_by("determination__application_id", "determination_id", "term_number", "id")
    )


def _unreadable(proceeding: Proceeding, family_ref: str):
    """A court document that has versions, none of which this case may read. The register hides it the same way."""
    return Exists(DocumentFamilyVersion.objects.filter(family_id=OuterRef(family_ref))) & ~Exists(
        permitted_pleading_versions(proceeding).filter(family_id=OuterRef(family_ref)))


def hidden_families(proceeding: Proceeding) -> set[int]:
    """Court documents of this case whose name must not be shown here."""
    return set(DocumentFamily.objects.filter(_unreadable(proceeding, "pk"), proceeding=proceeding)
               .values_list("id", flat=True))


def readable_terms(proceeding: Proceeding):
    """Terms of this case, leaving out those of an order this case may not read.

    Unlike ``case_terms``, a term stays when its order was later marked withdrawn or returned: what it tells someone to
    do must not vanish without a word. For a term with no exact document, the order named on the result decides.
    """
    return OrderTerm.objects.filter(of_case(proceeding, "determination__")).filter(
        Q(source_version__in=permitted_pleading_versions(proceeding))
        | (Q(source_version__isnull=True) & ~_unreadable(proceeding, "determination__order_family_id"))
    )


def readable_results(proceeding: Proceeding):
    """Results of this case, leaving out those of an order it may not read, unless a term was read from another one."""
    return CourtDetermination.objects.filter(of_case(proceeding)).filter(
        ~_unreadable(proceeding, "order_family_id")
        | Exists(readable_terms(proceeding).filter(determination_id=OuterRef("pk"))))


def hidden_task_ids(proceeding: Proceeding):
    """Tasks made from a term this case may not read now. They carry the order's words, so they wait out of sight."""
    return (OrderTerm.objects.filter(of_case(proceeding, "determination__"), linked_task__isnull=False)
            .exclude(pk__in=readable_terms(proceeding).values("pk")).values_list("linked_task_id", flat=True))


def order_name(term: OrderTerm) -> str:
    """What to call the order a readable term is in: its document, else what a person called it."""
    det = term.determination
    family = term.source_version.family if term.source_version_id else det.order_family
    return family.display_label if family else det.summary or "Order"


def belongs_to(term: OrderTerm) -> str:
    """The application the term was decided on, or the order's own name when it was made without one."""
    det = term.determination
    return det.application.title if det.application_id else order_name(term)


def term_url(code: str, term: OrderTerm) -> str:
    app = term.determination.application_id
    return f"/c/{code}/applications{f'/{app}' if app else ''}?term={term.id}"


def readers(proceeding: Proceeding, terms) -> dict[int, dict | None]:
    """{term id: where to open its passage}, None for a paper-only document or a term with no document.

    ``terms`` must already be ones this case may read. A paragraph on its own is looked up for its page, in one query
    for all the terms.
    """
    def label(term):
        return term.source_paragraph.strip().rstrip(".")

    located = [t for t in terms if t.source_version_id and t.source_version.document_version_id]
    wanted = [t for t in located if t.source_paragraph]
    rows: dict[tuple[int, str], ParagraphAnchor] = {}
    if wanted:
        for row in (permitted_pleading_paragraphs(proceeding)
                    .filter(family_version_id__in={t.source_version_id for t in wanted},
                            kind=ParagraphAnchor.Kind.PARAGRAPH, label__in={label(t) for t in wanted})
                    .order_by("order", "id")):
            rows.setdefault((row.family_version_id, row.label), row)
    out: dict[int, dict | None] = {t.id: None for t in terms}
    for term in located:
        dv, page, anchor = term.source_version.document_version, term.source_page, None
        row = rows.get((term.source_version_id, label(term))) if term.source_paragraph else None
        if row is not None and (page is None or row.page == page):
            page, anchor = page or row.page, row.anchor_id
        out[term.id] = {"label": dv.evidence_item.label, "version": dv.number, "page": page, "anchor": anchor}
    return out


def usable_terms(proceeding: Proceeding) -> list[OrderTerm]:
    return [t for t in case_terms(proceeding).filter(source_version__isnull=False) if missing(t) is None]


def payload(term: OrderTerm) -> dict:
    """The pinpoint as stored. The label names the register entry only, never text of the document."""
    v = term.source_version
    return {
        "source_version_id": term.source_version_id,
        "source_document": document_label(v) if v else None,
        "source_family_id": v.family_id if v else None,
        "source_page": term.source_page,
        "source_paragraph": term.source_paragraph,
        "scope": term.scope,
        "pinpoint": pinpoint_label(term),
        "pinpoint_missing": missing(term),
    }

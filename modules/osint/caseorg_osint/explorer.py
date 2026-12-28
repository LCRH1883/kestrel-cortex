"""Small, permission-scoped records shared by investigation search, activity and backlinks."""

from django.db.models import Func, Prefetch, Q, TextField, Value

from .dataset_models import PublicRecordRow
from .documents import scope
from .entity_scope import readable_entities
from .hypothesis_service import readable_hypotheses
from .journal_service import readable_entries
from .models import EvidenceReference, FindingCitation, SourcePage, TranscriptLine, VisualReading
from .recordings import clock
from .places import readable_places
from .profile_service import readable_attributes
from .relationships import readable_relationships
from .reports import readable_findings, visible_revisions
from .timeline import readable_events
from .work_service import readable_work_items


SEARCH_FIELDS = {
    "originals": (),  # Includes the first matching page through documents.scope.
    "records": ("cells",),
    "citations": ("quote", "archive_url"),
    "research": ("title", "notes", "url", "query", "outcome", "next_step"),
    "references": ("title", "notes", "url"),
    "entities": ("label", "identifier", "namespace", "kind", "cells"),
    "attributes": ("name", "value", "note", "entity__label"),
    "relationships": ("source__label", "kind", "target__label", "note"),
    "timeline": ("title", "note"),
    "places": ("title", "note"),
    "findings": ("title", "body", "rationale"),
    "hypotheses": ("title", "rationale", "gaps", "links__note"),
    "work": ("title", "notes", "next_step"),
    "flags": ("note",),
    "reports": (),  # Only the text that was actually saved.
}
BACKLINK_KINDS = ("findings", "reports", "hypotheses", "research", "work", "attributes", "flags")
ACTIVITY_KINDS = tuple(k for k in SEARCH_FIELDS if k not in ("records", "citations"))
CREATED = {"originals", "entities", "reports", "citations"}


def scoped_rows(kind, inv, user):
    """Never build a result, including its count, before applying the complete record policy."""
    if kind == "research":
        return readable_entries(inv, user)
    if kind == "references":
        return EvidenceReference.objects.filter(investigation=inv)
    if kind == "records":
        return PublicRecordRow.objects.filter(dataset__in=scope.datasets(inv, user)).select_related(
            "dataset__acquisition__investigation")
    if kind == "attributes":
        return readable_attributes(inv, user).select_related("entity")
    if kind == "relationships":
        return readable_relationships(inv, user).select_related("source", "target")
    return {
        "originals": scope.originals,
        "citations": scope.source_anchors,
        "entities": readable_entities,
        "timeline": readable_events,
        "places": readable_places,
        "findings": readable_findings,
        "hypotheses": readable_hypotheses,
        "work": readable_work_items,
        "flags": scope.visible_flags,
        "reports": visible_revisions,
    }[kind](inv, user)


def report_text(row):
    yield row.manifest["title"]
    yield row.manifest.get("summary", "")
    for figure in row.manifest.get("figures", []):
        for item in figure["rows"]:
            yield item["text"]
    for finding in row.manifest["findings"]:
        yield from (finding["title"], finding["body"], finding.get("rationale", ""))
    for source in row.manifest["sources"]:
        yield from (source["filename"], source["locator"], source.get("publisher", ""), source.get("source_url", ""))


def search_rows(kind, inv, user, query):
    if kind == "originals":
        return scope.search_originals(inv, user, query, include_metadata=True)
    rows = scoped_rows(kind, inv, user)
    if kind == "reports":
        term = query.casefold()
        return [r for r in rows if any(term in value.casefold() for value in report_text(r) if value)]
    if kind in ("records", "entities"):
        # Search every cell, including imported columns outside the entity mapping.
        array = "values" if kind == "records" else "aliases"
        rows = rows.annotate(cells=Func(array, Value("\x1f"), function="array_to_string", output_field=TextField()))
    matches = Q()
    for field in SEARCH_FIELDS[kind]:
        matches |= Q(**{field + "__icontains": query})
    if kind == "hypotheses":
        rows = rows.prefetch_related("links").distinct()
    return rows.filter(matches)


def related_rows(kind, inv, user, original_id, anchor_id):
    rows = scoped_rows(kind, inv, user)
    if kind == "reports":
        key, value = ("anchor_id", anchor_id) if anchor_id else ("original_id", original_id)
        matches = []
        for row in rows:
            row.numbers = [s["number"] for s in row.manifest["sources"] if s[key] == value]
            if row.numbers:
                matches.append(row)
        return matches
    if kind == "flags":
        rows = rows.filter(acquisition_id=original_id)
        return rows.filter(anchor_id=anchor_id) if anchor_id else rows
    lookup, value = ("anchor_id", anchor_id) if anchor_id else ("anchor__acquisition_id", original_id)
    if kind == "findings":
        citations = FindingCitation.objects.filter(**{lookup: value})
        rows = rows.prefetch_related(Prefetch("citations", queryset=citations, to_attr="matched"))
    if kind == "hypotheses":
        # Show both connections explicitly. A later finding edit does not change what was assessed.
        pinned = rows.filter(**{"links__sources__" + lookup: value})
        current = rows.filter(**{"links__finding__citations__" + lookup: value})
        return rows.filter(Q(pk__in=pinned) | Q(pk__in=current)).annotate(
            at_assessment=Q(pk__in=pinned), in_current=Q(pk__in=current))
    return rows.filter(**{"citations__" + lookup: value}).distinct()


def excerpt(query, *values):
    if not query:
        return ""
    for value in values:
        if not value:
            continue
        index = value.casefold().find(query.casefold())
        if index >= 0:
            start, end = max(0, index - 62), index + len(query) + 100
            return ("…" if start else "") + value[start:end].strip() + ("…" if end < len(value) else "")
    return ""


class Results:
    def __init__(self, inv, user, query=""):
        self.inv, self.user, self.query = inv, user, query
        self.verified = set()
        self.catalogs = {}

    def check(self, source):
        key = (self.inv.matter_id, source.sha256, source.size)
        if key not in self.verified:
            with scope.verified_stream(source):
                self.verified.add(key)

    def describe(self, kind, row):
        hit = {"kind": kind, "id": row.pk}
        query = self.query
        title = getattr(row, "title", "")
        label, context = "", ""
        if kind == "originals":
            page = getattr(row, "match_page", None)
            label = f"{row.filename} · Version {row.version}"
            if page:
                self.check(row)
                hit["page"] = page
                label += f" · Page {page}"
                text = SourcePage.objects.get(acquisition=row, number=page).text
                context = excerpt(query, text)
            elif visual := getattr(row, "match_visual", None):
                self.check(row)
                hit["visual_page"] = visual
                label += f" · OCR page {visual}"
                context = excerpt(query, VisualReading.objects.get(acquisition=row, number=visual).text)
            elif spoken := getattr(row, "match_transcript", None):
                self.check(row)
                line = TranscriptLine.objects.get(pk=spoken, transcription__acquisition=row)
                hit["transcript_line"] = line.pk
                label += f" · Machine transcript at {clock(line.start)}"
                context = excerpt(query, line.text)
            else:
                context = excerpt(query, row.publisher, row.url, row.sha256, row.limitations)
        elif kind == "records":
            source = row.dataset.acquisition
            self.check(source)
            hit.update(original_id=source.pk, row=row.number)
            title, label = source.title, row.dataset.locator(row.number, None)
            context = excerpt(query, *row.values)
        elif kind == "citations":
            anchor = scope.verify_anchor(row, self.inv, self.user, verified_originals=self.verified, archive_catalogs=self.catalogs)
            hit.update(original_id=anchor.acquisition_id, anchor_id=anchor.pk)
            title, label, context = anchor.acquisition.title, anchor.locator, excerpt(query, anchor.quote)
        elif kind == "research":
            label = row.get_outcome_display() if row.outcome != "unrecorded" else ""
            context = excerpt(query, row.query, row.notes, row.next_step, row.url)
        elif kind == "references":
            context = excerpt(query, row.notes, row.url)
        elif kind == "entities":
            title, label = row.label, " · ".join(filter(None, (row.get_kind_display(), row.namespace, row.identifier)))
            context = excerpt(query, *row.aliases)
        elif kind == "relationships":
            title = f"{row.source.label} → {row.kind} → {row.target.label}"
            context = excerpt(query, row.note)
        elif kind in ("timeline", "places"):
            label = row.get_precision_display()
            context = excerpt(query, row.note)
        elif kind == "attributes":
            hit["entity_id"] = row.entity_id
            title = f"{row.entity.label} · {row.name}"
            label = row.value[:120] + ("…" if len(row.value) > 120 else "")
            context = excerpt(query, row.note, row.value) if query.casefold() not in label.casefold() else ""
        elif kind == "work":
            label = f"{row.get_kind_display()} · {row.get_status_display()} · {row.get_priority_display()} priority"
            context = excerpt(query, row.next_step, row.notes)
        elif kind == "hypotheses":
            label = row.get_status_display()
            if hasattr(row, "at_assessment"):
                if row.at_assessment:
                    label += " · Cited when assessed"
                if row.in_current:
                    label += " · Cited by current finding"
            if query:
                context = excerpt(query, row.rationale, row.gaps, *(link.note for link in row.links.all()))
        elif kind == "findings":
            label = f"Confidence · {row.get_confidence_display()}"
            if hasattr(row, "matched"):
                hit["anchors"] = [c.anchor_id for c in row.matched]
                uses = [f"{c.get_capture_side_display()} · {c.get_role_display()}" if c.capture_side
                        else c.get_role_display() for c in row.matched]
                label = " / ".join(dict.fromkeys(uses))
            context = excerpt(query, row.body, row.rationale)
        elif kind == "reports":
            title, label = row.manifest["title"], f"Saved report {row.pk}"
            if hasattr(row, "numbers"):
                hit["numbers"] = row.numbers
                label += " · " + ", ".join(f"[{n}]" for n in row.numbers)
            if query:
                context = excerpt(query, *list(report_text(row))[1:])
        elif kind == "flags":
            hit.update(original_id=row.acquisition_id, anchor_id=row.anchor_id)
            title = row.acquisition.title
            status = "Completed" if row.completed_at else "Flagged"
            label = f"{status} · " + (row.anchor.locator if row.anchor_id else "Original file")
            context = excerpt(query, row.note)
        return {**hit, "title": title, "label": label, "context": context}


def group(results, kind, rows, page, size):
    total = len(rows) if isinstance(rows, list) else rows.count()
    page = max(1, min(page, (total + size - 1) // size))
    start = (page - 1) * size
    if not isinstance(rows, list):
        rows = rows.order_by("-pk")
    items, unavailable = [], 0
    if total:
        for row in rows[start:start + size]:
            try:
                items.append(results.describe(kind, row))
            except scope.SourceUnavailable:
                # Keep other matches usable. Never reveal a failed excerpt or relax access checks.
                if not results.query:
                    raise
                unavailable += 1
    return {"kind": kind, "total": total, "page": page, "page_size": size,
            "items": items, "unavailable": unavailable}

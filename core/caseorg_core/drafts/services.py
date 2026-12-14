"""Draft creation, saving and source-link status. Used by the API and the seed."""

import hashlib
import io
import re
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Max

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import spreadsheet_label
from caseorg_core.documents import scope, vault
from caseorg_core.documents.models import Blob, DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search

from . import wordfile
from .models import DocumentSourceLink, RevisionRendition, WorkingDocument, WorkingRevision

MAX_CONTENT_CHARS = 5_000_000
MARKDOWN_MEDIA_TYPE = "text/markdown; charset=utf-8"

STATUS_LINKED = "source-linked"
STATUS_EDITED = "source-linked, edited"
STATUS_UNAVAILABLE = "source unavailable"


# ------------------------------------------------------------------ scope


class VisibilityCache:
    """Per-request memo of which document versions this proceeding may see (via documents.scope)."""

    def __init__(self, proceeding: Proceeding):
        self.proceeding = proceeding
        self._items: dict[int, bool] = {}
        self._versions: dict[int, bool] = {}

    def version_visible(self, version: DocumentVersion) -> bool:
        if version.id not in self._versions:
            item_id = version.evidence_item_id
            if item_id not in self._items:
                self._items[item_id] = scope.visible_items(self.proceeding).filter(pk=item_id).exists()
            self._versions[version.id] = self._items[item_id] and (
                scope.visible_versions(self.proceeding, version.evidence_item).filter(pk=version.id).exists()
            )
        return self._versions[version.id]


def newest_ready_run(version: DocumentVersion) -> ExtractionRun | None:
    return version.extraction_runs.filter(status=ExtractionRun.Status.READY).order_by("-generation").first()


# ------------------------------------------------------------------ bytes


def store_bytes(data: bytes, media_type: str) -> Blob:
    """Write the exact bytes to the vault (content-addressed, write-once)."""
    temp = vault.receive(io.BytesIO(data))
    blob, _ = vault.commit(temp, media_type)
    return blob


def store_markdown(content: str) -> Blob:
    return store_bytes(content.encode("utf-8"), MARKDOWN_MEDIA_TYPE)


def store_for(document_format: str, content: str = "", data: bytes | None = None) -> Blob:
    if document_format == WorkingDocument.Format.DOCX:
        return store_bytes(data or b"", wordfile.MEDIA_TYPE)
    return store_markdown(content)


# ------------------------------------------------------------------ link status


_QUOTE_PREFIX = re.compile(r"^\s*(?:>\s?)+")


def flatten(text: str) -> str:
    """Compare text ignoring blockquote markers, line breaks and runs of spaces."""
    lines = (_QUOTE_PREFIX.sub("", line) for line in text.splitlines())
    return " ".join(" ".join(lines).split())


def quote_is_verbatim(quote: str, text: str) -> bool:
    q = flatten(quote)
    return not q or q in flatten(text)


def page_label(start: int | None, end: int | None) -> str:
    if start is None:
        return ""
    if end is None or end == start:
        return f"PDF p. {start}"
    return f"PDF pp. {start}–{end}"


def reader_url(code: str, label: str, version: int, page: int | None, anchor_id: int | None = None) -> str:
    url = f"/c/{code}/read/{label}?v={version}"
    if page:
        url += f"&page={page}"
    if anchor_id:
        url += f"&anchor={anchor_id}"
    return url


def link_payload(link: DocumentSourceLink, text: str, code: str, visible: VisibilityCache) -> dict:
    version = link.version
    if not visible.version_visible(version):
        # Revoked or never permitted here: reveal nothing about the source.
        return {"id": link.id, "position": link.position, "status": STATUS_UNAVAILABLE, "available": False}
    item = version.evidence_item
    location = page_label(link.page_start, link.page_end)
    if version.kind in (DocumentVersion.Kind.CSV, DocumentVersion.Kind.XLSX) and link.anchor_id:
        if link.anchor.version_id == version.id:
            location = spreadsheet_label(link.anchor)
    return {
        "id": link.id,
        "position": link.position,
        "available": True,
        "status": STATUS_LINKED if quote_is_verbatim(link.original_quote, text) else STATUS_EDITED,
        "label": item.label,
        "title": item.title,
        "version": version.number,
        "page_start": link.page_start,
        "page_end": link.page_end,
        "page_label": location,
        "origin": link.origin,
        "section_ref": link.section_ref,
        "original_quote": link.original_quote,
        "anchor_id": link.anchor_id,
        "open_url": reader_url(code, item.label, version.number, link.page_start, link.anchor_id),
    }


def source_state(revision: WorkingRevision) -> dict:
    """Verbatim vs edited state of a revision's quotations (no source names; safe for search hits)."""
    quotes = list(revision.links.values_list("original_quote", flat=True))
    if not quotes:
        return {"source_state": "", "link_count": 0, "edited_count": 0}
    edited = sum(1 for q in quotes if not quote_is_verbatim(q, revision.text))
    return {
        "source_state": STATUS_EDITED if edited else STATUS_LINKED,
        "link_count": len(quotes),
        "edited_count": edited,
    }


# ------------------------------------------------------------------ building from sources


class SourceNotFound(Exception):
    """An anchor or source is missing or not visible in this proceeding (reported as 404)."""


@dataclass
class Section:
    version: DocumentVersion
    quote: str
    page_start: int | None
    page_end: int | None
    origin: str
    anchor: Anchor | None = None
    run: ExtractionRun | None = None


@dataclass
class Built:
    content: str
    links: list[dict] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)


def _origin_note(origin: str) -> str:
    return {"ocr": "OCR text", "mixed": "Embedded + OCR text", "transcription": "Manual transcription"}.get(origin, "")


def sections_for_anchors(proceeding: Proceeding, anchor_ids: list[int], visible: VisibilityCache) -> list[Section]:
    anchors = {
        a.id: a
        for a in Anchor.objects.filter(id__in=anchor_ids).select_related("version__evidence_item")
    }
    out = []
    for anchor_id in anchor_ids:
        anchor = anchors.get(anchor_id)
        if anchor is None or not visible.version_visible(anchor.version):
            raise SourceNotFound(f"Anchor {anchor_id} is not available in this proceeding")
        out.append(Section(
            version=anchor.version, quote=anchor.quote, page_start=anchor.page_start,
            page_end=anchor.page_end or anchor.page_start, origin=anchor.origin, anchor=anchor, run=anchor.run,
        ))
    return out


def sections_for_pages(proceeding: Proceeding, spec: dict, visible: VisibilityCache) -> list[Section]:
    """spec = {label, version, pages: [...]} or {label, version, whole: true}."""
    try:
        version = scope.version_or_404(proceeding, str(spec["label"]), int(spec["version"]))
    except Exception as exc:  # Http404, KeyError, ValueError: same answer for all
        raise SourceNotFound("No such source in this proceeding") from exc
    run = newest_ready_run(version)
    if run is None:
        raise SourceNotFound("This source has no extracted text yet")
    blocks = run.blocks.all().order_by("order")
    if spec.get("whole"):
        # DOCX runs store both fixed-PDF page blocks (page != None) and semantic section
        # blocks (page == None, for search); whole-source extraction uses the page blocks only.
        if (
            version.kind in (DocumentVersion.Kind.DOCX, DocumentVersion.Kind.EMAIL)
            and blocks.filter(page__isnull=False).exists()
        ):
            blocks = blocks.filter(page__isnull=False)
    else:
        pages = sorted({int(p) for p in spec.get("pages") or []})
        if not pages:
            raise SourceNotFound("Choose at least one page")
        blocks = blocks.filter(page__in=pages)
        found = {b.page for b in blocks}
        if missing := [p for p in pages if p not in found]:
            raise SourceNotFound(f"Page(s) {', '.join(map(str, missing))} not found")
    return [
        Section(version=version, quote=b.text, page_start=b.page, page_end=b.page, origin=b.origin, run=run)
        for b in blocks
    ]


def build_markdown(title: str, sections: list[Section], include_headings: bool = True) -> Built:
    lines: list[str] = [f"# {title}", ""]
    built = Built(content="")
    for position, s in enumerate(sections, start=1):
        item = s.version.evidence_item
        pages = page_label(s.page_start, s.page_end) or spreadsheet_label(s.anchor)
        heading = ""
        if include_headings:
            parts = [item.label, item.title, pages, _origin_note(s.origin)]
            heading = " · ".join(p for p in parts if p)
            lines += [f"## {heading}", ""]
        first = len(lines) + 1
        quote_lines = [ln for ln in s.quote.splitlines() if ln.strip()] or ["(no text on this page)"]
        lines += [f"> {ln}" for ln in quote_lines]
        last = len(lines)
        citation = f"— {item.label} v{s.version.number}" + (f", {pages}" if pages else "")
        if s.origin == "ocr":
            citation += " (OCR text)"
        lines += ["", citation, ""]
        built.links.append({
            "position": position,
            "anchor": s.anchor,
            "version": s.version,
            "run": s.run,
            "page_start": s.page_start,
            "page_end": s.page_end,
            "origin": s.origin,
            "section_ref": heading[:300] or f"lines {first}–{last}",
            "original_quote": s.quote,
        })
        if item.label not in built.labels:
            built.labels.append(item.label)
    built.content = "\n".join(lines).rstrip("\n") + "\n"
    return built


def default_title(sections: list[Section]) -> str:
    labels: list[str] = []
    for s in sections:
        if s.version.evidence_item.label not in labels:
            labels.append(s.version.evidence_item.label)
    if len(sections) == 1:
        s = sections[0]
        location = page_label(s.page_start, s.page_end) or spreadsheet_label(s.anchor)
        if location:
            return f"Note from {labels[0]} {location}"[:300]
    return "Note from " + ", ".join(labels[:4]) + (" and others" if len(labels) > 4 else "")


# ------------------------------------------------------------------ create and save


def _next_number(document: WorkingDocument) -> int:
    return (document.revisions.aggregate(m=Max("number"))["m"] or 0) + 1


def _copy_links(src: WorkingRevision | None, dest: WorkingRevision) -> None:
    if src is None:
        return
    DocumentSourceLink.objects.bulk_create(
        DocumentSourceLink(
            revision=dest, position=l.position, anchor_id=l.anchor_id, version_id=l.version_id, run_id=l.run_id,
            page_start=l.page_start, page_end=l.page_end, origin=l.origin, section_ref=l.section_ref,
            original_quote=l.original_quote,
        )
        for l in src.links.all()
    )


@transaction.atomic
def create_document(
    *, proceeding: Proceeding, user, title: str, content: str, origin: str,
    links: list[dict] | None = None, copy_links_from: WorkingRevision | None = None,
    idempotency_key: str = "initial", document_format: str = WorkingDocument.Format.MARKDOWN,
    data: bytes | None = None, derived_from: WorkingRevision | None = None, derivation: dict | None = None,
    kind: str = WorkingDocument.Kind.NOTE,
) -> WorkingDocument:
    """A new private document with revision 1. For DOCX, `data` is the bytes and `content` their text."""
    blob = store_for(document_format, content, data)
    doc = WorkingDocument.objects.create(
        proceeding=proceeding, title=title, origin=origin, created_by=user,
        kind=kind, format=document_format,
        derived_from=derived_from, derivation=derivation or {},
    )
    rev = WorkingRevision.objects.create(
        document=doc, number=1, blob=blob, title=title, text=content,
        search_text=normalize_for_search(content), idempotency_key=idempotency_key, created_by=user,
    )
    for spec in links or []:
        DocumentSourceLink.objects.create(revision=rev, **spec)
    _copy_links(copy_links_from, rev)
    doc.head = rev
    doc.save(update_fields=["head", "updated_at"])
    return doc


@dataclass
class SaveResult:
    revision: WorkingRevision
    conflict: bool
    replayed: bool
    head: WorkingRevision


def save_content(
    *, document_id: int, user, content: str, parent_number: int, idempotency_key: str, title: str | None = None,
) -> SaveResult:
    """Persist a new Markdown revision. A stale parent is saved as a non-head branch and reported as a conflict."""
    blob = store_markdown(content)  # outside the lock; content-addressed and idempotent
    return _save_revision(document_id=document_id, user=user, blob=blob, text=content,
                          parent_number=parent_number, idempotency_key=idempotency_key, title=title)


def save_docx(
    *, document_id: int, user, data: bytes, parent_number: int, idempotency_key: str, title: str | None = None,
) -> SaveResult:
    """Persist exported DOCX bytes as a new revision. Call wordfile.validate first."""
    text = wordfile.extract_text(data)
    blob = store_bytes(data, wordfile.MEDIA_TYPE)
    return _save_revision(document_id=document_id, user=user, blob=blob, text=text,
                          parent_number=parent_number, idempotency_key=idempotency_key, title=title)


def _save_revision(
    *, document_id: int, user, blob: Blob, text: str, parent_number: int, idempotency_key: str,
    title: str | None,
) -> SaveResult:
    with transaction.atomic():
        doc = WorkingDocument.objects.select_for_update().get(pk=document_id)
        existing = doc.revisions.filter(idempotency_key=idempotency_key).first()
        if existing is not None:
            return SaveResult(existing, existing.conflict_of_id is not None, True, doc.head)

        parent = doc.revisions.filter(number=parent_number).first()
        is_conflict = doc.head is None or parent_number != doc.head.number
        new_title = (title or "").strip()[:300] or doc.title
        rev = WorkingRevision.objects.create(
            document=doc,
            number=_next_number(doc),
            parent=parent,
            blob=blob,
            title=new_title,
            text=text,
            search_text=normalize_for_search(text),
            idempotency_key=idempotency_key,
            conflict_of=doc.head if is_conflict else None,
            created_by=user,
        )
        _copy_links(parent if is_conflict else doc.head, rev)
        if is_conflict:
            doc.save(update_fields=["updated_at"])
            return SaveResult(rev, True, False, doc.head)
        doc.head = rev
        doc.title = new_title
        doc.save(update_fields=["head", "title", "updated_at"])
        return SaveResult(rev, False, False, rev)


def ensure_block_anchor(*, block: SourceBlock, quote: str, user) -> Anchor:
    """Reuse an anchor for this exact passage, or create one from the stored page text."""
    run = block.run
    existing = Anchor.objects.filter(
        version_id=run.version_id, page_start=block.page, quote=quote, kind=Anchor.Kind.TEXT
    ).order_by("id").first()
    if existing:
        return existing
    start = block.text.find(quote)
    if start < 0:
        raise SourceNotFound("Quote not found on that page")
    end = start + len(quote)
    rects: list[list[float]] = []
    for s, e, x0, top, x1, bottom in block.words:
        if s >= start and e <= end:
            if rects and abs(rects[-1][1] - top) < 0.002:
                rects[-1][2] = max(rects[-1][2], x1)
                rects[-1][3] = max(rects[-1][3], bottom)
            else:
                rects.append([x0, top, x1, bottom])
    return Anchor.objects.create(
        version_id=run.version_id,
        run=run,
        rendition=run.rendition,
        kind=Anchor.Kind.TEXT,
        segments=[{"block_id": block.id, "page": block.page, "start": start, "end": end, "rects": rects}],
        page_start=block.page,
        page_end=block.page,
        quote=quote,
        quote_sha256=hashlib.sha256(quote.encode("utf-8")).hexdigest(),
        prefix=block.text[max(0, start - 200):start],
        suffix=block.text[end:end + 200],
        origin=block.origin,
        created_by=user,
    )


# ------------------------------------------------------------------ Word derivatives and renditions


def convert_to_docx(*, revision: WorkingRevision, user, title: str | None = None) -> WorkingDocument:
    """A Word copy of a Markdown revision. Source links travel with it; the note itself is untouched."""
    doc = revision.document
    new_title = (title or "").strip()[:300] or f"{doc.title} (Word)"
    built = wordfile.from_markdown(new_title, revision.text)
    return create_document(
        proceeding=doc.proceeding, user=user, title=new_title, content=built.text,
        origin=WorkingDocument.Origin.CONVERTED, copy_links_from=revision,
        document_format=WorkingDocument.Format.DOCX, data=built.data, derived_from=revision,
        derivation={"converted_from": "markdown", "source_document": doc.id, "source_revision": revision.number},
    )


def clean_copy(*, revision: WorkingRevision, user, remove_comments: bool, title: str | None = None) -> WorkingDocument:
    """A separate derivative with every tracked change accepted. The choice is recorded on it."""
    doc = revision.document
    data = wordfile.accept_all_changes(revision.blob.path.read_bytes(), remove_comments=remove_comments)
    wordfile.validate(data)
    new_title = (title or "").strip()[:300] or f"{doc.title} (clean copy of rev {revision.number})"
    return create_document(
        proceeding=doc.proceeding, user=user, title=new_title, content=wordfile.extract_text(data),
        origin=WorkingDocument.Origin.CLEAN_COPY, copy_links_from=revision,
        document_format=WorkingDocument.Format.DOCX, data=data, derived_from=revision,
        derivation={
            "tracked_changes": "accepted",
            "comments": "removed" if remove_comments else "kept",
            "source_document": doc.id,
            "source_revision": revision.number,
            "source_sha256": revision.blob.sha256,
            "chosen_by": user.get_username(),
        },
    )


def freeze_pdf(*, revision: WorkingRevision, user) -> tuple[RevisionRendition, bool]:
    """Render the exact saved bytes to PDF once and keep it in the vault, tied to that revision."""
    existing = revision.renditions.filter(kind=RevisionRendition.Kind.PDF).select_related("blob").first()
    if existing is not None:
        return existing, False
    data = revision.blob.path.read_bytes()
    if vault.sha256_of(revision.blob.path) != revision.blob.sha256:
        raise wordfile.ConversionFailed("The saved revision's bytes do not match their recorded hash")
    pdf = wordfile.freeze_pdf(data)
    pages = wordfile.pdf_page_count(pdf)
    if pages < 1:
        raise wordfile.ConversionFailed("The frozen PDF has no pages")
    blob = store_bytes(pdf, "application/pdf")
    with transaction.atomic():
        existing = revision.renditions.filter(kind=RevisionRendition.Kind.PDF).first()
        if existing is not None:
            return existing, False
        return RevisionRendition.objects.create(
            revision=revision, kind=RevisionRendition.Kind.PDF, blob=blob, source_sha256=revision.blob.sha256,
            converter=wordfile.libreoffice_version(), page_count=pages, created_by=user,
        ), True

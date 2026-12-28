"""Reading progress and bookmarks for one person (see ``reading_models``).

Every read goes through ``documents.scope``: a person only records, sees or resumes versions permitted in the case.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun

from .reading_models import PageView, ReaderBookmark

MAX_PAGE = 100_000  # a page number beyond this is a mistake, whatever the document says
MAX_BATCH = 500  # pages recorded in one request


class ReadingError(ValueError):
    pass


# --------------------------------------------------------------------------- pages and progress


def clean_pages(values, page_count: int | None = None) -> list[int]:
    """Whole page numbers from 1 to the page count (or MAX_PAGE when unknown), sorted, each once."""
    top = page_count or MAX_PAGE
    out = set()
    for value in values or []:
        if isinstance(value, bool):
            continue
        try:
            n = int(value)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= top and n == value:
            out.add(n)
    return sorted(out)


def progress(pages: list[int], page_count: int | None) -> int | None:
    """Whole percent of pages seen. 100 only when every page was seen; None when the page count is unknown."""
    if not page_count:
        return None
    seen = len([p for p in set(pages) if 1 <= p <= page_count])
    if seen >= page_count:
        return 100
    return min(99, seen * 100 // page_count)


def page_counts(versions: list[DocumentVersion]) -> dict[int, int | None]:
    """{version id: page count} from the latest extraction run that knows it; an image is one page."""
    counts: dict[int, int | None] = {v.id: (1 if v.kind == DocumentVersion.Kind.IMAGE else None) for v in versions}
    runs = (
        ExtractionRun.objects.filter(version_id__in=[v.id for v in versions if counts[v.id] is None],
                                     page_count__isnull=False, page_count__gt=0)
        .order_by("version_id", "-generation")
        .distinct("version_id")
        .values_list("version_id", "page_count")
    )
    counts.update(dict(runs))
    return counts


def summary(view: PageView | None, version: DocumentVersion, page_count: int | None) -> dict:
    pages = clean_pages(view.pages if view else [], page_count)
    percent = progress(pages, page_count)
    return {
        "label": version.evidence_item.label,
        "title": version.evidence_item.title,
        "version": version.number,
        "page_count": page_count,
        "pages_seen": len(pages),
        "seen": pages,
        "percent": percent,
        "complete": percent == 100,
        "last_page": view.last_page if view else None,
        "updated_at": view.updated_at if view else None,
    }


@transaction.atomic
def record(user, version: DocumentVersion, pages, last_page=None) -> dict:
    """Add pages seen (a batch from the reader) and move the resume point. Pages already seen stay seen."""
    if not isinstance(pages, list) or len(pages) > MAX_BATCH:
        raise ReadingError(f"Send a list of up to {MAX_BATCH} page numbers.")
    count = page_counts([version])[version.id]
    new = clean_pages(pages, count)
    view, created = PageView.objects.select_for_update().get_or_create(user=user, version=version)
    merged = clean_pages([*view.pages, *new], count)
    resume = clean_pages([last_page], count) if last_page is not None else []
    if merged != view.pages or (resume and resume[0] != view.last_page) or created:
        view.pages = merged
        if resume:
            view.last_page = resume[0]
        elif new:
            view.last_page = new[-1]
        view.save()
    return summary(view, version, count)


def version_progress(user, version: DocumentVersion) -> dict:
    view = PageView.objects.filter(user=user, version=version).first()
    return summary(view, version, page_counts([version])[version.id])


def _current_versions(proceeding: Proceeding, labels: list[str] | None) -> list[DocumentVersion]:
    """The latest version permitted here of each visible item (optionally only these labels)."""
    versions = scope.all_visible_versions(proceeding).filter(
        evidence_item__in=scope.visible_items(proceeding)
    ).select_related("evidence_item")
    if labels is not None:
        versions = versions.filter(evidence_item__label__in=labels)
    latest: dict[int, DocumentVersion] = {}
    for v in versions.order_by("evidence_item_id", "number"):
        latest[v.evidence_item_id] = v
    return list(latest.values())


def case_progress(user, proceeding: Proceeding, labels: list[str] | None = None) -> list[dict]:
    """Progress on the current version of each item this person has started (or of each label asked for)."""
    versions = _current_versions(proceeding, labels)
    views = {pv.version_id: pv for pv in PageView.objects.filter(user=user, version__in=versions)}
    if labels is None:
        versions = [v for v in versions if v.id in views]
    counts = page_counts(versions)
    rows = [summary(views.get(v.id), v, counts[v.id]) for v in versions]
    for row in rows:
        row.pop("seen")  # the list needs only the totals
    return rows


def part_read(user, proceeding: Proceeding, limit: int = 6) -> list[dict]:
    """Items started but not finished, most recently read first (Overview › Resume review)."""
    rows = [r for r in case_progress(user, proceeding) if r["pages_seen"] and not r["complete"]]
    rows.sort(key=lambda r: r["updated_at"], reverse=True)
    return rows[:limit]


# --------------------------------------------------------------------------- bookmarks


def bookmark_json(b: ReaderBookmark) -> dict:
    return {"id": b.id, "parent": b.parent_id, "title": b.title, "page": b.page, "position": b.position,
            "updated_at": b.updated_at}


def bookmarks(user, version: DocumentVersion) -> list[dict]:
    rows = ReaderBookmark.objects.filter(user=user, version=version, deleted_at__isnull=True)
    return [bookmark_json(b) for b in rows]


def _title(value) -> str:
    title = " ".join(str(value or "").split())
    if not title:
        raise ReadingError("Give the bookmark a name.")
    if len(title) > 200:
        raise ReadingError("Keep the name under 200 characters.")
    return title


def _page(value, version: DocumentVersion) -> int:
    pages = clean_pages([value], page_counts([version])[version.id])
    if not pages:
        raise ReadingError("Choose a page in this document.")
    return pages[0]


def _parent(user, version: DocumentVersion, parent_id, moving: ReaderBookmark | None = None):
    if parent_id in (None, ""):
        return None
    parent = ReaderBookmark.objects.filter(
        pk=parent_id, user=user, version=version, deleted_at__isnull=True
    ).first()
    if parent is None:
        raise ReadingError("That bookmark is not in this document.")
    node = parent
    while node is not None:
        if moving is not None and node.pk == moving.pk:
            raise ReadingError("A bookmark cannot go inside itself.")
        node = node.parent
    below = _height(moving) if moving is not None else 1
    if parent.depth() + below > ReaderBookmark.MAX_DEPTH:
        raise ReadingError(f"Bookmarks nest up to {ReaderBookmark.MAX_DEPTH} levels.")
    return parent


def _height(b: ReaderBookmark) -> int:
    """Levels from this bookmark down to its deepest live child (1 = no children)."""
    kids = list(b.children.filter(deleted_at__isnull=True))
    return 1 + max((_height(k) for k in kids), default=0)


def add_bookmark(user, version: DocumentVersion, data: dict) -> ReaderBookmark:
    parent = _parent(user, version, data.get("parent"))
    siblings = ReaderBookmark.objects.filter(user=user, version=version, parent=parent, deleted_at__isnull=True)
    return ReaderBookmark.objects.create(
        user=user, version=version, parent=parent, title=_title(data.get("title")),
        page=_page(data.get("page"), version), position=siblings.count(),
    )


def change_bookmark(user, bookmark: ReaderBookmark, data: dict) -> ReaderBookmark:
    if "title" in data:
        bookmark.title = _title(data["title"])
    if "page" in data:
        bookmark.page = _page(data["page"], bookmark.version)
    if "parent" in data:
        bookmark.parent = _parent(user, bookmark.version, data["parent"], moving=bookmark)
    if "position" in data:
        try:
            bookmark.position = max(0, int(data["position"]))
        except (TypeError, ValueError) as exc:
            raise ReadingError("Position must be a whole number.") from exc
    bookmark.save()
    return bookmark


@transaction.atomic
def delete_bookmark(bookmark: ReaderBookmark) -> int:
    """Tombstones the bookmark and everything nested under it. Returns how many were deleted."""
    now = timezone.now()
    todo, done = [bookmark], 0
    while todo:
        node = todo.pop()
        todo.extend(node.children.filter(deleted_at__isnull=True))
        node.deleted_at = now
        node.save(update_fields=["deleted_at", "updated_at"])
        done += 1
    return done

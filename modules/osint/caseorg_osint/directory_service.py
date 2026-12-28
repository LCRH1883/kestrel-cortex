"""Build a directory without creating a second copy of any evidence or an inferred source link."""

from collections import Counter, defaultdict
from hashlib import sha256
from unicodedata import normalize
from urllib.parse import urlsplit

from django.db.models import F
from django.http import Http404

from .assessment_models import SourceAssessment, assessment_map
from .documents import scope
from .models import EvidenceReference


def _text(value):
    return normalize("NFC", " ".join(value.split()))


def _website(url):
    # A host is a display group. It never establishes that two documents have the same author.
    try:
        return (urlsplit(url).hostname or "").rstrip(".").lower()
    except ValueError:
        return ""


def _group(by, publisher, website):
    if publisher and (by == "publisher" or not website):
        basis, label = "publisher", publisher
    elif website:
        basis, label = "website", website
    else:
        basis, label = "unknown", "No publisher or website"
    key = sha256(f"{basis}:{label.casefold()}".encode()).hexdigest()
    return key, basis, label


def _records(inv, user, by):
    bookmarks = {r["id"]: r for r in EvidenceReference.objects.filter(
        investigation=inv, investigation__owner=user,
    ).values("id", "title", "url", at=F("created_at"))}
    captures = list(scope.originals(inv, user).values(
        "id", "kind", "series", "version", "title", "filename", "url", "publisher",
        at=F("captured_at"), bookmark_id=F("source_reference_id"), rating=F("assessment__rating"),
    ))
    versions = Counter(r["series"] for r in captures)
    linked = Counter()
    publishers = defaultdict(dict)
    for item in captures:
        item["type"] = "capture"
        item["version_count"] = versions[item["series"]]
        item["rating"] = item["rating"] or SourceAssessment.Rating.UNASSESSED
        publisher = _text(item["publisher"])
        bookmark = bookmarks.get(item["bookmark_id"])
        if bookmark:
            pk = bookmark["id"]
            item["bookmark_title"] = bookmark["title"]
            linked[pk] += 1
            if publisher:
                publishers[pk][publisher.casefold()] = publisher
        else:
            item["bookmark_id"] = None
        yield _group(by, publisher, _website(item["url"])), item

    for pk, bookmark in bookmarks.items():
        # A bookmark can be filed with its one explicitly linked publisher. If there are several,
        # keep the website instead of arbitrarily choosing one. URL similarity never creates a link.
        labels = publishers[pk]
        publisher = next(iter(labels.values())) if len(labels) == 1 else ""
        bookmark.update(type="bookmark", capture_count=linked[pk])
        yield _group(by, publisher, _website(bookmark["url"])), bookmark


def _counts(items):
    return {
        "captures": sum(r["type"] == "capture" for r in items),
        "bookmarks": sum(r["type"] == "bookmark" for r in items),
        "unassessed": sum(r.get("rating") == "unassessed" for r in items),
        "uncaptured": sum(r.get("capture_count") == 0 for r in items),
    }


def _matches(item, choice):
    if choice == "uncaptured":
        return item.get("capture_count") == 0
    return choice in ("all", item["type"] + "s", item.get("rating"))


def _capture_details(inv, user, items):
    # Fetch long notes and receipt details only for the visible page.
    selected = {row["id"]: row for row in items if row["type"] == "capture"}
    if not selected:
        return
    details = scope.originals(inv, user).filter(pk__in=selected).values(
        "id", "sha256", "size", "observed_at", "published_at", "limitations", "report_allowed",
    )
    assessments = assessment_map(selected)
    for row in details:
        pk = row["id"]
        selected[pk].update(receipt=row, assessment=assessments[pk])
    if any("receipt" not in row for row in selected.values()):
        raise Http404


def _page(total, requested, size):
    page = min(requested, max(1, (total + size - 1) // size))
    start = (page - 1) * size
    return {"total": total, "page": page, "page_size": size}, slice(start, start + size)


def directory_page(inv, user, fields):
    term = _text(fields["q"]).casefold()
    selected = fields.get("group")
    series = fields.get("series")
    bookmark = fields.get("bookmark")
    grouped, matched = {}, []
    for (key, basis, label), row in _records(inv, user, fields["by"]):
        if selected and key != selected:
            continue
        if series:
            if row.get("series") != series:
                continue
            key, basis, label = str(series), "series", row["title"]
        if bookmark:
            if row["type"] == "bookmark" and row["id"] == bookmark:
                key, basis, label = str(bookmark), "bookmark", row["title"]
            elif row.get("bookmark_id") == bookmark:
                key, basis, label = str(bookmark), "bookmark", row["bookmark_title"]
            else:
                continue
        if term and not any(term in _text(value).casefold() for value in (
            label, row["title"], row["url"], row.get("filename", ""),
            row.get("publisher", ""), row.get("bookmark_title", ""),
        )):
            continue
        matched.append(row)
        if not _matches(row, fields["filter"]):
            continue
        group = grouped.setdefault(key, {"key": key, "basis": basis, "label": label, "items": []})
        group["items"].append(row)

    groups = list(grouped.values())
    for group in groups:
        rows = group["items"]
        if series:
            rows.sort(key=lambda r: r["version"], reverse=True)
            group["label"] = rows[0]["title"]
        else:
            rows.sort(key=lambda r: (r["at"], r["id"]), reverse=True)
        group["counts"] = _counts(rows)
    groups.sort(key=lambda g: g["items"][0]["at"], reverse=True)
    if selected or series or bookmark:
        pagination, section = _page(len(groups[0]["items"]) if groups else 0, fields["page"], 20)
        if groups:
            groups[0]["items"] = groups[0]["items"][section]
    else:
        pagination, section = _page(len(groups), fields["page"], 10)
        groups = groups[section]
        for group in groups:
            group["items"] = group["items"][:3]
    _capture_details(inv, user, (r for group in groups for r in group["items"]))
    return {"counts": _counts(matched), "groups": groups, **pagination}

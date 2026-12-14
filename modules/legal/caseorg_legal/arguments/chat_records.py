"""Visible chat bookmarks and exact passage coverage. Never read the original upload for a link."""

from collections import defaultdict
from urllib.parse import quote

from django.db.models import Exists, F, OuterRef

from caseorg_core.chats.models import ChatReviewBookmark, ChatSource
from caseorg_core.chats.services import people, visible
from caseorg_core.documents import scope
from caseorg_legal.binders.chat_exhibit_state import span
from caseorg_legal.binders.models import ChatExhibitSource


def sections(catalog):
    # Avoid naming an exhibit based on another source that has disappeared from this case.
    missing = ChatExhibitSource.objects.filter(exhibit_id=OuterRef("exhibit_id")).exclude(
        source_version__in=catalog.versions)
    return ChatExhibitSource.objects.filter(
        ~Exists(missing), source_version__in=catalog.versions, exhibit__version__in=catalog.versions,
    ).select_related("source_version__evidence_item", "exhibit__evidence_item")


def copies(catalog, item, version=None, generation=None):
    rows = sections(catalog).filter(exhibit__proceeding=catalog.case, source_version__evidence_item=item)
    if version is not None:
        rows = rows.filter(source_version__number=version, generation=generation)
    flags = scope.flags_for_items(catalog.case, [r.exhibit.evidence_item for r in rows])
    grouped = {}
    for row in rows:
        copy = row.exhibit.evidence_item
        if not flags.get(copy.pk):
            entry = grouped.setdefault(copy.pk, {"label": copy.label, "title": row.exhibit.title, "ranges": []})
            entry["ranges"].append([row.from_seq, row.to_seq])
    return list(grouped.values())


def private_bookmarks(catalog, **filters):
    return ChatReviewBookmark.objects.filter(
        review__owner=catalog.user, review__proceeding=catalog.case, version__in=catalog.versions, **filters,
    ).select_related("review", "version__evidence_item").defer("review__original")


def selected_senders(bookmark):
    rows = people.sender_rows(bookmark.review.rows)
    ranges = bookmark.ranges or [[bookmark.first_seq, bookmark.first_seq]]
    return {r.get("sender_seq") for a, b in ranges for r in rows[a - 1:b]}


def sender_copies(catalog, party):
    for entry in private_bookmarks(catalog, review__people__party=party).prefetch_related("review__people"):
        if any(p.party_id == party.pk and p.sender_seq in selected_senders(entry) for p in entry.review.people.all()):
            yield entry.version.evidence_item_id


def printed_senders(catalog, rows):
    """Resolve the actual authors of the printed messages in a single range join."""
    authors = rows.filter(
        source_version__extraction_runs__generation=F("generation"),
        source_version__extraction_runs__chat_messages__seq__gte=F("from_seq"),
        source_version__extraction_runs__chat_messages__seq__lte=F("to_seq"),
    ).order_by().values_list(
        "exhibit__evidence_item_id", "source_version__chat_source__id",
        "source_version__extraction_runs__chat_messages__sender",
        "source_version__extraction_runs__chat_messages__phone",
    ).distinct()
    source_ids = {source_id for _, source_id, _, _ in authors if source_id}
    if not source_ids:
        return
    mapped = people.parties_for(source_ids, visible.source_ids(catalog.case), proceeding=catalog.case)
    for item_id, source_id, sender, phone in authors:
        parties = mapped.get(source_id, {})
        hit = parties.get((sender, phone)) or parties.get((sender, ""))
        if hit and hit["party"]:
            yield item_id, hit["party"]


def source_links(catalog, item, person_ids):
    code = catalog.case.code
    for b in private_bookmarks(catalog, version__evidence_item=item):
        yield {"group": "Chats", "title": b.review.name, "reference": f"Private import · message {b.first_seq}",
               "url": f"/c/{code}/chats?review={b.review_id}&msg={b.first_seq}"}
        person_ids.update(b.review.people.filter(sender_seq__in=selected_senders(b)).values_list("party_id", flat=True))

    runs = defaultdict(list)
    rows = sections(catalog).filter(exhibit__evidence_item=item)
    for row in rows:
        runs[row.source_version_id].append(row)
    sources = ChatSource.objects.filter(version__in=catalog.versions).filter(
        version_id__in=runs or catalog.versions.filter(evidence_item=item).values("pk"),
    ).select_related("version__evidence_item")
    sources = [s for s in sources if catalog.allowed("chat", s.version.evidence_item)]
    if not sources:
        return
    if runs:
        allowed = [s.version_id for s in sources]
        person_ids.update(pk for _, pk in printed_senders(catalog, rows.filter(source_version_id__in=allowed)))
        mapped = {}
    else:
        mapped = people.parties_for([s.pk for s in sources], visible.source_ids(catalog.case), proceeding=catalog.case)
    for source in sources:
        origin = source.version.evidence_item
        url = f"/c/{code}/chats/{quote(origin.label, safe='')}?v={source.version.number}"
        name = source.title or origin.title
        if not runs:
            person_ids.update(p["party"] for p in mapped[source.pk].values())
            yield {"group": "Chats", "title": name, "reference": origin.label, "url": url}
        for row in runs.get(source.version_id, ()):
            yield {"group": "Chats", "title": name, "reference": span(row),
                   "url": f"{url}&msg={row.from_seq}&gen={row.generation}"}

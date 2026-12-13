"""Find name and date candidates in one batch of a pinned reading (M3, dictionary only).

Text is matched as stored, at exact code-point offsets into ``SourceBlock.text``; search text is never used. Every row
is a candidate for a reviewer: nothing here creates, links or merges a person or writes any other case record.
Written names stay in these local rows and never reach activity entries, job reasons, URLs or logs.
"""

import hashlib
import json

from django.db.models import Count, F, Q

from caseorg_core.ai.services.mention_candidates import ENGINE, scan
from caseorg_core.cases import name_rejections
from caseorg_core.sync.identity import uuid_for

from ..mention_models import MentionRow

RULE = "mentions-dictionary-v1"
# Chat has its own mention review. Spreadsheets hold rows, not prose.
KINDS = ("pdf", "docx", "html", "markdown", "email")
PAGES, SECTIONS = 20, 200  # blocks per batch
SEGMENTS = ("header", "body", "quote", "signature")  # email parts, shown in words; never a sender or recipient
WRITTEN = MentionRow._meta.get_field("written").max_length


def names_digest(terms) -> str:
    """Changes when the case's approved names change. Holds no names."""
    pairs = sorted([int(t.party_id), t.value] for t in terms)
    return hashlib.sha256(json.dumps(pairs, ensure_ascii=False).encode()).hexdigest()


def frozen(proceeding):
    """The approved names one scan uses for its whole run, and their digest. Rejections are read per batch."""
    terms = name_rejections.dictionary(proceeding).terms
    return {"terms": [[t.party_id, t.value] for t in terms]}, {"names": names_digest(terms)}


def _pages(item) -> bool:
    """Read the pages where a reading has them: anchors cite pages, and sections repeat their text (DOCX, email)."""
    if "read" not in item.mapping:
        pages = item.run.blocks.filter(page__isnull=False).exists()
        item.mapping = {**item.mapping, "read": "pages" if pages else "sections"}
    return item.mapping["read"] == "pages"


def blocks(item):
    query = item.run.blocks.all()
    return query.filter(page__isnull=False) if _pages(item) else query.filter(page__isnull=True)


def size(item) -> int:
    return PAGES if _pages(item) else SECTIONS


def _locator(block):
    if block.page is not None:
        return f"page:{block.page}"
    return f"key:{block.block_key}" if block.block_key else None


def mention_keys(reading, source_hash, locator, kind, start, end, written, text):
    """Identify one occurrence in this reading, and the same text at the same place in another reading."""
    spot = [locator, kind, start, end, written]
    fingerprint = hashlib.sha256(json.dumps([str(reading), *spot, ENGINE], ensure_ascii=False).encode()).hexdigest()
    block = hashlib.sha256(text.encode()).hexdigest()
    source_key = hashlib.sha256(json.dumps([source_hash, *spot, block], ensure_ascii=False).encode()).hexdigest()
    return fingerprint, source_key


def _segment(block) -> str:
    segment = block.geometry.get("segment", "") if isinstance(block.geometry, dict) else ""
    return segment if segment in SEGMENTS else ""


def rows_for(item, batch):
    """MentionRows for one batch and the item's updated mapping. Unread text gets one row saying why."""
    reading = uuid_for(item.run)
    if not reading:
        raise ValueError("Missing reading identity")
    mapping = dict(item.mapping)
    index = name_rejections.frozen_index(item.job.proceeding, mapping.get("terms", ()))
    unread = dict(mapping.get("unread", {}))
    rows = []

    def add(block, locator, kind, start=0, end=0, written="", **fields):
        fingerprint, source_key = mention_keys(reading, item.source_hash, locator, kind, start, end, written,
                                               block.text)
        rows.append(MentionRow(item=item, block=block, locator=locator, kind=kind, start=start, end=end,
                               written=written, segment=_segment(block), fingerprint=fingerprint,
                               source_key=source_key, **fields))

    for block in batch:
        locator = _locator(block)
        found = scan(block.text, index) if locator else None
        reason = "no_locator" if locator is None else found.refused
        if reason:
            # The order is unique in the reading. It identifies the row but cannot anchor a quote.
            add(block, f"order:{block.order}", MentionRow.Kind.UNREAD, reason=reason)
            unread[reason] = unread.get(reason, 0) + 1
            continue
        for m in found.mentions:
            if len(m.written) > WRITTEN or block.text[m.start:m.end] != m.written:
                unread["long_match"] = unread.get("long_match", 0) + 1
                continue
            add(block, locator, m.kind, m.start, m.end, m.written, term=m.term, candidates=list(m.candidates),
                readings=list(m.readings), precision=m.precision)
    if unread:
        mapping["unread"] = unread
    return rows, mapping


def progress(items):
    """Per completed scan: names and dates found, and blocks left unread. One query for the whole job."""
    done = [i.pk for i in items if i.operation == "mentions" and i.state == "completed"]
    if not done:
        return {}
    out = {pk: {"total": 0, "reviewed": 0, "names": 0, "dates": 0, "unread": 0} for pk in done}
    counts = MentionRow.objects.filter(item_id__in=done, block__run_id=F("item__run_id")).values("item_id").annotate(
        names=Count("pk", filter=Q(kind=MentionRow.Kind.NAME)), dates=Count("pk", filter=Q(kind=MentionRow.Kind.DATE)),
        unread=Count("pk", filter=Q(kind=MentionRow.Kind.UNREAD)),
    )
    for row in counts:
        out[row["item_id"]] = {"total": row["names"] + row["dates"], "reviewed": 0, "names": row["names"],
                               "dates": row["dates"], "unread": row["unread"]}
    return out

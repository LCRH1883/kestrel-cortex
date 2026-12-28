"""Fixes a person chooses in the citation check: put the source's words back, change the page, name a source.

The place is found by checking the saved draft again, for this person, now: the browser only says which row and which
fix. A fix is a new revision. In a Word draft it is a tracked change by "Quotation check", which the person accepts or
rejects in Word; earlier revisions and their frozen PDFs are not touched. ``Refused`` says in plain words why nothing
was changed (409 when the draft moved on since the row was shown).

Naming a source also links it, so its limits on sharing travel with the draft from then on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.db import transaction
from django.http import Http404
from django.utils import timezone

from caseorg_core.citations.models import Anchor
from caseorg_core.citations.quote_compare import compare, read
from caseorg_core.citations.quote_repair import end_of, escape_markdown, restore
from caseorg_core.documents import scope
from caseorg_core.review import policy as review_policy

from . import citation_check, cited_text, services, tracked_edits, wordfile
from .citation_rows import SET_SOURCE, USE_PAGE, USE_SOURCE_WORDS, Row
from .models import DocumentSourceLink, WorkingDocument, WorkingRevision

ACTIONS = (USE_SOURCE_WORDS, USE_PAGE, SET_SOURCE)
MOVED = "The draft changed since it was checked. Look at the list again."
NOT_OPEN = "That source does not open from this case."
BY_HAND = "The app cannot make this change safely here. Change it in the draft yourself."
_MARKER = re.compile(r"\\?\[\s*source needed\s*\\?\]", re.IGNORECASE)
_UNIT = re.compile(r"\b(pp|pages|page|pg|p)(\.?\s*)$", re.IGNORECASE)
_PAGE_IN_ADDRESS = re.compile(r"([?&]page=)\d+")
_ONE, _MANY = {"pp": "p", "pages": "page"}, {"p": "pp", "pg": "pp", "page": "pages"}


class Refused(Exception):
    def __init__(self, detail: str, status: int = 422):
        super().__init__(detail)
        self.status = status


@dataclass
class Change:
    paragraph: int
    text: str  # the paragraph as it should read; in a Markdown draft, its Markdown
    note: str  # the comment on the tracked change
    links: list[dict] = field(default_factory=list)


def fix(user, proceeding, doc: WorkingDocument, *, revision: int, key: str, action: str, idempotency_key: str,
        source: dict | None = None) -> services.SaveResult:
    done = doc.revisions.filter(idempotency_key=idempotency_key).first()
    if done is not None:
        return services.SaveResult(done, False, True, doc.head)
    if doc.archived_at is not None:
        raise Refused("This draft is archived. Restore it first.", 409)
    if doc.head.number != revision:
        raise Refused(MOVED, 409)
    check = citation_check.judged(user, proceeding, doc.head)
    if check is None:
        raise Refused("This draft is read-only while a source is not permitted here.", 403)
    row = next((r for r in check.rows if r.key == key), None)
    if row is None or action not in check._fixes(row):
        raise Refused(MOVED, 409)
    make = {USE_SOURCE_WORDS: _source_words, USE_PAGE: _page, SET_SOURCE: _source}[action]
    change = make(user, proceeding, check, row, source or {})
    if action == SET_SOURCE:
        change.links = [spec for spec in change.links if not _is_linked(doc.head, spec)]
    return _save(user, doc, revision, check, change, idempotency_key,
                 quoted=_wanted(row) if action == USE_SOURCE_WORDS else None)


# ------------------------------------------------------------------ the three fixes


def _source_words(user, proceeding, check, row: Row, _) -> Change:
    item, version = row.more.get("item"), row.more.get("version")
    if version is not None:
        _may_open(user, proceeding, scope.all_visible_versions(proceeding).filter(pk=version.id).first())
    quote = row.more["quote"]
    text = _paragraph(check, quote.paragraph)
    new = restore(text, "\n".join(quote.parts), row.more["source_words"], markdown=not check.word, block=quote.block)
    if new is None or new == text:
        raise Refused(BY_HAND)
    return Change(quote.paragraph, new, f"The words of {item.label if item else row.more.get('text', 'the source')}.")


def _page(user, proceeding, check, row: Row, _) -> Change:
    mention, first = row.more["mention"], row.more["found_page"]
    last = row.more.get("found_last") or first
    text = _paragraph(check, mention.paragraph)
    if mention.link:
        a, b = mention.link.start, mention.link.end
        base = check.draft.paragraphs[mention.paragraph].span[0]
        a, b = a - base, b - base
        cut = text.find("](", a, b)
        if cut < 0:
            raise Refused(BY_HAND)
        after = text[b:]
        words, address = _with_page(text[a:cut], first, last), _address(text[cut:b], first)
        if words is None and address == text[cut:b]:  # the page is written after the link
            size = len(mention.text) - len(mention.link.text)
            tail = _with_page(mention.link.text + after[:size], first, last)
            if tail is None or not after[:size]:
                raise Refused(BY_HAND)
            after = tail[len(mention.link.text):] + after[size:]
        new = text[:a] + (words or text[a:cut]) + address + after
    else:
        at = _nth(text, mention.text, check, mention)
        words = _with_page(mention.text, first, last)
        if at is None or words is None:
            raise Refused(BY_HAND)
        new = text[:at] + words + text[at + len(mention.text):]
    return Change(mention.paragraph, new, f"The quoted words are on {services.page_label(first, last)}.")


def _source(user, proceeding, check, row: Row, source: dict) -> Change:
    version, anchor, page, last = _chosen(user, proceeding, source)
    item = version.evidence_item
    newest = scope.visible_versions(proceeding, item).order_by("-number").values_list("number", flat=True).first()
    words = item.label + (f" v{version.number}" if version.number != newest else "")
    if page:
        words += f" p. {page}" if last == page else f" pp. {page}–{last}"
    said = words
    if not check.word:
        url = services.reader_url(proceeding.code, item.label, version.number, page, anchor.id if anchor else None)
        words = f"[{escape_markdown(words)}]({url})"
    marker, quote = row.more.get("mention"), row.more.get("quote")
    paragraph = marker.paragraph if marker else quote.last
    text = _paragraph(check, paragraph)
    if marker:
        spots = list(_MARKER.finditer(text))
        same = [m for m in check.draft.mentions if m.kind == cited_text.MARKER and m.paragraph == paragraph]
        if len(spots) != len(same):
            raise Refused(BY_HAND)
        spot = spots[same.index(marker)]
        inside = text[:spot.start()].rstrip().endswith("(") and text[spot.end():].lstrip().startswith(")")
        new = text[:spot.start()] + (words if inside else f"({words})") + text[spot.end():]
    elif quote.block:
        body = text.rstrip()
        new = f"{body} ({words}){text[len(body):]}"
    else:
        at = end_of(text, quote.parts[-1])
        if at is None:
            raise Refused(BY_HAND)
        new = f"{text[:at]} ({words}){text[at:]}"
    return Change(paragraph, new, f"Source chosen: {said}.", [_link(version, anchor, page, last, quote)])


# ------------------------------------------------------------------ the chosen source


def _may_open(user, proceeding, version) -> None:
    if version is None or not review_policy.decide(
            user, proceeding, version=version, destination=review_policy.UI).allowed:
        raise Refused(NOT_OPEN, 404)


def _chosen(user, proceeding, source: dict):
    """(version, passage or None, first page, last page). Unknown and not allowed here give the same answer."""
    if source.get("anchor_id"):
        anchor = Anchor.objects.select_related("version__evidence_item", "run").filter(pk=source["anchor_id"]).first()
        if anchor is None or not scope.all_visible_versions(proceeding).filter(pk=anchor.version_id).exists():
            raise Refused(NOT_OPEN, 404)
        _may_open(user, proceeding, anchor.version)
        return anchor.version, anchor, anchor.page_start, anchor.page_end or anchor.page_start
    try:
        version = scope.version_or_404(proceeding, str(source.get("label") or ""), int(source.get("version") or 0))
    except Http404:
        raise Refused(NOT_OPEN, 404) from None
    _may_open(user, proceeding, version)
    page = source.get("page")
    run = services.newest_ready_run(version)
    if page and run and run.page_count and page > run.page_count:
        raise Refused(f"{version.evidence_item.label} has {run.page_count} page{'' if run.page_count == 1 else 's'}.", 400)
    return version, None, page, page


def _link(version, anchor, page, last, quote) -> dict:
    """The record of the source. The quoted words are kept with it when they are the source's, so that they can be
    withheld if the source is no longer permitted; a source that is only named has no words."""
    run = anchor.run if anchor else services.newest_ready_run(version)
    words, origin = "", anchor.origin if anchor else ""
    if run and quote:
        blocks = run.blocks.order_by("order")
        if page:
            blocks = blocks.filter(page__range=(page, last))
        found = list(blocks.values_list("origin", "text")[:500])
        same = compare(quote.words, read([text for _, text in found]))
        words = same.source_words
        origin = origin or ("ocr" if any(o == "ocr" for o, _ in found) else "embedded")
    return {"version": version, "anchor": anchor, "run": run, "page_start": page, "page_end": last, "origin": origin,
            "section_ref": "", "original_quote": words}


def _is_linked(head: WorkingRevision, spec: dict) -> bool:
    same = DocumentSourceLink.objects.filter(revision=head, version=spec["version"], anchor=spec["anchor"])
    if spec["original_quote"]:
        return same.filter(original_quote=spec["original_quote"]).exists()
    return same.exists()


# ------------------------------------------------------------------ words in the draft


def _paragraph(check, n: int) -> str:
    p = check.draft.paragraphs[n]
    return check.draft.raw[p.span[0]:p.span[1]] if p.span else p.text


def _nth(text: str, words: str, check, mention) -> int | None:
    """Where this mention stands in its paragraph, when the same words stand there more than once."""
    shown = check.draft.paragraphs[mention.paragraph].text
    if text.count(words) != shown.count(words):
        return None
    at = -1
    for _ in range(shown.count(words, 0, mention.start) + 1):
        at = text.find(words, at + 1)
    return at if at >= 0 else None


def _address(link: str, page: int) -> str:
    """The address of a link opened at another page; a passage it opened is on the page before."""
    return re.sub(r"[?&]anchor=\d+", "", _PAGE_IN_ADDRESS.sub(rf"\g<1>{page}", link))


def _with_page(words: str, first: int, last: int) -> str | None:
    """``EV-0042 v1, PDF p. 1`` with the page changed; None when it names no page."""
    label = cited_text._LABEL.search(words)
    place = cited_text._PLACE.match(words, label.end()) if label else None
    if place is None or not place["pages"]:
        return None
    a, b = place.span("pages")
    unit = _UNIT.search(words[:a])
    if unit is None:
        return None
    named = (_ONE if first == last else _MANY).get(unit[1].casefold(), unit[1])
    number = str(first) if first == last else f"{first}–{last}"
    return words[:unit.start(1)] + named + unit[2] + number + words[b:]


# ------------------------------------------------------------------ saving


def _wanted(row: Row):
    return row.more["quote"], read(row.more["source_words"])


def _save(user, doc, revision: int, check, change: Change, idempotency_key: str, quoted) -> services.SaveResult:
    head = doc.head
    if check.word:
        old = _paragraph(check, change.paragraph)
        # The spaces at either end stay out of it: they may belong to a tab or a footnote mark.
        result = tracked_edits.apply(head.blob.path.read_bytes(), [
            tracked_edits.Edit(old.strip(), change.text.strip(), change.note)], timezone.now(),
            author=tracked_edits.QUOTATION_CHECK)
        if not result.applied:
            why = result.skipped[0]["why"]
            raise Refused(why if why in (tracked_edits.NOT_UNIQUE, tracked_edits.NOT_PLAIN, tracked_edits.IN_NOTE)
                          else BY_HAND)
        try:
            wordfile.validate(result.data)
        except wordfile.InvalidDocx as exc:
            raise Refused(f"The change could not be written into the Word file: {exc}") from exc
        after = cited_text.from_word(result.data)
    else:
        a, b = check.draft.paragraphs[change.paragraph].span
        text = check.draft.raw[:a] + change.text + check.draft.raw[b:]
        after = cited_text.from_markdown(text)
    if quoted is not None:
        quote, words = quoted
        i = next(i for i, q in enumerate(check.draft.quotations) if q is quote)
        if i >= len(after.quotations) or not compare(after.quotations[i].words, words).matched:
            raise Refused(BY_HAND)
    with transaction.atomic():
        now = WorkingDocument.objects.select_for_update().get(pk=doc.pk)
        if now.head.number != revision:
            raise Refused(MOVED, 409)
        common = {"document_id": doc.id, "user": user, "parent_number": revision, "idempotency_key": idempotency_key,
                  "new_links": change.links}
        return services.save_docx(data=result.data, **common) if check.word else services.save_content(
            content=text, **common)

"""The readable text of chosen items, in reading order, for one AI destination.

Used when AI is asked about particular items (a question about the selection, a summary, Find deadlines): it reads
those items' text from the start rather than only the passages a search ranks highest. Every block goes through the
same checks as AI retrieval: the item's newest visible version, ``review.policy`` for the destination (privileged,
sealed and restricted items are left out of hosted AI), blocks held back by a message mark, and a final recheck
(``scope.filter_ranked_passages``) because a grant or a reading can change while the text is gathered.

Each item is read once: its sections (paragraphs, an email's header, body and quoted text, chat messages) when it has
them, otherwise its pages, never both (a Word file or an email also has the pages of its fixed PDF). A block longer
than a passage is sent as several passages, each a whole slice of the block (``offset`` says where it starts), so
nothing in the middle of a page is silently dropped. ``gather`` says which items were read only in part and which
were not read at all, so callers never claim to have read everything when they did not.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db.models import F

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run_ids
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.documents import scope as doc_scope
from caseorg_core.review import policy

from . import scope as ai_scope

PASSAGE_CHARS = 1200  # the passage shape AI retrieval uses (``embeddings._score_passages``)


@dataclass
class Gathered:
    passages: list[dict] = field(default_factory=list)
    partly_read: list[str] = field(default_factory=list)  # labels cut short by the budget
    not_read: list[str] = field(default_factory=list)  # permitted labels the budget never reached

    @property
    def complete(self) -> bool:
        return not self.partly_read and not self.not_read


def pieces(text: str) -> list[tuple[int, str]]:
    """``text`` as (offset, slice) passages of at most PASSAGE_CHARS, cut after a line break or space when one is in
    the second half of the slice. Slices are exact: ``text[offset:offset + len(slice)] == slice``."""
    out: list[tuple[int, str]] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + PASSAGE_CHARS)
        if end < len(text):
            floor = start + PASSAGE_CHARS // 2
            cut = max(text.rfind("\n", floor, end), text.rfind(" ", floor, end))
            if cut >= floor:
                end = cut + 1
        if text[start:end].strip():
            out.append((start, text[start:end]))
        start = end
    return out


def _blocks(run, held, subject_only=False):
    """The blocks to read for one run, in reading order: sections when there are any, otherwise pages."""
    blocks = run.blocks.exclude(pk__in=held).exclude(text="")
    sections = blocks.filter(page__isnull=True)
    chosen = sections if sections.exists() else blocks.filter(page__isnull=False)
    if subject_only:
        chosen = chosen.annotate(segment=F("geometry__segment"))
    return chosen.order_by("order", "pk").only("id", "text", "page", "page_hint", "order").iterator()


def gather(
    user,
    proceeding: Proceeding,
    labels: list[str],
    destination: str,
    *,
    max_passages: int = 40,
    max_chars: int = 24000,
    max_item_chars: int | None = None,
    version_ids: dict[str, int] | None = None,
    privilege_override=None,
    subject_only_headers: bool = False,
) -> Gathered:
    """Permitted text of ``labels`` in label then reading order, within the budget. ``max_item_chars`` caps one
    item's share, so a long attachment cannot crowd out the items after it."""
    newest: dict[str, object] = {}
    for version in doc_scope.all_visible_versions(proceeding).filter(
        evidence_item__label__in=labels,
    ).select_related("evidence_item").order_by("number"):
        label = version.evidence_item.label
        if version_ids is None or version_ids.get(label, version.pk) == version.pk:
            newest[label] = version
    out = Gathered()
    hits: list[dict] = []
    used = 0
    full = False
    allowed = policy.readable_versions(
        user, proceeding, doc_scope.all_visible_versions(proceeding).filter(pk__in=[v.pk for v in newest.values()]),
        destination,
    )
    ready = current_run_ids(allowed.values_list("pk", flat=True))
    runs = ExtractionRun.objects.in_bulk(ready.values())
    excluded = ai_scope.out_of_case_scope_query(proceeding)
    for label in dict.fromkeys(labels):
        version = newest.get(label)
        if version is None:
            continue
        run = runs.get(ready.get(version.pk))
        if not run:
            continue
        if full:
            out.not_read.append(label)
            continue
        item_used = 0
        started = False
        cut = False
        held = policy.blocked_blocks(version, run, destination)
        if excluded is not None and version.kind == version.Kind.CHAT:
            held.update(excluded.filter(run=run).values_list("block_id", flat=True))
        for block in _blocks(run, held, subject_only_headers):
            text = block.text or ""
            start = 0
            if subject_only_headers and block.segment == "header":
                # Keep the subject, never the routing fields or the Date header as a candidate.
                before, marker, text = text.partition("\nSubject: ")
                if not marker:
                    continue
                start = len(before) + len(marker)
            for offset, quote in pieces(text):
                offset += start
                remaining = max_chars - used
                if max_item_chars is not None:
                    remaining = min(remaining, max_item_chars - item_used)
                if len(hits) >= max_passages or remaining <= 0:
                    full = len(hits) >= max_passages or used >= max_chars
                    cut = True
                    break
                if len(quote) > remaining:
                    quote = quote[:remaining]
                    full = used + remaining >= max_chars
                    cut = True
                    if not quote.strip():
                        break
                used += len(quote)
                item_used += len(quote)
                started = True
                hits.append({
                    "passage_id": f"block:{block.id}" + (f"@{offset}" if offset else ""), "kind": "evidence_passage",
                    "block_id": block.id, "offset": offset, "anchor_id": None, "snippet_id": None, "label": label,
                    "title": version.evidence_item.title, "version": version.number,
                    "page": block.page or block.page_hint or 1, "quote": quote, "explanation": "",
                })
                if cut:
                    break
            if cut:
                break
        if cut:
            (out.partly_read if started else out.not_read).append(label)
    out.passages = ai_scope.filter_ranked_passages(
        user, proceeding, hits, destination, privilege_override=privilege_override,
    )
    return out


def ordered_passages(
    user,
    proceeding: Proceeding,
    labels: list[str],
    destination: str,
    *,
    max_passages: int = 40,
    max_chars: int = 24000,
    privilege_override=None,
) -> tuple[list[dict], bool]:
    """Permitted text of ``labels`` in label then reading order, and whether all of it fitted the budget."""
    found = gather(
        user, proceeding, labels, destination,
        max_passages=max_passages, max_chars=max_chars, privilege_override=privilege_override,
    )
    return found.passages, found.complete

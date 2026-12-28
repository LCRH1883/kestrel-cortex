"""The words to show beside the quotes of a response: a transcript's lines without the file's line numbers.

For rows whose ``quote`` may be only a part of a passage, or has no passage of its own: what an AI cited, or a search
found. Call it where an answer for a screen is put together, never earlier. A stored citation, a fingerprint, a check
and anything sent to an AI model or an agent keep ``quote`` alone, exactly as stored. The rows must have been through
documents.scope and review.policy already; nothing is looked up for a row that is not there.
"""

from __future__ import annotations

from types import SimpleNamespace

from django.db.models import Q

from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import TEXT_KINDS
from caseorg_core.documents import scope
from caseorg_core.extraction.models import SourceBlock

from .models import Transcript
from .places import places_for


def fill(proceeding, lists) -> None:
    """``lists``: (holder, key) pairs, ``holder[key]`` being a list of rows with a ``quote`` and an ``anchor_id``, or a
    ``label``, ``version`` and ``page``. Each list is replaced by copies of its rows, with ``words`` where there are any:
    the rows themselves may belong to a saved record. A list inside a row of another list goes first. A fixed number of
    queries however many rows there are."""
    lists = [(holder, key) for holder, key in lists if holder.get(key)]
    rows = [row for holder, key in lists for row in holder[key]]
    words = iter(_words(proceeding, rows))
    for holder, key in lists:
        holder[key] = [{**row, "words": text} if (text := next(words)) else row for row in holder[key]]


def cited(proceeding, payloads: list[dict]) -> list[dict]:
    """The same payloads, with ``words`` beside the quotes of their ``citations``."""
    fill(proceeding, [(payload, "citations") for payload in payloads])
    return payloads


def _words(proceeding, rows) -> list[str]:
    parts = {**_in_passages(rows), **_on_pages(proceeding, rows)}
    places = places_for([SimpleNamespace(id=at, kind=Anchor.Kind.TEXT, **part) for at, part in parts.items()])
    return [places[at].words if at in places else "" for at in range(len(rows))]


def _in_passages(rows) -> dict[int, dict]:
    ids = {row["anchor_id"] for row in rows if row.get("quote") and row.get("anchor_id")}
    anchors = Anchor.objects.filter(pk__in=ids, kind=Anchor.Kind.TEXT, version__kind__in=TEXT_KINDS).in_bulk() if ids else {}
    out = {}
    for at, row in enumerate(rows):
        anchor = anchors.get(row.get("anchor_id"))
        if anchor and row.get("quote") and (segments := _part(anchor, row["quote"])):
            out[at] = {"run_id": anchor.run_id, "version_id": anchor.version_id, "segments": segments}
    return out


def _part(anchor: Anchor, quote: str) -> list[dict]:
    """The segments of the passage that ``quote`` covers; none when it is not a part of the passage as stored."""
    segments = anchor.segments or []
    start = anchor.quote.find(quote)
    if start < 0 or sum(s["end"] - s["start"] + 1 for s in segments) - 1 != len(anchor.quote):
        return []
    end, offset, out = start + len(quote), 0, []
    for s in segments:  # joined with a line break (citations.services.create_text_anchor)
        length = s["end"] - s["start"]
        first, last = max(start - offset, 0), min(end - offset, length)
        if first < last:
            out.append({"block_id": s["block_id"], "start": s["start"] + first, "end": s["start"] + last})
        offset += length + 1
    return out


def _on_pages(proceeding, rows) -> dict[int, dict]:
    wanted = {at: (row["label"], row["version"], row["page"]) for at, row in enumerate(rows)
              if row.get("quote") and not row.get("anchor_id") and row.get("label") and row.get("version") and row.get("page")}
    if not wanted:
        return {}
    named: dict[tuple, set] = {}
    versions = scope.all_visible_versions(proceeding).filter(
        kind__in=TEXT_KINDS, evidence_item__label__in={label for label, _, _ in wanted.values()})
    for pk, label, number in versions.values_list("pk", "evidence_item__label", "number"):
        named.setdefault((label, number), set()).add(pk)
    known = {name: pks.pop() for name, pks in named.items() if len(pks) == 1}
    runs = dict(Transcript.objects.filter(version_id__in=known.values(), run__isnull=False).order_by("id")
                .values_list("version_id", "run_id")) if known else {}
    if not runs:
        return {}
    pages = {page for _, _, page in wanted.values()}
    blocks: dict[tuple, list] = {}
    for pk, run_id, page, hint, text in SourceBlock.objects.filter(
            Q(page__in=pages) | Q(page__isnull=True, page_hint__in=pages), run_id__in=runs.values(),
            ).order_by("order").values_list("pk", "run_id", "page", "page_hint", "text"):
        blocks.setdefault((run_id, page or hint), []).append((pk, text))
    out = {}
    for at, (label, number, page) in wanted.items():
        version_id = known.get((label, number))
        run_id = runs.get(version_id)
        for pk, text in blocks.get((run_id, page), ()):
            if (start := text.find(rows[at]["quote"])) >= 0:
                out[at] = {"run_id": run_id, "version_id": version_id, "segments": [
                    {"block_id": pk, "start": start, "end": start + len(rows[at]["quote"])}]}
                break
    return out

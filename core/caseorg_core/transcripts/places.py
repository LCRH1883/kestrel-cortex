"""From a passage back to the transcript lines it covers: "TR-0002 14:3–14:9".

Only for plain-text transcripts, whose text pages are not PDF pages. A PDF read as a transcript keeps its PDF page, where
its passages open. A transcript is on the same version as its passages, so whoever may read the passage may see its
label: callers resolve the anchor through documents.scope and review.policy first, as for any passage.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import quote

from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import TEXT_KINDS

from . import parser
from .models import Transcript, TranscriptLine

_KEPT = "_transcript_place"  # what prime() found, kept on the anchor instance


@dataclass(frozen=True)
class Place:
    transcript_id: int
    label: str
    first: tuple[int, int]
    last: tuple[int, int]
    # A printed line each, without the file's line numbers. The saved passage keeps the text of the file as it is.
    words: str

    def locator(self, anchor: Anchor) -> dict:
        return {"kind": "transcript", "transcript_id": self.transcript_id, "label": self.label,
                "range": parser.range_label(self.first, self.last), "page": anchor.page_start,
                "page_end": anchor.page_end}


def places_for(anchors) -> dict[int, Place]:
    """{anchor id: place} for passages on a transcript's text. Two queries however many passages there are."""
    anchors = [a for a in anchors if a.run_id and a.kind == Anchor.Kind.TEXT]
    transcripts = {}
    if anchors:
        rows = Transcript.objects.filter(run_id__in={a.run_id for a in anchors}).order_by("id")
        for t in rows.only("id", "label", "run_id", "version_id"):
            transcripts[(t.run_id, t.version_id)] = t  # read twice: the newest
    if not transcripts:
        return {}
    blocks = {s.get("block_id") for a in anchors for s in a.segments or []} - {None}
    lines = defaultdict(list)
    for transcript_id, block_id, *line in TranscriptLine.objects.filter(
            transcript__in=list(transcripts.values()), block_id__in=blocks).order_by("seq").values_list(
            "transcript_id", "block_id", "page", "line", "start", "end", "text"):
        lines[(transcript_id, block_id)].append(line)
    out = {}
    for a in anchors:
        t = transcripts.get((a.run_id, a.version_id))
        if t is None:
            continue
        hit = [((page, line), text[max(0, s["start"] - start):s["end"] - start].strip())
               for s in a.segments or [] for page, line, start, end, text in lines[(t.id, s.get("block_id"))]
               if start < (s.get("end") or 0) and end > (s.get("start") or 0)]
        if hit:
            out[a.id] = Place(t.id, t.label, min(at for at, _ in hit), max(at for at, _ in hit),
                              "\n".join(words for _, words in hit if words))
    return out


def search_places(code: str, results: list[dict], runs: set[int]) -> None:
    """Give search hits on a transcript's text (``runs``: readings of text files) its page:line, and a link to those
    lines: the file has no pages to open. Two queries however many hits there are."""
    hits = [r for r in results if r["kind"] == "evidence_passage" and r["locator"].get("run_id") in runs]
    if not hits:
        return
    transcripts = {t.run_id: t for t in Transcript.objects.filter(run_id__in={r["locator"]["run_id"] for r in hits})
                   .order_by("id").only("id", "label", "run_id")}
    if not transcripts:
        return
    lines = defaultdict(list)
    for transcript_id, block_id, *line in TranscriptLine.objects.filter(
            transcript__in=list(transcripts.values()), block_id__in={r["locator"]["block_id"] for r in hits},
            ).order_by("seq").values_list("transcript_id", "block_id", "page", "line", "start", "end", "text"):
        lines[(transcript_id, block_id)].append(line)
    for r in hits:
        t = transcripts.get(r["locator"]["run_id"])
        on_page = lines[(t.id, r["locator"]["block_id"])] if t else []
        if not on_page:
            continue
        first, last = _hit_lines(r, on_page)
        where = parser.range_label(first, last)
        r["locator"] = {**r["locator"], "kind": "transcript", "transcript_id": t.id, "label": f"{t.label} {where}"}
        r["url"] = f"/c/{code}/transcripts?t={t.id}&at={quote(where, safe=':')}"


def _hit_lines(result: dict, on_page: list) -> tuple[tuple[int, int], tuple[int, int]]:
    """The lines the found words are on; a hit without exact places gets the line with most of its words."""
    start, end = result["locator"].get("start"), result["locator"].get("end")
    if start is not None:
        hit = [(page, line) for page, line, a, b, _ in on_page if a < end and b > start]
        if hit:
            return hit[0], hit[-1]
    words = {result["excerpt"][a:b].casefold() for a, b in result.get("highlights") or []}
    best = max(on_page, key=lambda ln: sum(w in ln[4].casefold() for w in words))  # the first of equals
    return (best[0], best[1]), (best[0], best[1])


def prime(anchors) -> None:
    """Before naming the passages of a list: look their places up together, so no row asks again."""
    wanted = [a for a in anchors if a is not None and a.page_start is not None and a.version.kind in TEXT_KINDS]
    if not wanted:
        return
    found = places_for(wanted)
    for a in wanted:
        setattr(a, _KEPT, found.get(a.id))


def words_of(anchors) -> dict[int, str]:
    """{anchor id: its words} for passages on a transcript's text (see ``Place.words``), looked up together."""
    prime(anchors)
    return {a.id: place.words for a in anchors if (place := getattr(a, _KEPT, None))}


def place_of(anchor: Anchor) -> Place | None:
    if not hasattr(anchor, _KEPT):
        prime([anchor])
    return getattr(anchor, _KEPT, None)


def words_field(anchor: Anchor) -> dict:
    """Beside a ``quote`` that a list or a map shows: the words to show instead of it, for a transcript's lines only."""
    place = place_of(anchor)
    return {"words": place.words} if place and place.words else {}


def shown(anchor: Anchor) -> str:
    """The words of a passage for people to know it by. Never use them as its quotation: that is ``anchor.quote``."""
    return words_field(anchor).get("words") or anchor.quote or anchor.description

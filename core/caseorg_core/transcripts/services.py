"""Reading an evidence file as a transcript, and citing ranges of its lines.

- ``check`` runs the parser without saving anything: what the one-time layout check screen shows.
- ``create`` saves a Transcript and its lines. A plain-text file gets its own text generation (one page block per
  transcript page, the working copy); a PDF uses its current reading. The original bytes are never changed.
- ``range_anchor`` turns "45:12–46:3" into an ordinary text anchor (one segment per page) on that generation, so
  notes, events and evidence uses cite it like any other passage.
- Every caller resolves the transcript through ``transcript_or_404``: documents.scope for the version and
  review.policy for the read, the same as any evidence read.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Max, Q
from django.http import Http404
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import services as citations
from caseorg_core.citations.models import Anchor
from caseorg_core.chronology.models import EventAccount
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.markdown import decode
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review import policy

from . import parser
from .models import Transcript, TranscriptLine

PREFIX = "TR-"
SERIES = "transcript"
TEXT_PROFILE = "transcript-text"
MAX_TEXT_BYTES = 40 * 1024 * 1024
MAX_RANGE_LINES = 2000
TEXT_KINDS = citations.TEXT_KINDS


class TranscriptError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------- scope


def visible(proceeding: Proceeding):
    return Transcript.objects.filter(version__in=scope.all_visible_versions(proceeding))


def transcript_or_404(proceeding: Proceeding, transcript_id: int, user) -> Transcript:
    transcript = visible(proceeding).select_related("version", "evidence_item", "witness").filter(
        id=transcript_id).first()
    if transcript is None or not policy.decide(user, proceeding, item=transcript.evidence_item,
                                               version=transcript.version, destination=policy.UI):
        raise Http404("No such transcript in this proceeding")
    return transcript


# --------------------------------------------------------------------------- reading the source


@dataclass
class Source:
    kind: str  # "text" or "pdf"
    pages: list[parser.Page]
    run: ExtractionRun | None  # the PDF reading; None for text (create makes one)


def is_text(version: DocumentVersion) -> bool:
    return version.kind in TEXT_KINDS and (version.blob.media_type.startswith("text/")
                                           or version.original_name.lower().endswith(".txt"))


def _decode(data: bytes) -> str:
    text, _ = decode(data)
    if "\x00" in text:
        raise TranscriptError("This file contains unreadable characters. Save a copy as UTF-8 or UTF-16 text.")
    return text


def source_for(version: DocumentVersion) -> Source:
    if version.kind == DocumentVersion.Kind.PDF:
        run = citations.current_run(version)
        if run is None:
            raise TranscriptError("This PDF's text is not ready yet. Try again when processing finishes.", 409)
        blocks = list(run.blocks.filter(page__isnull=False).order_by("page", "order"))
        pages, seen = [], set()
        for block in blocks:
            if block.page not in seen:
                seen.add(block.page)
                pages.append(parser.Page(index=block.page, text=block.text))
        return Source("pdf", pages, run)
    if is_text(version):
        if version.blob.size > MAX_TEXT_BYTES:
            raise TranscriptError("This text file is too large to read as a transcript.")
        with open(version.blob.path, "rb") as f:
            text = _decode(f.read())
        return Source("text", parser.split_text(text), None)
    raise TranscriptError("Only text (.txt) and PDF files can be read as transcripts.")


def check(version: DocumentVersion) -> dict:
    """The layout check: what the parser found, a sample, and every line it could not place (up to 50)."""
    source = source_for(version)
    parsed = parser.parse_pages(source.pages)
    sample = [{"page": ln.page, "line": ln.line, "speaker": ln.speaker, "text": ln.text} for ln in parsed.lines[:40]]
    return {
        "source": source.kind, **parsed.summary(),
        "first_page": parsed.lines[0].page if parsed.lines else None,
        "last_page": parsed.lines[-1].page if parsed.lines else None,
        "sample": sample,
        "unexplained_lines": [{"page_index": u.page_index, "source_line": u.source_line, "text": u.text}
                              for u in parsed.unexplained[:50]],
    }


# --------------------------------------------------------------------------- saving


def _next_label() -> str:
    from caseorg_core.sync import labels

    highest = 0
    for label in Transcript.objects.filter(label__startswith=PREFIX).values_list("label", flat=True):
        digits = label[len(PREFIX):]
        if digits.isdigit():
            highest = max(highest, int(digits))
    try:
        n = labels.next_number(SERIES, floor=highest + 1)
    except labels.NoLabelBlock:
        n = highest + 1
        while Transcript.objects.filter(label=f"{PREFIX}{n:04d}").exists():
            n += 1
    return f"{PREFIX}{n:04d}"


def _text_run(version: DocumentVersion, pages: list[parser.Page], summary: dict) -> tuple[ExtractionRun, dict]:
    """A text generation for a plain-text transcript: one page block per transcript page."""
    generation = (version.extraction_runs.aggregate(m=Max("generation"))["m"] or 0) + 1
    now = timezone.now()
    run = ExtractionRun.objects.create(
        version=version, generation=generation, profile=TEXT_PROFILE, status=ExtractionRun.Status.READY,
        page_count=len(pages), details={"transcript": summary}, started_at=now, finished_at=now,
    )
    blocks = SourceBlock.objects.bulk_create([
        SourceBlock(run=run, order=p.index, page=p.index, printed_label=str(p.number or ""),
                    origin=SourceBlock.Origin.EMBEDDED, text=p.text, search_text=normalize_for_search(p.text),
                    block_type="page")
        for p in pages
    ])
    return run, {b.page: b for b in blocks}


def create(*, version: DocumentVersion, user, title: str = "", witness=None, taken_on=None) -> Transcript:
    source = source_for(version)
    parsed = parser.parse_pages(source.pages)
    if not parsed.lines:
        raise TranscriptError("No numbered lines were found, so this file cannot be read as a transcript.")
    summary = parsed.summary()
    with transaction.atomic():
        if source.run is None:
            run, blocks = _text_run(version, source.pages, summary)
        else:
            run = source.run
            blocks = {}
            for block in run.blocks.filter(page__isnull=False).order_by("page", "order"):
                blocks.setdefault(block.page, block)
        transcript = Transcript.objects.create(
            label=_next_label(), evidence_item=version.evidence_item, version=version, run=run,
            title=(title or version.evidence_item.title)[:300], witness=witness, taken_on=taken_on,
            layout_version=parser.LAYOUT_VERSION, layout=summary, page_count=parsed.page_count,
            line_count=len(parsed.lines), first_page=parsed.lines[0].page, last_page=parsed.lines[-1].page,
            unexplained=[{"page_index": u.page_index, "source_line": u.source_line, "text": u.text}
                         for u in parsed.unexplained[:500]],
            created_by=user,
        )
        TranscriptLine.objects.bulk_create([
            TranscriptLine(transcript=transcript, seq=i, page=ln.page, line=ln.line, speaker=ln.speaker[:60],
                           text=ln.text, block=blocks[ln.page_index], start=ln.start, end=ln.end)
            for i, ln in enumerate(parsed.lines, 1)
        ], batch_size=2000)
    return transcript


# --------------------------------------------------------------------------- page:line


def cite(transcript: Transcript, a: tuple[int, int], b: tuple[int, int]) -> str:
    return f"{transcript.label} {parser.range_label(a, b)}"


def range_lines(transcript: Transcript, a: tuple[int, int], b: tuple[int, int]) -> list[TranscriptLine]:
    """The lines from a to b inclusive, in reading order. Raises if either end is not in the transcript."""
    first = TranscriptLine.objects.filter(transcript=transcript, page=a[0], line=a[1]).values_list("seq", flat=True)
    last = TranscriptLine.objects.filter(transcript=transcript, page=b[0], line=b[1]).values_list("seq", flat=True)
    if not first or not last:
        missing = parser.range_label(a, a) if not first else parser.range_label(b, b)
        raise TranscriptError(f"{missing} is not in this transcript.", 404)
    if last[0] < first[0]:
        raise TranscriptError("The range ends before it starts.")
    if last[0] - first[0] + 1 > MAX_RANGE_LINES:
        raise TranscriptError(f"Select at most {MAX_RANGE_LINES} lines at a time.")
    return list(TranscriptLine.objects.filter(transcript=transcript, seq__gte=first[0], seq__lte=last[0])
                .select_related("block").order_by("seq"))


def range_anchor(transcript: Transcript, a: tuple[int, int], b: tuple[int, int], user) -> tuple[Anchor, list]:
    """An anchor over the lines a..b: one segment per page they sit on. The same range gives the same anchor."""
    lines = range_lines(transcript, a, b)
    by_block: dict[int, list[TranscriptLine]] = defaultdict(list)
    order: list[SourceBlock] = []
    for ln in lines:
        if ln.end <= ln.start:
            continue
        if ln.block_id not in by_block:
            order.append(ln.block)
        by_block[ln.block_id].append(ln)
    if not order:
        raise TranscriptError("These lines have no text to cite.")
    segments = [citations.Segment(page=block.page, start=min(x.start for x in by_block[block.id]),
                                  end=max(x.end for x in by_block[block.id])) for block in order]
    try:
        anchor = citations.create_text_anchor(version=transcript.version, run=transcript.run, segments=segments,
                                              user=user, max_segments=MAX_RANGE_LINES, reuse=True)
    except citations.AnchorError as exc:
        raise TranscriptError(str(exc), exc.status) from exc
    return anchor, lines


def anchor_range(transcript: Transcript, anchor: Anchor, lines_by_block=None) -> tuple[tuple, tuple] | None:
    """The page:line range an anchor on this transcript's text covers, or None if it is not on it."""
    if anchor.run_id != transcript.run_id or anchor.version_id != transcript.version_id:
        return None
    if lines_by_block is None:
        lines_by_block = _lines_by_block(transcript)
    hit = []
    for seg in anchor.segments or []:
        for ln in lines_by_block.get(seg.get("block_id"), []):
            if ln[2] < seg.get("end", 0) and ln[3] > seg.get("start", 0):
                hit.append((ln[0], ln[1]))
    if not hit:
        return None
    return min(hit), max(hit)


def anchor_ranges(transcript: Transcript, anchors) -> dict[int, tuple[tuple, tuple]]:
    """{anchor id: its page:line range} for passages on this reading, reading the line table once."""
    anchors = list(anchors)
    if not anchors:
        return {}
    by_block = _lines_by_block(transcript)
    found = {a.id: anchor_range(transcript, a, by_block) for a in anchors}
    return {anchor_id: span for anchor_id, span in found.items() if span is not None}


def _lines_by_block(transcript: Transcript) -> dict[int, list[tuple]]:
    out: dict[int, list[tuple]] = defaultdict(list)
    for page, line, block_id, start, end in TranscriptLine.objects.filter(transcript=transcript).values_list(
            "page", "line", "block_id", "start", "end"):
        out[block_id].append((page, line, start, end))
    return out


def cites(proceeding: Proceeding, transcript: Transcript) -> list[dict]:
    """Chronology events in this proceeding whose accounts cite lines of this transcript."""
    accounts = (EventAccount.objects.filter(anchor__version=transcript.version, anchor__run=transcript.run,
                                            event__links__proceeding=proceeding)
                .filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding))
                .select_related("event", "anchor").order_by("event_id", "id").distinct())
    by_block = _lines_by_block(transcript)
    out, seen = [], set()
    for acc in accounts:
        span = anchor_range(transcript, acc.anchor, by_block)
        if span is None or (acc.event_id, acc.anchor_id) in seen:
            continue
        seen.add((acc.event_id, acc.anchor_id))
        out.append({
            "event_id": acc.event_id, "description": acc.event.description[:300], "date_label": acc.event.date_label,
            "anchor_id": acc.anchor_id, "from": list(span[0]), "to": list(span[1]),
            "cite": cite(transcript, span[0], span[1]),
        })
    out.sort(key=lambda c: (c["from"], c["event_id"]))
    return out


def exhibit_mentions(transcript: Transcript) -> list[dict]:
    """Exhibits named in the testimony ("Exhibit 4"), each with every page:line that names it."""
    found: dict[str, list[list[int]]] = defaultdict(list)
    for page, line, text in TranscriptLine.objects.filter(transcript=transcript, text__iregex=r"exhibit").values_list(
            "page", "line", "text").order_by("seq"):
        for name in parser.exhibit_names(text):
            found[name].append([page, line])
    return [{"name": name, "at": at} for name, at in found.items()]


def payload(transcript: Transcript, *, lines: bool = False) -> dict:
    out = {
        "id": transcript.id, "label": transcript.label, "title": transcript.title,
        "evidence_label": transcript.evidence_item.label, "version": transcript.version.number,
        "witness": ({"id": transcript.witness_id, "name": transcript.witness.name} if transcript.witness_id else None),
        "taken_on": transcript.taken_on, "page_count": transcript.page_count, "line_count": transcript.line_count,
        "first_page": transcript.first_page, "last_page": transcript.last_page, "layout": transcript.layout,
        "unexplained": len(transcript.unexplained or []), "created_at": transcript.created_at,
    }
    if lines:
        out["lines"] = [list(row) for row in TranscriptLine.objects.filter(transcript=transcript).order_by("seq")
                        .values_list("page", "line", "speaker", "text")]
        out["unexplained_lines"] = transcript.unexplained
    return out


# --------------------------------------------------------------------------- testimony tabs

MAX_MENTIONS = 500


def mentions(proceeding: Proceeding, names: list[str], user, limit: int = MAX_MENTIONS) -> list[dict]:
    """Lines of this case's transcripts that name any of ``names`` (whole words, case ignored), in reading order.

    Only transcripts the case can see (documents.scope) and the user may read (review.policy) are searched. Each hit
    names the first of the names it matched, so a profile can say which name the witness used.
    """
    import re

    names = [n.strip() for n in dict.fromkeys(names) if n and len(n.strip()) >= 2]
    if not names:
        return []
    patterns = [(n, re.compile(rf"(?<!\w){re.escape(n)}(?!\w)", re.IGNORECASE)) for n in names]
    readable = [t for t in visible(proceeding).select_related("version", "evidence_item", "witness")
                if policy.decide(user, proceeding, item=t.evidence_item, version=t.version, destination=policy.UI)]
    if not readable:
        return []
    by_id = {t.id: t for t in readable}
    contains = Q()
    for n in names:
        contains |= Q(text__icontains=n)
    out = []
    rows = (TranscriptLine.objects.filter(transcript_id__in=list(by_id)).filter(contains)
            .order_by("transcript__label", "seq").values_list("transcript_id", "page", "line", "speaker", "text"))
    for transcript_id, page, line, speaker, text in rows.iterator():
        hit = next((n for n, p in patterns if p.search(text)), None)
        if hit is None:
            continue
        t = by_id[transcript_id]
        out.append({
            "transcript_id": t.id, "label": t.label, "title": t.title, "taken_on": t.taken_on,
            "witness": t.witness.name if t.witness_id else "", "page": page, "line": line, "speaker": speaker,
            "text": text, "name": hit,
        })
        if len(out) >= limit:
            break
    return out

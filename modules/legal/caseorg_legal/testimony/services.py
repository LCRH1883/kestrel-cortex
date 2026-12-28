"""Excerpts for court: create, edit (ours only), CSV in and out, and exhibits named in testimony.

CSV columns follow the common designation-list order: ``from_page,from_line,to_page,to_line,memo,issues``.
``issues`` holds claim ids (A2) or titles separated by ";". Imported rows are read-only excerpts.
"""

from __future__ import annotations

import csv
import io
import re

from django.db import transaction
from django.db.models import Count, Q

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.csv_export import text_cell
from caseorg_core.extraction.markdown import source_text
from caseorg_core.review import policy
from caseorg_core.transcripts import parser, places
from caseorg_core.transcripts import services as transcripts
from caseorg_core.transcripts.models import Transcript, TranscriptLine

from .models import Excerpt, ExcerptIssue

CSV_COLUMNS = ["from_page", "from_line", "to_page", "to_line", "memo", "issues"]
MAX_CSV_ROWS = 5000


class ExcerptError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _span(e: Excerpt) -> tuple[tuple[int, int], tuple[int, int]]:
    return (e.from_page, e.from_line), (e.to_page, e.to_line)


def _check_range(transcript: Transcript, a: tuple[int, int], b: tuple[int, int]) -> None:
    if b < a:
        raise ExcerptError("The excerpt ends before it starts.")
    found = set(TranscriptLine.objects.filter(transcript=transcript, page__in={a[0], b[0]}).values_list("page", "line"))
    for end in (a, b):
        if end not in found:
            raise ExcerptError(f"{end[0]}:{end[1]} is not in this transcript.")


class _ClaimIndex:
    """Resolve only a unique title or a known id. Load the claims just once for a CSV import."""

    def __init__(self, proceeding: Proceeding):
        self.by_id = {c.local_id.casefold(): c for c in ClaimIssue.objects.filter(proceeding=proceeding)}
        self.by_title: dict[str, ClaimIssue | None] = {}
        for c in self.by_id.values():
            title = c.title.strip().casefold()
            self.by_title[title] = None if title in self.by_title else c

    def split(self, cell: str) -> list[str]:
        values = []
        for item in cell.split(";"):
            # Also accept comma-separated ids, but keep a quoted title containing a comma intact.
            if item.strip().casefold() in self.by_title:
                values.append(item)
            else:
                values.extend(item.split(","))
        return values

    def resolve(self, values: list[str]) -> tuple[list[ClaimIssue], list[str]]:
        found, unknown = [], []
        for raw in values:
            key = raw.strip().casefold()
            if not key:
                continue
            claim = self.by_id.get(key) or self.by_title.get(key)
            if not claim and key not in self.by_title:
                number, _, words = key.partition(" ")
                candidate = self.by_id.get(number)
                if candidate and words.strip() == candidate.title.strip().casefold():
                    claim = candidate
            if claim is None:
                unknown.append(raw.strip())
            elif claim not in found:
                found.append(claim)
        return found, unknown


def _set_issues(excerpt: Excerpt, claims: list[ClaimIssue]) -> None:
    ExcerptIssue.objects.filter(excerpt=excerpt).exclude(claim__in=claims).delete()
    have = set(ExcerptIssue.objects.filter(excerpt=excerpt).values_list("claim_id", flat=True))
    ExcerptIssue.objects.bulk_create([ExcerptIssue(excerpt=excerpt, claim=c) for c in claims if c.id not in have])


def create(*, proceeding: Proceeding, transcript: Transcript, a, b, user, side: str = Excerpt.Side.OURS,
           note: str = "", issues: list[str] | None = None, imported: bool = False) -> Excerpt:
    claims, unknown = _ClaimIndex(proceeding).resolve(issues or [])
    if unknown and not imported:
        raise ExcerptError(f"No unique claim called {unknown[0]!r} in this case. Use its number.")
    return _save_excerpt(proceeding, transcript, a, b, user, side, note, imported, claims)


def _save_excerpt(proceeding, transcript, a, b, user, side, note, imported, claims) -> Excerpt:
    _check_range(transcript, a, b)
    with transaction.atomic():
        excerpt = Excerpt.objects.create(
            proceeding=proceeding, transcript=transcript, from_page=a[0], from_line=a[1], to_page=b[0],
            to_line=b[1], side=side, note=note.strip(), imported=imported, created_by=user,
        )
        ExcerptIssue.objects.bulk_create([ExcerptIssue(excerpt=excerpt, claim=c) for c in claims])
    return excerpt


def update(excerpt: Excerpt, *, data: dict) -> Excerpt:
    if excerpt.imported:
        raise ExcerptError("Imported excerpts are read-only. Delete and import again to change them.", 409)
    with transaction.atomic():
        if "range" in data:
            span = parser.parse_range(data["range"])
            if span is None:
                raise ExcerptError("Write a range as page:line, e.g. 45:12–46:3.")
            _check_range(excerpt.transcript, *span)
            (excerpt.from_page, excerpt.from_line), (excerpt.to_page, excerpt.to_line) = span
        if "side" in data:
            excerpt.side = data["side"]
        if "note" in data:
            excerpt.note = data["note"].strip()
        excerpt.save()
        if "issues" in data:
            claims, unknown = _ClaimIndex(excerpt.proceeding).resolve(data["issues"])
            if unknown:
                raise ExcerptError(f"No unique claim called {unknown[0]!r} in this case. Use its number.")
            _set_issues(excerpt, claims)
    return excerpt


def payload(excerpt: Excerpt) -> dict:
    a, b = _span(excerpt)
    return {
        "id": excerpt.id, "transcript_id": excerpt.transcript_id, "from": list(a), "to": list(b),
        "range": parser.range_label(a, b), "cite": transcripts.cite(excerpt.transcript, a, b),
        "side": excerpt.side, "note": excerpt.note, "imported": excerpt.imported,
        "issues": [{"local_id": i.claim.local_id, "title": i.claim.title} for i in excerpt.issues.all()],
    }


def listing(proceeding: Proceeding, transcript: Transcript):
    return (Excerpt.objects.filter(proceeding=proceeding, transcript=transcript)
            .select_related("transcript").prefetch_related("issues__claim"))


def counts(proceeding: Proceeding, user) -> dict[int, dict[str, int]]:
    """This case's excerpts per transcript the user may read. One without excerpts, or hidden, is simply not there."""
    versions = policy.readable_versions(user, proceeding, scope.all_visible_versions(proceeding), policy.UI)
    rows = (Excerpt.objects.filter(proceeding=proceeding, transcript__version__in=versions)
            .order_by().values("transcript_id")
            .annotate(ours=Count("id", filter=Q(side=Excerpt.Side.OURS)),
                      theirs=Count("id", filter=Q(side=Excerpt.Side.THEIRS))))
    return {r["transcript_id"]: {"ours": r["ours"], "theirs": r["theirs"]} for r in rows}


# --------------------------------------------------------------------------- links to claims


def _one_line(quote: str) -> str:
    """The words without the line breaks and printed line numbers between them; the saved quote keeps both."""
    return re.sub(r"\s*\n\s*(?:\d{1,2}\s{2,})?", " ", quote).strip()


def links(proceeding: Proceeding, transcript: Transcript) -> list[dict]:
    """Passages of this reading linked to a claim, or to a fact under one, as page:line. Excerpts are separate."""
    from caseorg_legal.arguments.services import visible_uses

    uses = visible_uses(proceeding, anchor__version=transcript.version, anchor__run=transcript.run)
    spans = transcripts.anchor_ranges(transcript, [use.anchor for use in uses])
    out = []
    for use in uses:
        span = spans.get(use.anchor_id)
        if span is None:
            continue
        a, b = span
        out.append({
            "use_id": use.id, "claim": use.claim.local_id if use.claim_id else None, "target": use.target_label,
            "title": use.claim.title if use.claim_id else use.proposition.text, "direction": use.direction,
            "direction_label": use.get_direction_display(), "from": list(a), "to": list(b),
            "range": parser.range_label(a, b), "quote": _one_line(use.anchor.quote or use.anchor.description),
            **{key: _one_line(text) for key, text in places.words_field(use.anchor).items()},
        })
    out.sort(key=lambda r: (r["from"], r["to"], r["use_id"]))
    return out


# --------------------------------------------------------------------------- CSV


def export_csv(proceeding: Proceeding, transcript: Transcript) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for e in listing(proceeding, transcript):
        writer.writerow([e.from_page, e.from_line, e.to_page, e.to_line, text_cell(e.note),
                         text_cell("; ".join(i.claim.local_id for i in e.issues.all()))])
    return out.getvalue()


def _csv_records(data: bytes):
    text, _ = source_text(data)
    if "\x00" in text or "\ufffd" in text:
        raise ExcerptError("Some characters cannot be read. Save a copy as UTF-8 and try again.")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = [h.strip().lower() for h in next(reader, [])]
        missing = [c for c in CSV_COLUMNS[:4] if c not in header]
        if missing:
            raise ExcerptError(f"The CSV needs the columns {', '.join(CSV_COLUMNS)} (missing {', '.join(missing)}).")
        if any(header.count(c) > 1 for c in CSV_COLUMNS):
            raise ExcerptError("Each excerpt column heading must appear only once.")
        for n, cells in enumerate(reader, 2):
            if not any(c.strip() for c in cells):
                continue
            if any(c.strip() for c in cells[len(header):]):
                yield n, None
                continue
            yield n, {k: v.strip() for k, v in zip(header, cells)}
    except csv.Error as exc:
        raise ExcerptError("The excerpt CSV could not be read. Check its quoting and field lengths.") from exc


def _unprotect(value: str) -> str:
    return value[1:] if value.startswith("'") and text_cell(value[1:]) == value else value


def import_csv(*, proceeding: Proceeding, transcript: Transcript, data: bytes, user,
               side: str = Excerpt.Side.THEIRS) -> dict:
    """Every good row becomes a read-only excerpt; bad rows are listed with their row number, never skipped quietly."""
    made, problems = [], []
    with transaction.atomic():
        index = _ClaimIndex(proceeding)
        for n, row in _csv_records(data):
            if n > MAX_CSV_ROWS + 1:
                problems.append({"row": n, "detail": f"Only the first {MAX_CSV_ROWS} rows are read."})
                break
            if row is None:
                problems.append({"row": n, "detail": "More values than column headings."})
                continue
            numbers = [row.get(c, "") for c in CSV_COLUMNS[:4]]
            if not all(re.fullmatch(r"[0-9]{1,8}", value) for value in numbers):
                problems.append({"row": n, "detail": "Page and line must be whole numbers."})
                continue
            a = (int(numbers[0]), int(numbers[1]))
            b = (int(numbers[2]), int(numbers[3]))
            memo = _unprotect(row.get("memo", ""))
            claims, unknown = index.resolve(index.split(_unprotect(row.get("issues", ""))))
            try:
                excerpt = _save_excerpt(proceeding, transcript, a, b, user, side, memo, True, claims)
            except ExcerptError as exc:
                problems.append({"row": n, "detail": str(exc)})
                continue
            if unknown:
                problems.append({"row": n, "detail": f"Kept without the claims {', '.join(unknown)} (missing or ambiguous)."})
            made.append(excerpt.id)
    return {"imported": len(made), "problems": problems}


# --------------------------------------------------------------------------- exhibits


def exhibits(proceeding: Proceeding, transcript: Transcript) -> list[dict]:
    """Exhibits named in the testimony, linked to the evidence item when a court exhibit has that name."""
    from caseorg_legal.binders.models import CourtExhibit

    mentions = transcripts.exhibit_mentions(transcript)
    visible = set(scope.visible_items(proceeding).values_list("id", flat=True))
    court = {}
    for ex in (CourtExhibit.objects.filter(proceeding=proceeding).exclude(status=CourtExhibit.Status.WITHDRAWN)
               .select_related("evidence_item").order_by("hearing", "id")):
        court.setdefault(ex.designation.strip().lower(), ex)
    out = []
    for m in mentions:
        ex = court.get(m["name"].lower())
        item = ex.evidence_item if ex and ex.evidence_item_id in visible else None
        out.append({**m, "count": len(m["at"]), "court_exhibit_id": ex.id if ex else None,
                    "evidence": {"label": item.label, "title": item.title} if item else None})
    return out

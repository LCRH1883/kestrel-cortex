"""What each person has already said on the record: their transcripts, and accounts they gave that have a source."""

from __future__ import annotations

from collections import defaultdict
from urllib.parse import quote, urlencode

from caseorg_core.citations.services import passage_place
from caseorg_core.documents.models import DocumentVersion

Kind = DocumentVersion.Kind
PAGED = (Kind.PDF, Kind.DOCX)


def _pages(first: int | None, last: int | None) -> str:
    if first is None:
        return ""
    return f", p. {first}" if last in (None, first) else f", pp. {first}–{last}"


class Statements:
    """An account with no source is a note of what someone is thought to say, not a statement."""

    def __init__(self, records):
        self.records = records
        self._found: dict[int, list[dict]] = defaultdict(list)

    def add_transcript(self, person, label, first, last, day, url) -> None:
        self._found[person].append({"kind": "transcript", "label": f"{label}{_pages(first, last)}", "url": url,
                                    "date": day.isoformat() if day else None})

    def add_account(self, person, account, anchor) -> None:
        """The caller has checked that this case may see the account."""
        if person is None or anchor is None:
            return
        version, day = anchor.version, account.recorded_on
        label = version.evidence_item.label
        paged = version.kind in PAGED
        place = "" if paged else passage_place(version, anchor, anchor.page_start, anchor.page_end)
        where = _pages(anchor.page_start, anchor.page_end) if paged else f", {place}" if place else ""
        query = urlencode({k: v for k, v in (("v", version.number), ("page", anchor.page_start if paged else None),
                                             ("anchor", anchor.pk)) if v})
        line = {"kind": "account", "label": f"{label}{where}", "date": day.isoformat() if day else None,
                "url": f"{self.records.base}/read/{quote(label, safe='')}?{query}"}
        # One passage can be their account of several events.
        if line not in self._found[person]:
            self._found[person].append(line)

    def of(self, person) -> list[dict]:
        """Transcripts first, then the newest; undated ones last."""
        lines = sorted(self._found[person], key=lambda s: s["date"] or "", reverse=True)
        return sorted(lines, key=lambda s: s["kind"] != "transcript")

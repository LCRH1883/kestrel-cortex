"""How a citation is put into words and numbers for the screen. The verdicts are ``citation_check``'s."""

from __future__ import annotations

from dataclasses import dataclass, field

from caseorg_core.citations.services import passage_place, spreadsheet_label
from caseorg_core.documents.reading import is_spreadsheet
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.transcripts import places

from . import passages, services
from .citation_sources import Item

CHECKED, TO_CHECK, NEEDS_SOURCE, MISMATCH = "checked", "to_check", "needs_source", "mismatch"
_WORST = {MISMATCH: 3, NEEDS_SOURCE: 2, TO_CHECK: 1, CHECKED: 0}
_GOOD = ("found", "short_words", "same_words", "marked_changes")  # among checked ones, the later says more
USE_SOURCE_WORDS, USE_PAGE, SET_SOURCE = "use_source_words", "use_page", "set_source"
MAX_LINE = 160
MAX_WORDS_SHOWN = 4000  # characters of each wording in a row


@dataclass
class Row:
    """One citation while it is worked out."""

    kind: str  # passage, link, label, marker, quotation, unavailable
    at: tuple[int, int]
    state: str = CHECKED
    reason: str = "found"
    more: dict = field(default_factory=dict)
    key: str = ""

    def judge(self, state: str, reason: str, **more) -> None:
        """Take this verdict, and what goes with it, if it is worse than the one so far."""
        if _WORST[state] > _WORST[self.state] or (
                state == self.state == CHECKED and _GOOD.index(reason) > _GOOD.index(self.reason)):
            self.state, self.reason = state, reason
            self.more.update(more)


class Shown:
    """The part of the check that names places. Expects ``code``, ``word``, ``draft``, ``sources``, ``links`` and
    ``uses``."""

    def _badges(self, rows: list[Row]) -> None:
        shown = [r for r in rows if r.more.get("version")]
        tagged = self.sources.not_for_court({(r.more["item"].id, r.more["version"].id) for r in shown}) if shown else ()
        for row in shown:
            row.more["not_for_court"] = (row.more["item"].id, row.more["version"].id) in tagged
        self._prepare_places([r.more["link"] for r in shown if "link" in r.more]
                             + [link for link in self.links if not self.uses[link.id].in_text])

    def _prepare_places(self, links) -> None:
        anchors = [link.anchor for link in links if link.anchor_id]
        places.prime(anchors)
        cells = [a for a in anchors if is_spreadsheet(a.version)]
        ids = {s.get("block_id") for a in cells for s in a.segments or [] if isinstance(s, dict)} - {None}
        self.cells = SourceBlock.objects.in_bulk(ids) if ids else {}

    def _place_label(self, link) -> str:
        anchor = link.anchor if link.anchor_id and link.anchor.version_id == link.version_id else None
        if is_spreadsheet(link.version):
            return spreadsheet_label(anchor, blocks=self.cells)
        return (passage_place(link.version, anchor, link.page_start, link.page_end)
                or services.page_label(link.page_start, link.page_end))

    def _public(self, rows: list[Row]) -> list[dict]:
        out, seen = [], {}
        for row in rows:
            more, (paragraph, _) = row.more, row.at
            item: Item | None = more.get("item")
            version, link = more.get("version"), more.get("link")
            seen[paragraph] = seen.get(paragraph, 0) + 1
            row.key = f"{row.kind}-{paragraph}-{seen[paragraph]}"
            newer = more.get("newer")
            row_out = {
                "key": row.key, "state": row.state, "reason": row.reason,
                "kind": row.kind, "paragraph": paragraph if row.kind != "unavailable" else None,
                "paragraph_text": self._line(paragraph) if row.kind != "unavailable" else "",
                "line": self.draft.paragraphs[paragraph].line if row.kind != "unavailable" else None,
                "find": (more.get("draft_words") or more.get("find", ""))[:MAX_LINE],
                "label": item.label if item else more.get("text", ""), "title": item.title if item else "",
                "version": version.number if version else None,
                "page_label": more.get("place", ""), "open_url": more.get("url"), "notes": more.get("notes", []),
                "cited_as": more.get("cited_as", ""), "cited_url": more.get("cited_url"),
                "draft_words": more.get("draft_words", "")[:MAX_WORDS_SHOWN],
                "source_words": more.get("source_words", "")[:MAX_WORDS_SHOWN],
                "diff": [{"kind": p.kind, "text": p.text} for p in more.get("diff", ())],
                "left_out": more.get("left_out", []), "in_brackets": bool(more.get("in_brackets")),
                "negation": bool(more.get("negation")),
                "found_page": more.get("found_page"),
                "found_place": more.get("found_place", "") or services.page_label(more.get("found_page"), None),
                "newer": None,
                "scanned": bool(more.get("scanned")), "not_for_court": bool(more.get("not_for_court")), "fixes": self._fixes(row),
            }
            if item is not None and version is not None:
                anchor = link.anchor_id if link else None
                pages = more.get("page"), more.get("last_page")
                row_out["page_label"] = self._place_label(link) if link else (
                    passage_place(version, None, *pages) or services.page_label(*pages))
                row_out["open_url"] = services.reader_url(
                    self.code, item.label, version.number, more.get("page"), anchor)
                if newer:
                    row_out["newer"] = {**newer, "open_url": services.reader_url(
                        self.code, item.label, newer["version"], None)}
            out.append(row_out)
        return out

    def _fixes(self, row: Row) -> list[str]:
        """What ``citation_fix`` can do for this row. It may still refuse, for example inside a footnote of a Word file."""
        more, mention, quote = row.more, row.more.get("mention"), row.more.get("quote")
        if row.state == NEEDS_SOURCE:
            return [SET_SOURCE]
        if row.reason == "changed_words" and more.get("source_words") and quote and quote.paragraph == quote.last:
            return [USE_SOURCE_WORDS]
        # A Word file keeps the address of a link apart from its words, so there only the words could be changed.
        if row.reason == "other_page" and more.get("found_page") and mention and mention.pages and more.get("alone") \
                and not (self.word and mention.link):
            return [USE_PAGE]
        return []

    def _line(self, paragraph: int) -> str:
        """The start of the paragraph a citation stands in, to recognise it by."""
        text = " ".join(self.draft.paragraphs[paragraph].text.split())
        return text if len(text) <= MAX_LINE else text[:MAX_LINE].rsplit(" ", 1)[0] + "…"

    def _unused(self) -> list[dict]:
        """Linked passages that are not in the text now. They stay linked, and so do their sharing limits."""
        out = []
        for link in self.links:
            item = self.sources.items.get(link.version.evidence_item_id)
            if self.uses[link.id].state != passages.UNUSED or item is None:
                continue
            out.append({
                "link_id": link.id, "label": item.label, "title": item.title, "version": link.version.number,
                "page_label": self._place_label(link), "original_quote": link.original_quote,
                "open_url": services.reader_url(self.code, item.label, link.version.number, link.page_start,
                                                link.anchor_id),
            })
        return out

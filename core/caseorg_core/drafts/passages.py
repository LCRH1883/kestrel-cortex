"""Which linked passages a draft still quotes, and whether their words are still the source's.

Links are copied to every save and never leave (the draft's sharing limits come from them), so a passage may no longer
be in the text. For each link one of:

- ``SAME``: the whole passage, or the part that was kept, stands in the draft word for word;
- ``CHANGED``: a quotation in the draft is close to it, but not the same, even if another part of it was kept;
- ``UNUSED``: it is not in the text now. Words of your own about it are not a quotation of it;
- ``NO_TEXT``: the source has no words there (a picture, a page without text), so there is nothing to compare.

The Sources panel, search and the citation check all ask here, so they cannot disagree.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import cached_property

from caseorg_core.citations.quote_compare import ABSENT, Comparison, Words, compare, places, read
from caseorg_core.citations.quote_compare import CHANGED as CHANGED_WORDS
from caseorg_core.citations.quote_compare import SAME as SAME_WORDS
from caseorg_core.documents import scope
from caseorg_core.extraction.models import SourceBlock

from . import cited_text
from .cited_text import DraftText, Quotation
from .models import DocumentSourceLink, WorkingDocument, WorkingRevision

SAME, CHANGED, UNUSED, NO_TEXT = "same", "changed", "unused", "no_text"
MIN_WORDS = 3  # fewer words match by chance
MIN_OWN_WORDS = 4  # for words kept without quotation marks
SHORT = 8
MAX_COMPARED = 8


@dataclass
class Use:
    state: str
    comparison: Comparison = Comparison(ABSENT)
    paragraphs: tuple[int, int] = (-1, -1)  # first and last paragraph of the place in the draft
    quotations: set[int] = field(default_factory=set)  # numbers in ``DraftText.quotations``
    draft_words: str = ""
    judged: int | None = None  # the quotation that was compared, when it is this passage's alone

    @property
    def in_text(self) -> bool:
        return self.state in (SAME, CHANGED)


class _Draft:
    """The draft's quotations, looked up by their words."""

    def __init__(self, draft: DraftText):
        self.draft = draft
        self.quotations = draft.quotations

    @cached_property
    def _by_words(self) -> tuple[dict[tuple, set[int]], dict[str, set[int]]]:
        """Quotations by three words in a row, and the short ones by each word."""
        runs: dict[tuple, set[int]] = defaultdict(set)
        short: dict[str, set[int]] = defaultdict(set)
        for i, q in enumerate(self.quotations):
            for run in q.words.runs:
                runs[run].add(i)
            if q.words.word_count < SHORT:
                for word in set(q.words.masked):
                    short[word].add(i)
        return runs, short

    @cached_property
    def _own(self) -> dict[tuple, list[tuple[int, Words]]]:
        """Paragraphs without quotation marks, by their first three words; with each its number."""
        quoted = {n for q in self.quotations if q.block for n in range(q.paragraph, q.last + 1)}
        out: dict[tuple, list] = defaultdict(list)
        for n, p in enumerate(self.draft.paragraphs):
            if not p.heading and n not in quoted:
                words = read(p.text)
                if words.word_count >= MIN_OWN_WORDS:
                    out[tuple(words.masked[:3])].append((n, words))
        return out

    def near(self, original: Words) -> list[int]:
        """The quotations that share the most with a passage, best first."""
        runs, short = self._by_words
        votes: Counter = Counter()
        for run in original.runs:
            for i in runs.get(run, ()):
                votes[i] += 1
        for word in set(original.masked):
            for i in short.get(word, ()):
                votes[i] += 1
        return [i for i, _ in votes.most_common(MAX_COMPARED)]

    def kept_paragraph(self, original: Words) -> int | None:
        """A paragraph without quotation marks that is wholly words of the passage."""
        for run in original.runs:
            for n, words in self._own.get(run, ()):
                if compare(words, original).result == SAME_WORDS:
                    return n
        return None

    def around(self, first: int, last: int, original: Words) -> set[int]:
        """The quotations in these paragraphs that hold the passage, or a part of it."""
        return {i for i, q in enumerate(self.quotations) if q.paragraph <= last and q.last >= first
                and (q.block or places(q.words, original) or places(original, q.words))}

    def names_another(self, i: int, label: str) -> bool:
        """Whether a reference in or just after a quotation names a different file."""
        q = self.quotations[i]
        near = {m.label for m in self.draft.mentions
                if m.kind == cited_text.ITEM and q.paragraph <= m.paragraph <= q.last + 1}
        return bool(near) and label not in near


def _whole(index: _Draft, original: Words) -> Use | None:
    words = index.draft.words
    found = places(original, words)
    if not found:
        return None
    spots = [(words.part_of(a), words.part_of(b - 1)) for a, b in found]
    if original.word_count < MIN_WORDS:
        # One or two words stand in any text; prefer where they are quoted.
        spots = [s for s in spots if index.around(*s, original)] or spots
    quotations = set().union(*(index.around(*s, original) for s in spots))
    a, b = found[0]
    return Use(SAME, Comparison(SAME_WORDS), spots[0], quotations, " ".join(words.text[a:b].split()))


def _of(i: int, q: Quotation, state: str, comparison: Comparison) -> Use:
    return Use(state, comparison, (q.paragraph, q.last), {i}, cited_text.plain_line("\n".join(q.parts)), i)


def _part(index: _Draft, original: Words, pages) -> tuple[Use | None, Use | None]:
    """(the kept part of a passage, the nearest changed quotation of it)"""
    kept: Use | None = None
    changed: Use | None = None
    for i in index.near(original):
        q = index.quotations[i]
        if q.words.word_count < min(MIN_WORDS, original.word_count):
            continue
        found = compare(q.words, original)
        if found.result == CHANGED_WORDS and pages is not None:
            # More of the page than the passage held is still the source's wording.
            wider = pages()
            if wider is not None and (again := compare(q.words, wider)).matched:
                found = again
        if found.matched:
            if kept is None:
                kept = _of(i, q, SAME, found)
            else:
                kept.quotations.add(i)
        elif found.result == CHANGED_WORDS and changed is None:
            changed = _of(i, q, CHANGED, found)
    if kept is None and changed is None and (n := index.kept_paragraph(original)) is not None:
        text = index.draft.paragraphs[n].text
        kept = Use(SAME, compare(text, original), (n, n), set(), " ".join(text.split()))
    return kept, changed


def _rest(q: Quotation, others: list[Words]) -> str | None:
    """A quote block without the paragraphs that belong to other passages; None when none does."""
    left = [p for p in q.parts if not any(read(p).word_count >= MIN_WORDS and compare(p, o).matched for o in others)]
    return "\n\n".join(left) if 0 < len(left) < len(q.parts) else None


def uses(draft: DraftText, links: list[DocumentSourceLink], page_words=None) -> dict[int, Use]:
    """``{link id: Use}``. ``page_words(link)`` gives the words of the pages a link cites, or None; it is only asked
    when the passage itself does not settle it."""
    index = draft.index = draft.index or _Draft(draft)  # kept with the prepared draft
    out: dict[int, Use] = {}
    originals: dict[int, Words] = {}
    changed: dict[int, Use] = {}
    also: dict[int, Use] = {}  # one part kept, another changed
    for link in links:
        original = originals[link.id] = read(link.original_quote)
        if not original.word_count:
            out[link.id] = Use(NO_TEXT)
            continue
        if (whole := _whole(index, original)) is not None:
            out[link.id] = whole
            continue
        kept, near = _part(index, original, (lambda link=link: page_words(link)) if page_words else None)
        if kept is not None:
            out[link.id] = kept
            if near is not None and not index.names_another(min(near.quotations), link.version.evidence_item.label):
                also[link.id] = near
        elif near is not None and draft.raw and places(original, draft.raw_words):
            near.state, near.comparison = SAME, Comparison(SAME_WORDS)
            out[link.id] = near
        elif near is not None:
            changed[link.id] = near
        else:
            out[link.id] = Use(UNUSED)
    # A quotation that is word for word one passage is not a changed copy of another.
    taken = set().union(*(u.quotations for u in out.values())) if out else set()
    for link_id, use in changed.items():
        [i] = use.quotations
        q = index.quotations[i]
        if i not in taken:
            out[link_id] = use
            continue
        near = [originals[k] for k, u in out.items() if i in u.quotations] if q.block else []
        rest = _rest(q, near) if near else None
        found = compare(rest, originals[link_id]) if rest else Comparison(ABSENT)
        if found.result == ABSENT:
            out[link_id] = Use(UNUSED)
        else:
            out[link_id] = _of(i, q, SAME if found.matched else CHANGED, found)
            out[link_id].draft_words, out[link_id].judged = " ".join(rest.split()), None
    taken = taken.union(*(u.quotations for u in changed.values()))
    for link_id, use in also.items():
        if not use.quotations & taken:  # each changed quotation counts for one passage
            taken |= use.quotations
            use.quotations |= out[link_id].quotations
            out[link_id] = use
    return out


def cited_pages(proceeding, links: list[DocumentSourceLink]):
    """``page_words`` for ``uses``: the pages the links cite, in the reading they were made from. Read together, once,
    and only when asked; nothing is read from a version not permitted here."""
    kept: dict[int, Words | None] | None = None

    def load() -> dict[int, Words | None]:
        wanted = [link for link in links if link.run_id and link.page_start]
        allowed = set(scope.all_visible_versions(proceeding).filter(pk__in={link.version_id for link in wanted})
                      .values_list("pk", flat=True)) if wanted else set()
        wanted = [link for link in wanted if link.version_id in allowed]
        numbers = {n for link in wanted for n in range(link.page_start, (link.page_end or link.page_start) + 1)}
        texts: dict[tuple[int, int], str] = {}
        if wanted:
            blocks = SourceBlock.objects.filter(run_id__in={link.run_id for link in wanted}, page__in=numbers)
            for run, page, text in blocks.order_by("run_id", "order").values_list("run_id", "page", "text"):
                texts[run, page] = texts[run, page] + "\n" + text if (run, page) in texts else text
        return {link.id: read([texts[key] for n in range(link.page_start, (link.page_end or link.page_start) + 1)
                               if (key := (link.run_id, n)) in texts]) for link in wanted}

    def words(link: DocumentSourceLink) -> Words | None:
        nonlocal kept
        if kept is None:
            kept = load()
        return kept.get(link.id)

    return words


# ------------------------------------------------------------------ the linked passages alone


def link_uses(revision: WorkingRevision, links: list) -> dict[int, Use]:
    """For the Sources panel and search: the same answer about each linked passage as in ``citation_check``."""
    if not links:
        return {}
    if revision.document.format == WorkingDocument.Format.DOCX:
        # The usual case, every passage as it was inserted, needs the saved words only, not the Word file.
        originals, words = [read(link.original_quote) for link in links], read(revision.text)
        if all(not o.word_count or places(o, words) for o in originals):
            return {link.id: Use(SAME if o.word_count else NO_TEXT) for link, o in zip(links, originals, strict=True)}
    draft = cited_text.of_revision(revision, revision.document.format)
    return uses(draft, links, cited_pages(revision.document.proceeding, links))


def newer_versions(proceeding, links: list) -> dict[int, int]:
    """{link id: number of the newest version that opens here}, for links to an earlier one."""
    items = {link.version.evidence_item_id for link in links}
    newest: dict[int, int] = {}
    if items:
        for item, number in scope.all_visible_versions(proceeding).filter(evidence_item_id__in=items).values_list(
                "evidence_item_id", "number"):
            newest[item] = max(number, newest.get(item, 0))
    return {link.id: n for link in links if (n := newest.get(link.version.evidence_item_id, 0)) > link.version.number}

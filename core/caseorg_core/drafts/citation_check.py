"""The citation check of a saved draft: does each place that names a source open, and are its quoted words the same?

It compares words. It never says that a source proves a sentence, and "checked" never means that a person checked.
Nothing is stored: the answer is worked out from the saved revision, its links and the source text, with permissions
read at the time of asking (documents.scope, review.policy, drafts.policy).

A citation is one place in the text: a linked passage that is still there, a link or label that names a file of the
case, the marker ``[source needed]``, or a quotation of six words or more that has no source (only in a draft that has
one of the others). A passage and the label beside it are one citation. Headings are not counted. Each citation has one
state, the worst that applies, so the counts always add up to the total.

Reasons (``reason``), by state; the screen puts them into words
- checked: ``same_words``; ``marked_changes`` (``left_out``, ``in_brackets``); ``found`` (the place opens, there is no
  quotation to compare); ``short_words`` (a few words in quotation marks are not there: a name or a term, not judged)
- to_check: ``negation_left_out``; ``newer_version`` (``newer``: its number and whether the words are there too);
  ``read_again``; ``page_missing``; ``does_not_open``; ``no_text``; ``not_compared`` (a limit was reached);
  ``quote_not_found`` (six quoted words or more that are not close to anything in the source);
  ``notes`` (what ``citation_readers`` says about a case or section, in ``notes``); ``place_unsure`` (the words are in
  the source, but the app cannot tell whether at the place cited);
  ``source_unavailable`` (once, without a label or a number, when the draft's use was approved all the same)
- needs_source: ``marker``; ``no_source``
- mismatch: ``changed_words`` (``diff``); ``other_page`` (``found_page``, ``found_place``)

Cases and legislation are read by the module that knows them (``citation_readers``, ``citation_others``). Web pages are not
counted, but words beside a link to one are not "without a source".
"""

from __future__ import annotations

import re

from caseorg_core.citations import review_state
from caseorg_core.citations.quote_compare import ABSENT, CHANGED, Comparison, compare, read
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy as review_policy

from . import cited_text, passages, policy
from .citation_others import MIN_QUOTED_WORDS, Others
from .citation_rows import CHECKED, MISMATCH, NEEDS_SOURCE, TO_CHECK, Row, Shown
from .citation_sources import Sources, Version
from .cited_text import ITEM, MARKER, DraftText, Mention, Quotation
from .models import WorkingDocument, WorkingRevision

MAX_CITATIONS = 500
MIN_JUDGED_WORDS = 3
MAX_CITATION_LINE = 160  # characters; a longer paragraph after a quotation is not its citation line

_SENTENCE_END = re.compile(r"[.!?。]\s")
_CITING_START = re.compile(r"^[\s>]*[—–\-(\[]")


def check(user, proceeding, revision: WorkingRevision) -> dict:
    head = {"revision": revision.number}
    ev = policy.Evaluator(user, proceeding)
    sources = ev.source_versions(revision)
    blocked = _blocked(user, proceeding, revision, ev, sources)
    if blocked is None:
        return {**head, "state": "withheld", "total": None, "counts": None, "scanned": None, "rows": [], "unused": [],
                "truncated": False}
    return {**head, "state": "ok", **_Check(user, proceeding, revision, blocked).run()}


def judged(user, proceeding, revision: WorkingRevision) -> _Check | None:
    """The same check with its rows as they were worked out, for ``citation_fix``; None when the draft is withheld."""
    ev = policy.Evaluator(user, proceeding)
    blocked = _blocked(user, proceeding, revision, ev, ev.source_versions(revision))
    if blocked is None:
        return None
    done = _Check(user, proceeding, revision, blocked)
    done.run()
    return done


def _blocked(user, proceeding, revision, ev, sources) -> list[DocumentVersion] | None:
    """Sources not available here although the draft's use was approved; None when the draft is withheld."""
    if revision.document.proceeding_id != proceeding.id or not getattr(user, "is_authenticated", False):
        return None
    wanted = {v.id for v in sources}
    if not wanted or wanted == set(review_policy.readable_versions(
            user, proceeding, DocumentVersion.objects.filter(pk__in=wanted), review_policy.UI
    ).values_list("pk", flat=True)):
        return []
    decision = ev.evaluate(revision, policy.UI)
    return [s.version for s in decision.blocked] if decision.allowed else None


class _Check(Others, Shown):
    def __init__(self, user, proceeding, revision: WorkingRevision, blocked: list[DocumentVersion]):
        self.user = user
        self.proceeding = proceeding
        self.code = proceeding.code
        self.word = revision.document.format == WorkingDocument.Format.DOCX
        self.draft: DraftText = cited_text.of_revision(revision, revision.document.format)
        links = list(revision.links.select_related("version__evidence_item", "anchor__version").order_by("position"))
        hidden = {v.id for v in blocked}
        self.hidden_labels = {v.evidence_item.label for v in blocked}
        self.uses = passages.uses(self.draft, links, passages.cited_pages(proceeding, links))
        self.hidden = [link for link in links if link.version_id in hidden]
        self.links = [link for link in links if link.version_id not in hidden]
        self.any_hidden = bool(blocked)
        self.sources = Sources(
            proceeding, labels={m.label for m in self.draft.mentions if m.kind == ITEM} - self.hidden_labels,
            item_ids={link.version.evidence_item_id for link in self.links},
        )
        self.claimed: set[int] = set()  # quotations that are linked passages
        self.rows: list[Row] = []
        self.row_of: dict[int, Row] = {}  # by id of the reference to a file
        self.passage_of: dict[int, Row] = {}  # by number of the quotation
        self.elsewhere: set[int] = set()  # quotations found in a second source named beside them

    # ---- the whole

    def run(self) -> dict:
        mentions = [m for m in self.draft.mentions if m.kind != ITEM or self._counts(m)]
        beside = self._pair(mentions)
        answers = self._ask(self.user, mentions, beside)
        merged = self._passages(mentions, beside)
        self._markers(mentions)
        self._mentions([m for m in mentions if m.kind == ITEM and id(m) not in merged], beside)
        self._others(mentions, beside, answers)
        self._newer_versions()
        if self.any_hidden:
            self.rows.append(Row("unavailable", (len(self.draft.paragraphs), 0), TO_CHECK, "source_unavailable"))
        if self.rows:
            for i, q in enumerate(self.draft.quotations):
                if i not in self.claimed and not beside.get(i) and q.words.word_count >= MIN_QUOTED_WORDS:
                    self.rows.append(Row("quotation", (q.paragraph, q.start), NEEDS_SOURCE, "no_source",
                                         {"draft_words": self._joined(q), "quote": q}))
        self.rows.sort(key=lambda r: r.at)
        rows, cut = self.rows[:MAX_CITATIONS], len(self.rows) > MAX_CITATIONS
        self.rows = rows
        self._badges(rows)
        counts = {CHECKED: 0, TO_CHECK: 0, NEEDS_SOURCE: 0, MISMATCH: 0}
        for row in rows:
            counts[row.state] += 1
        return {"total": len(rows), "counts": counts, "scanned": sum(1 for r in rows if r.more.get("scanned")),
                "rows": self._public(rows), "unused": self._unused(), "truncated": cut or self.sources.truncated}

    def _counts(self, m: Mention) -> bool:
        """A label counts when it is a number files get here; a link to a file always does."""
        return m.label in self.hidden_labels or bool(m.code) or self.sources.looks_like_label(m.label)

    # ---- which quotation belongs to which reference

    def _pair(self, mentions: list[Mention]) -> dict[int, list[Mention]]:
        """{number of a quotation: references beside it, the likeliest first}."""
        by_paragraph: dict[int, list[Mention]] = {}
        for m in mentions:
            by_paragraph.setdefault(m.paragraph, []).append(m)
        paragraphs = self.draft.paragraphs
        out = {}
        for i, q in enumerate(self.draft.quotations):
            here = by_paragraph.get(q.last, [])
            after = next((m for m in here if m.start >= (q.start if q.block else q.end)), None)
            before = next((m for m in reversed(here) if m.end <= q.start), None)
            text = paragraphs[q.last].text
            if after and before and _SENTENCE_END.search(text[q.end:after.start]) \
                    and not _SENTENCE_END.search(text[before.end:q.start]):
                after, before = before, after
            found = [m for m in (after, before) if m is not None]
            if not found and q.last + 1 < len(paragraphs) and not paragraphs[q.last + 1].quoted:
                line = paragraphs[q.last + 1]
                if not line.heading and len(line.text) <= MAX_CITATION_LINE and _CITING_START.match(line.text):
                    found = by_paragraph.get(q.last + 1, [])[:1]
            if not found and q.paragraph and paragraphs[q.paragraph - 1].text.rstrip().endswith(":"):
                found = by_paragraph.get(q.paragraph - 1, [])[-1:]
            if not found:  # the reference is in a footnote; one without a file of the case is still a source
                for n in (n for p in range(q.paragraph, q.last + 1) for n in paragraphs[p].notes):
                    found += by_paragraph.get(n, []) or [Mention(cited_text.OTHER, n, 0, 0, paragraphs[n].text)]
            out[i] = found
        return out

    # ---- linked passages

    def _passages(self, mentions, beside) -> set[int]:
        """Rows for the linked passages in the text. Returns the ids of the references that are part of them."""
        for link in self.hidden:
            self.claimed |= self.uses[link.id].quotations
        again = review_state.read_again(self.proceeding, [
            link.anchor for link in self.links if link.anchor_id and self.uses[link.id].in_text])
        merged: set[int] = set()
        quoted: dict[int, set[int]] = {}
        for i, found in beside.items():
            for m in found[:1]:
                quoted.setdefault(id(m), set()).add(i)
        self._pages_of_passages()
        for link in self.links:
            use = self.uses[link.id]
            if not use.in_text:
                continue
            self.claimed |= use.quotations
            item = self.sources.items.get(link.version.evidence_item_id)
            if item is None:
                continue  # just made unavailable; the next check says so
            pages = _span(link.page_start, link.page_end)
            # The place shown comes first: its reference is the one that belongs to this row.
            order = sorted(use.quotations, key=lambda i: (self.draft.quotations[i].paragraph != use.paragraphs[0], i))
            near = [m for i in order for m in beside.get(i, [])[:1]]
            near += [m for m in mentions if use.paragraphs[0] <= m.paragraph <= use.paragraphs[1]]
            label = next((m for m in near if m.kind == ITEM and id(m) not in merged
                          and self.sources.item(m.label) is item and m.version in (None, link.version.number)
                          and quoted.get(id(m), set()) <= use.quotations  # else it also vouches for other words
                          and (not m.pages or not pages or set(m.pages) <= set(pages))), None)
            row = Row("passage", (use.paragraphs[0], 0), more={
                "item": item, "version": item.versions.get(link.version.number), "link": link, "page": link.page_start,
                "draft_words": use.draft_words, "scanned": link.origin in ("ocr", "mixed"),
                "quote": self.draft.quotations[use.judged] if use.judged is not None else None})
            if label is not None:
                merged.add(id(label))
                self.row_of[id(label)] = row
            self.passage_of |= dict.fromkeys(use.quotations, row)
            state, reason, more = _meaning(use.comparison)
            row.judge(state, reason, **more)
            if link.anchor_id in again or self._page_reads_differently(link):
                row.judge(TO_CHECK, "read_again")
            self.rows.append(row)
        return merged

    def _pages_of_passages(self) -> None:
        """Whole pages have no passage to follow, so their words are looked for in today's reading."""
        self.sources.read_pages({
            (v.run_id, n) for link in self.links if (v := self._today(link))
            for n in _span(link.page_start, link.page_end)
        })

    def _today(self, link) -> Version | None:
        """The version a whole-page link cites, when its text was read again since."""
        if link.anchor_id or not link.run_id or not link.page_start or not self.uses[link.id].in_text:
            return None
        item = self.sources.items.get(link.version.evidence_item_id)
        version = item.versions.get(link.version.number) if item else None
        return version if version and version.run_id and version.run_id != link.run_id else None

    def _page_reads_differently(self, link) -> bool:
        version = self._today(link)
        if version is None:
            return False
        words = self.sources.words(version.run_id, tuple(_span(link.page_start, link.page_end)))
        return not compare(self.uses[link.id].draft_words, words).matched

    # ---- links and labels

    def _markers(self, mentions: list[Mention]) -> None:
        self.rows += [Row("marker", (m.paragraph, m.start), NEEDS_SOURCE, "marker", {"find": m.text, "mention": m})
                      for m in mentions
                      if m.kind == MARKER]

    def _mentions(self, mentions: list[Mention], beside: dict[int, list[Mention]]) -> None:
        quoted: dict[int, list[int]] = {}
        second: dict[int, list[int]] = {}
        for i, found in beside.items():
            for k, m in enumerate(found):
                (quoted if k == 0 else second).setdefault(id(m), []).append(i)
        work = []
        for m in mentions:
            if m.label in self.hidden_labels:
                continue  # part of the one "a source is no longer available"
            row = Row("link" if m.code else "label", (m.paragraph, m.start), more={
                "text": m.text, "find": m.text, "mention": m, "alone": len(quoted.get(id(m), [])) == 1})
            self.rows.append(row)
            self.row_of[id(m)] = row
            item = self.sources.item(m.label) if m.code in ("", self.code) else None
            version = item and (item.versions.get(m.version) if m.version else item.newest)
            if not version:
                row.judge(TO_CHECK, "does_not_open")
                continue
            row.more.update(item=item, version=version, page=m.pages[0] if m.pages else None,
                            last_page=m.pages[-1] if m.pages else None, asked=m.version)
            work.append((row, m, version))
        self.sources.read_pages({(v.run_id, p) for _, m, v in work if v.run_id for p in m.pages})
        self.sources.read_whole({v.run_id for _, m, v in work if not m.pages and quoted.get(id(m))})
        judged = [(row, m, v, [(i, self._look(i, m, v)) for i in quoted.get(id(m), [])]) for row, m, v in work]
        # Only what is not on the pages cited is looked for in the rest of the file.
        self.sources.read_whole({v.run_id for _, m, v, found in judged for _, c in found if m.pages and not c.matched})
        self.elsewhere |= {i for _, m, v, _ in judged for i in second.get(id(m), []) if self._look(i, m, v).matched}
        for row, m, version, found in judged:
            self._place(row, m, version)
            for i, comparison in found:
                if comparison.result != ABSENT or i not in self.elsewhere:
                    self._quotation(row, self.draft.quotations[i], m, version, comparison)

    def _look(self, i: int, m: Mention, version: Version) -> Comparison:
        words = self.draft.quotations[i].words
        if m.pages:
            return compare(words, self.sources.words(version.run_id, m.pages))
        whole = self.sources.whole(version.run_id)
        return whole.look(words)[0] if whole else Comparison(ABSENT)

    def _place(self, row: Row, m: Mention, version: Version) -> None:
        pages = [self.sources.page(version.run_id, p) for p in m.pages]
        row.more["scanned"] = any(p is not None and p.scanned for p in pages)
        missing = [p for p, page in zip(m.pages, pages, strict=True)
                   if page is None and not 1 <= p <= (version.page_count or 0)]
        if missing and version.run_id is None:
            row.judge(TO_CHECK, "no_text")
        elif missing:
            row.judge(TO_CHECK, "not_compared" if self.sources.truncated else "page_missing")

    def _quotation(self, row: Row, q: Quotation, m: Mention, version: Version, found: Comparison) -> None:
        whole = self.sources.whole(version.run_id)
        if not found.matched and whole is None:
            self._no_text(row, q, "not_compared" if version.run_id else "no_text")
            return
        page = None
        if not found.matched and m.pages:
            other, first, last, _ = whole.look(q.words)
            on_page = first is None or bool(set(m.pages) & set(range(first, last + 1)))
            if other.matched and not on_page:
                row.judge(MISMATCH, "other_page", found_page=first, found_last=last, draft_words=self._joined(q),
                          source_words=other.source_words)
                return
            if other.matched or found.result != CHANGED:
                found = other  # it goes on to the next page, or its nearest wording is on another page
                page = None if on_page else first
        if found.matched and not m.pages:
            row.more["scanned"] = whole.look(q.words)[3]
        self._judge_words(row, q, found, found_page=page)

    def _no_text(self, row: Row, q: Quotation, reason: str = "no_text") -> None:
        row.judge(TO_CHECK, reason, draft_words=self._joined(q))

    def _judge_words(self, row: Row, q: Quotation, found: Comparison, **where) -> None:
        words, shown = q.words.word_count, self._joined(q)
        if found.result == ABSENT and words >= MIN_QUOTED_WORDS:
            row.judge(TO_CHECK, "quote_not_found", draft_words=shown)
        elif found.result == ABSENT or (found.result == CHANGED and words < MIN_JUDGED_WORDS):
            row.judge(CHECKED, "short_words", draft_words=shown)
        else:
            state, reason, more = _meaning(found)
            row.judge(state, reason, draft_words=shown, quote=q, **where, **more)

    @staticmethod
    def _joined(q: Quotation) -> str:
        return " ".join(cited_text.plain_line(p) for p in q.parts if p.strip())

    # ---- newer versions

    def _newer_versions(self) -> None:
        """Compared with the version cited; a newer one is only pointed out, never followed."""
        work = []
        for row in self.rows:
            version, item = row.more.get("version"), row.more.get("item")
            cited = row.more.get("asked") or (row.more["link"].version.number if "link" in row.more else None)
            if item is not None and version is not None and cited and item.newest.number > cited:
                work.append((row, item.newest))
        self.sources.read_whole({newest.run_id for row, newest in work if row.more.get("draft_words")})
        for row, newest in work:
            words, whole = row.more.get("draft_words"), self.sources.whole(newest.run_id)
            same = whole.look(read(words))[0].matched if words and whole else None
            row.more["newer"] = {"version": newest.number, "same_words": same}
            row.judge(TO_CHECK, "newer_version")


def _meaning(found: Comparison) -> tuple[str, str, dict]:
    """The verdict on quoted words that were found, the same or changed."""
    more = {"source_words": found.source_words, "diff": found.parts, "left_out": list(found.left_out),
            "in_brackets": found.in_brackets, "negation": found.hides_negation}
    if found.result == CHANGED:
        return MISMATCH, "changed_words", more
    if found.hides_negation:
        return TO_CHECK, "negation_left_out", more
    return CHECKED, "marked_changes" if found.left_out or found.in_brackets else "same_words", more


def _span(start: int | None, end: int | None) -> list[int]:
    return list(range(start, (end or start) + 1)) if start else []

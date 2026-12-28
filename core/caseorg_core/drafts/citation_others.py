"""The part of the citation check for sources that are not files of the case (``citation_readers``), such as the law.

A case with a saved copy can be cited three ways in one place: a link to the case, the label of the copy, and a passage
taken from it. That is one citation, with the worst of what was found.
"""

from __future__ import annotations

import re

from caseorg_core.citations.quote_compare import ABSENT

from . import citation_readers
from .citation_readers import Answer, Reference
from .citation_rows import MISMATCH, TO_CHECK, Row
from .cited_text import ITEM, OTHER, Mention

MIN_QUOTED_WORDS = 6
_BETWEEN = re.compile(r"[\s,;:()\[\]—–-]*")  # nothing but this between two names of the same source


class Others:
    """Expects ``draft``, ``rows``, ``row_of``, ``passage_of``, ``elsewhere`` and ``_judge_words`` of the check."""

    def _ask(self, user, mentions: list[Mention], beside: dict[int, list[Mention]]) -> dict[int, Answer]:
        """{id of a reference: what its reader says}. Also notes which quotations it holds."""
        wanted = [m for m in mentions if m.kind == OTHER and m.href]
        self.asked: dict[int, list[int]] = {id(m): [] for m in wanted}
        for i, found in beside.items():
            for m in found:
                if id(m) in self.asked:
                    self.asked[id(m)].append(i)
        quotations = self.draft.quotations
        answers = citation_readers.read(user, self.proceeding, [
            Reference(m.href, m.text, [quotations[i].words for i in self.asked[id(m)]]) for m in wanted])
        out = {id(m): a for m, a in zip(wanted, answers, strict=True) if a is not None}
        for key, answer in out.items():
            self.elsewhere |= {i for i, look in zip(self.asked[key], answer.looks, strict=True)
                               if look.found is not None and look.found.matched}
        return out

    def _others(self, mentions: list[Mention], beside: dict[int, list[Mention]], answers: dict[int, Answer]) -> None:
        for m in mentions:
            if (answer := answers.get(id(m))) is None:
                continue
            row = Row(answer.kind, (m.paragraph, m.start), more={
                "text": answer.label, "find": m.text, "place": answer.place, "url": answer.open_url, "notes": answer.notes})
            self._judge_other(row, m, answer, beside)
            same = self._same_citation(m, mentions, answer)
            if same is None:
                self.rows.append(row)
            else:
                same.judge(row.state, row.reason, **{
                    k: v for k, v in row.more.items() if k not in ("text", "find", "place", "url", "notes")})
                same.more.update(notes=answer.notes, cited_as=answer.label, cited_url=answer.open_url)

    def _judge_other(self, row: Row, m: Mention, answer: Answer, beside) -> None:
        if not answer.opens:
            row.judge(TO_CHECK, "does_not_open")
            return
        if answer.look_at:
            row.judge(TO_CHECK, "notes")
        for i, look in zip(self.asked[id(m)], answer.looks, strict=True):
            if beside[i][0] is not m:
                continue  # it belongs to the other reference beside it
            q = self.draft.quotations[i]
            if i in self.elsewhere and (look.found is None or look.found.result == ABSENT):
                continue
            if look.found is None:
                if q.words.word_count >= MIN_QUOTED_WORDS:  # fewer may be a name or a term
                    self._no_text(row, q)
                continue
            row.more["scanned"] = row.more.get("scanned") or look.scanned
            if look.problem == citation_readers.OTHER_PLACE:
                row.judge(MISMATCH, "other_page", found_place=look.place, draft_words=self._joined(q),
                          source_words=look.found.source_words)
                continue
            self._judge_words(row, q, look.found, found_place=look.place)
            if look.problem == citation_readers.PLACE_UNSURE:
                row.judge(TO_CHECK, "place_unsure", draft_words=self._joined(q))

    def _same_citation(self, m: Mention, mentions: list[Mention], answer: Answer) -> Row | None:
        """The row of the copy's label or passage in the same place, when this reference is about the same source."""
        if answer.item_id is None:
            return None
        text = self.draft.paragraphs[m.paragraph].text
        near = []
        for other in mentions:
            if other.kind == ITEM and other.paragraph == m.paragraph and id(other) in self.row_of:
                a, b = sorted((m, other), key=lambda x: x.start)
                if _BETWEEN.fullmatch(text[a.end:b.start]):
                    near.append(self.row_of[id(other)])
        near += [self.passage_of[i] for i in self.asked[id(m)] if i in self.passage_of]
        return next((r for r in near if r.more.get("item") and r.more["item"].id == answer.item_id), None)

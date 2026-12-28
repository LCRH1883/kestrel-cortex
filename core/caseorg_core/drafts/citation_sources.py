"""The files a draft names, read for the citation check: which open here, their versions, pages and words.

Everything goes through ``documents.scope`` for this case at the time of asking, in bulk: the number of queries does not
grow with the number of citations. A label that is unknown and one that is not allowed here are the same: not found.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.db.models import Q

from caseorg_core.citations.quote_compare import ELLIPSIS, Comparison, Words, compare, read
from caseorg_core.citations.services import current_ready_runs
from caseorg_core.documents import numbering, scope
from caseorg_core.documents.models import NumberPrefix
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy as review_policy
from caseorg_core.review.models import PrivilegeAssessment

MAX_CHARS = 5_000_000
NEAR_PAGES = 2  # with the pages before and after each, compared closely when a quotation is looked for in a whole file


@dataclass
class Version:
    id: int
    number: int
    kind: str
    blob_id: int
    run_id: int | None = None
    page_count: int | None = None


@dataclass
class Item:
    id: int
    label: str
    title: str
    versions: dict[int, Version] = field(default_factory=dict)  # those that open here, by number

    @property
    def newest(self) -> Version | None:
        return self.versions[max(self.versions)] if self.versions else None


@dataclass
class Page:
    text: str
    scanned: bool


class Whole:
    """All the text of one reading. Only the pages that hold many of a quotation's words are compared closely, so a
    long file costs little."""

    def __init__(self, blocks: list[tuple[int | None, bool, str]]):
        self.blocks = blocks
        self._plain: list[str] | None = None
        self._words: dict[tuple[int, ...], tuple[Words, list[int]]] = {}

    def _near(self, quotation: Words) -> tuple[int, ...]:
        if ELLIPSIS in quotation.index or quotation.paragraph_breaks:
            return tuple(range(len(self.blocks)))  # what was left out may lie on the pages between
        if self._plain is None:
            self._plain = [text.casefold() for _, _, text in self.blocks]
        # A quotation may run over a page break, and a word may be split or misread: a third of the words will do.
        wanted = {quotation.words[i] for i in quotation.plain}
        held = [{w for w in wanted if w in text} for text in self._plain]
        pages_with = Counter(w for words in held for w in words)
        # A word that few pages have says more about the place than one that stands on every page.
        weight = {i: sum(1 / pages_with[w] for w in words) for i, words in enumerate(held)
                  if len(words) * 3 >= len(wanted)}
        best = sorted(weight, key=lambda i: (-weight[i], i))[:NEAR_PAGES]
        return tuple(sorted({n for i in best for n in (i - 1, i, i + 1) if 0 <= n < len(self.blocks)}))

    def look(self, quotation: Words) -> tuple[Comparison, int | None, int | None, bool]:
        """(what was found, its first and last page, whether that page was read from a scan)"""
        near = self._near(quotation)
        if near not in self._words:
            texts: list[str] = []
            where: list[int] = []
            for k, i in enumerate(near):
                if k and near[k - 1] != i - 1:
                    texts.append("¶")  # these pages do not follow each other, so no quotation runs across
                    where.append(i)
                texts.append(self.blocks[i][2])
                where.append(i)
            self._words[near] = read(texts), where
        words, where = self._words[near]
        found = compare(quotation, words)
        if found.start < 0:
            return found, None, None, False
        first, last = (self.blocks[where[words.part_of(at)]] for at in (found.start, max(found.start, found.end - 1)))
        return found, first[0], last[0], first[1] or last[1]


class Sources:
    def __init__(self, proceeding, *, labels: set[str], item_ids: set[int]):
        self.proceeding = proceeding
        self.items: dict[int, Item] = {}
        self.by_label: dict[str, int] = {}
        self._pages: dict[tuple[int, int], Page] = {}
        self._words: dict[tuple, Words] = {}
        self._whole: dict[int, Whole] = {}
        self._left = MAX_CHARS
        self.truncated = False
        self._find(labels, item_ids)
        self.prefixes = self._prefixes() if labels - self.by_label.keys() else set()

    # ---- which files

    def _find(self, labels: set[str], item_ids: set[int]) -> None:
        if not labels and not item_ids:
            return
        visible = scope.visible_items(self.proceeding)
        # The case's own items last, so they win over a shared one with the same number; a current number wins over
        # an earlier one. The same rule as scope.named_item.
        rows = scope.own_first(visible.filter(
            Q(label__in=labels) | Q(label_aliases__label__in=labels) | Q(pk__in=item_ids)), self.proceeding).reverse()
        earlier: dict[str, int] = {}
        for pk, label, title, alias in rows.values_list("pk", "label", "title", "label_aliases__label"):
            self.items.setdefault(pk, Item(pk, label, title))
            if label in labels:
                self.by_label[label] = pk
            if alias in labels:
                earlier[alias] = pk
        self.by_label = {**earlier, **self.by_label}
        versions = {}
        for pk, item, number, kind, blob in (scope.all_visible_versions(self.proceeding)
                                             .filter(evidence_item_id__in=self.items)
                                             .values_list("pk", "evidence_item_id", "number", "kind", "blob_id")):
            versions[pk] = self.items[item].versions[number] = Version(pk, number, kind, blob)
        for run in current_ready_runs(set(versions)).only("pk", "version_id", "page_count"):
            versions[run.version_id].run_id = run.pk
            versions[run.version_id].page_count = run.page_count

    @staticmethod
    def _prefixes() -> set[str]:
        """The prefixes this installation numbers files with: "EV-0099" is a wrong label, "ISO-9001" is not a label."""
        own = dict(NumberPrefix.objects.values_list("area", "prefix"))
        return {own.get(a.slug) or a.default_prefix for a in numbering.areas()} | {
            a.default_prefix for a in numbering.areas()}

    def item(self, label: str) -> Item | None:
        return self.items.get(self.by_label.get(label, 0))

    def looks_like_label(self, label: str) -> bool:
        return label in self.by_label or label.rpartition("-")[0] + "-" in self.prefixes

    def not_for_court(self, wanted: set[tuple[int, int]]) -> set[tuple[int, int]]:
        """Of these (item id, version id) pairs, those the person keeps out of court. For the badge only: what may be
        shared is asked of review.policy."""
        blobs = {v.id: v.blob_id for item in self.items.values() for v in item.versions.values()}
        out = set()
        for item, copy, blob, version in review_policy.current_assessments().filter(
            Q(proceeding__isnull=True) | Q(proceeding=self.proceeding), state__in=PrivilegeAssessment.HOLDING,
            item_id__in={i for i, _ in wanted},
        ).values_list("item_id", "acquisition_id", "acquisition__blob_id", "version_id"):
            out |= {(i, v) for i, v in wanted if i == item and version in (None, v)
                    and (copy is None or blob == blobs.get(v))}
        return out

    # ---- their words

    def read_pages(self, wanted: set[tuple[int, int]]) -> None:
        """Load single pages: (run id, page) pairs."""
        wanted = wanted - self._pages.keys()
        if not wanted:
            return
        rows = SourceBlock.objects.filter(run_id__in={r for r, _ in wanted}, page__in={p for _, p in wanted})
        for run, page, origin, text in rows.order_by("run_id", "order").values_list("run_id", "page", "origin", "text"):
            if (run, page) not in wanted or not self._spend(text):
                continue
            before = self._pages.get((run, page))
            scanned = origin == SourceBlock.Origin.OCR
            self._pages[run, page] = Page(f"{before.text}\n{text}" if before else text,
                                          scanned or bool(before and before.scanned))

    def read_whole(self, runs: set[int]) -> None:
        """Load all the words of these readings."""
        runs = {r for r in runs if r} - self._whole.keys()
        if not runs:
            return
        blocks: dict[int, list] = defaultdict(list)
        cut: set[int] = set()
        rows = SourceBlock.objects.filter(run_id__in=runs).order_by("run_id", "order")
        for run, page, origin, text in rows.values_list("run_id", "page", "origin", "text").iterator():
            if not self._spend(text):
                cut.add(run)
                continue
            blocks[run].append((page, origin == SourceBlock.Origin.OCR, text))
        for run in runs - cut:
            # A Word file's reading holds its pages and, for search, the same words again by section.
            found = [b for b in blocks[run] if b[0] is not None] or blocks[run]
            self._whole[run] = Whole(found)

    def _spend(self, text: str) -> bool:
        if len(text) > self._left:
            self.truncated = True
            return False
        self._left -= len(text)
        return True

    def page(self, run_id: int | None, page: int) -> Page | None:
        return self._pages.get((run_id, page))

    def words(self, run_id: int, pages: tuple[int, ...]) -> Words:
        key = (run_id, pages)
        if key not in self._words:
            self._words[key] = read([self._pages[run_id, p].text for p in pages if (run_id, p) in self._pages])
        return self._words[key]

    def whole(self, run_id: int | None) -> Whole | None:
        return self._whole.get(run_id)

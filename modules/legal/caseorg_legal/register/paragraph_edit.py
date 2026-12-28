"""Hand corrections to a registered pleading's paragraphs, for when extraction or OCR got them wrong.

Insert (in PDF order), split, merge, move, indent/outdent, relabel, headings, page corrections,
numbering style per Part, and delete. Every change:
- keeps the paragraphs in document order (`order` = 1..N);
- recalculates labels forward from the paragraph that changed (paragraph_numbering);
- records the label changes in the activity log;
- can run as a dry run that reports the label changes and saves nothing.

Deleting a paragraph moves its allegation links, responses and relief items to the paragraph
above (or below, when it was first), so no link is lost.
"""

import uuid

from django.db import transaction
from django.db.models import CharField, Value
from django.db.models.functions import Cast, Concat
from django.http import Http404

from caseorg_core import audit

from . import paragraph_marks as marks_mod
from . import paragraph_numbering as numbering
from . import paragraph_pages as pages_mod
from .models import (
    ParagraphAnchor,
    ParagraphClaimLink,
    ParagraphFactLink,
    ParagraphMapping,
    ResponseMatch,
)
from .visibility import visible_family_versions

RENUMBERED = "register.paragraphs_renumbered"
EDITABLE_FIELDS = [
    "part", "kind", "level", "label", "label_pinned", "source_label", "order", "text", "corrected_text",
    "anchor", "pleading_paragraph", "page", "page_end", "page_manual", "source_offset", "page_spans",
    "marks", "left_out",
]
LEFT_OUT = "register.paragraph_left_out"
STRUCK = "register.paragraph_struck"


class Edit:
    """One change to a version's paragraphs, worked on in memory and saved by `finish`."""

    def __init__(self, proceeding, family_id: int, version_id: int, actor):
        dfv = (
            visible_family_versions(proceeding).select_for_update()
            .filter(family_id=family_id, id=version_id)
            .first()
        )
        if dfv is None:
            raise Http404("Document version not found.")
        self.proceeding, self.dfv, self.actor = proceeding, dfv, actor
        self.paras: list[ParagraphAnchor] = list(dfv.paragraphs.order_by("order", "id"))
        self.starts: list[tuple[str, int]] = []
        self.deleted: list[ParagraphAnchor] = []
        self.notes: list[tuple[str, ParagraphAnchor, dict]] = []  # activity-log entries for hand marks

    # ---- lookups -------------------------------------------------------------------------
    def get(self, paragraph_id: int) -> ParagraphAnchor:
        for p in self.paras:
            if p.id == paragraph_id:
                return p
        raise Http404("Paragraph not found.")

    def index(self, p: ParagraphAnchor) -> int:
        return next(i for i, q in enumerate(self.paras) if q is p)

    def pos_in_part(self, p: ParagraphAnchor) -> int:
        return [q for q in self.paras if q.part == p.part].index(p)

    def renumber_from(self, p: ParagraphAnchor) -> None:
        self.starts.append((p.part, self.pos_in_part(p)))

    def page_text(self) -> list[tuple[int, str]]:
        """Stored page text through the evidence scope; [] for paper-only versions or text not ready."""
        from .paragraph_detect import version_pages

        if not hasattr(self, "_pages"):
            try:
                self._pages = version_pages(self.proceeding, self.dfv.family_id, self.dfv.id)[1]
            except (ValueError, Http404):
                self._pages = []
        return self._pages

    def ensure_spans(self, *paras: ParagraphAnchor) -> None:
        """Find legacy paragraphs (no spans yet) in the page text so their pages can follow a split or merge."""
        if any(not p.page_spans for p in paras) and self.page_text():
            pages_mod.locate(self.paras, self.page_text())

    # ---- operations ----------------------------------------------------------------------
    def insert(self, fields: dict, *, after: ParagraphAnchor | None = None, at_start: bool = False,
               position: tuple[int, int | None] | None = None) -> ParagraphAnchor:
        if at_start:
            idx = 0
        elif after is not None:
            idx = self.index(after) + 1
        elif position is not None:
            idx = self._index_for_position(*position)
        else:
            idx = len(self.paras)
        prev = self.paras[idx - 1] if idx > 0 else None
        nxt = self.paras[idx] if idx < len(self.paras) else None
        part = fields.pop("part", None)
        if part is None:
            part = prev.part if prev else (nxt.part if nxt else "")
        label = (fields.pop("label", "") or "").strip()
        p = ParagraphAnchor(
            family_version=self.dfv, part=part, label=self._temp_label(), created_by=self.actor, **fields
        )
        if p.page and not p.page_spans:
            p.page_spans = [[0, p.page]]
        p.save()
        if label:
            # Saved with a temporary label first; the typed label is applied when the edit is saved.
            p.label, p.label_pinned = label[:30], True
        self.paras.insert(idx, p)
        self.renumber_from(p)
        return p

    def _index_for_position(self, page: int, offset: int | None) -> int:
        """Just after the last paragraph that starts at or before (page, offset) in the PDF.

        A paragraph without a known offset (typed by hand, or older data) is taken to start just after
        the paragraph before it on the same page, never at the top of the page.
        """
        key = (page, offset if offset is not None else -1)
        if not any(p.page for p in self.paras):
            return len(self.paras)  # nothing has a page to compare with: add at the end
        idx, last = 0, (0, -1)
        for i, p in enumerate(self.paras):
            if p.page is None:
                continue
            if p.source_offset is not None:
                here = (p.page, p.source_offset)
            else:
                here = last if last[0] == p.page else (p.page, -1)
            last = max(last, here)
            if here <= key:
                idx = i + 1
        return idx

    def split(self, p: ParagraphAnchor, offsets: list[int]) -> list[ParagraphAnchor]:
        text = p.text
        cuts = sorted({o for o in offsets if 0 < o < len(text)})
        if not cuts:
            raise ValueError("Choose a point inside the paragraph text to split it.")
        self.ensure_spans(p)
        bounds = [0, *cuts, len(text)]
        pieces = []
        for a, b in zip(bounds, bounds[1:]):
            raw = text[a:b]
            body = raw.strip()
            if body:
                pieces.append((a, b, raw, body))
        if len(pieces) < 2:
            raise ValueError("Each part of a split needs some text.")
        spans, fallback = p.page_spans, p.page
        whole = p.marks
        made: list[ParagraphAnchor] = []
        prev = p
        for n, (a, b, raw, body) in enumerate(pieces):
            lead = len(raw) - len(raw.lstrip())
            level, printed, rest = (None, "", body)
            if n > 0:
                level, printed, rest = numbering.guess_level_and_label(body, prev.level, prev.label)
            dropped = lead + (body.find(rest) if rest and printed else 0)
            piece_spans = pages_mod.slice_spans(spans, a, b, fallback, shift=dropped)
            piece_marks = marks_mod.sliced(whole, a, b, dropped, first=n == 0)
            if n == 0:
                p.text = rest
                p.marks = piece_marks
                p.page_spans = piece_spans
                pages_mod.apply_spans(p)
                continue
            new = ParagraphAnchor(
                family_version=self.dfv, part=p.part, kind=ParagraphAnchor.Kind.PARAGRAPH,
                level=p.level if level is None else level, label=self._temp_label(), source_label=printed,
                text=rest, page_spans=piece_spans, page=pages_mod.page_at(spans, a, fallback), created_by=self.actor,
                source_offset=pages_mod.offset_on_page(spans, a + lead, fallback, p.source_offset),
                marks=piece_marks, left_out=p.left_out,
            )
            pages_mod.apply_spans(new)
            new.save()
            self.paras.insert(self.index(prev) + 1, new)
            made.append(new)
            prev = new
        self.renumber_from(made[0])
        return made

    def merge(self, p: ParagraphAnchor, direction: str) -> ParagraphAnchor:
        i = self.index(p)
        j = i - 1 if direction == "previous" else i + 1
        if not 0 <= j < len(self.paras):
            raise ValueError(f"There is no {'paragraph before' if direction == 'previous' else 'paragraph after'} this one.")
        keep, drop = (self.paras[j], p) if j < i else (p, self.paras[j])
        self.ensure_spans(keep, drop)
        if keep.corrected_text or drop.corrected_text:
            keep.corrected_text = f"{keep.effective_text}\n{drop.effective_text}"
        keep.page_spans = pages_mod.join_spans(keep, drop)
        keep.marks = marks_mod.joined(keep, drop, len(keep.text) + 1)
        keep.text = f"{keep.text}\n{drop.text}".strip()
        last = drop.page_end or drop.page
        if keep.page_manual and last and keep.page and last > keep.page:
            keep.page_end = max(keep.page_end or 0, last)
        pages_mod.apply_spans(keep)
        if keep.kind == ParagraphAnchor.Kind.HEADING and drop.kind != ParagraphAnchor.Kind.HEADING:
            keep.kind, keep.label, keep.level = ParagraphAnchor.Kind.PARAGRAPH, self._temp_label(), drop.level
            self.renumber_from(keep)
        self.delete(drop, into=keep)
        return keep

    def move(self, p: ParagraphAnchor, direction: str) -> None:
        i = self.index(p)
        j = i - 1 if direction == "up" else i + 1
        if not 0 <= j < len(self.paras):
            raise ValueError("The paragraph is already at the " + ("top." if direction == "up" else "end."))
        old_part, old_pos = p.part, self.pos_in_part(p)
        other = self.paras[j]
        if other.part != p.part:
            # Crossing a Part boundary: it becomes the last (or first) paragraph of the neighbouring Part.
            p.part = other.part
            if not p.label_pinned:
                p.label = self._temp_label()
            self.starts.append((old_part, old_pos))
        else:
            self.paras[i], self.paras[j] = other, p
            self.starts.append((old_part, min(old_pos, self.pos_in_part(p))))
        self.renumber_from(p)

    def set_level(self, p: ParagraphAnchor, level: int) -> None:
        prev = self._prev_numbered(p)
        top = 0 if prev is None else min(numbering.MAX_LEVEL, prev.level + 1)
        wanted, level = level, max(0, min(level, top))
        if level == p.level:
            if wanted < level:
                raise ValueError("It is already a main paragraph.")
            raise ValueError(
                "The first paragraph of a Part can't be a sub-paragraph." if prev is None
                else "A paragraph can only be one level below the paragraph above it."
            )
        p.level = level
        p.label_pinned = False
        self.renumber_from(p)

    def set_label(self, p: ParagraphAnchor, label: str | None) -> None:
        label = (label or "").strip()
        if p.kind == ParagraphAnchor.Kind.HEADING:
            raise ValueError("Headings have no number.")
        if len(label) > 30:
            raise ValueError("A paragraph label can be at most 30 characters.")
        p.label_pinned = bool(label)
        if label:
            p.label = label
        self.renumber_from(p)

    def set_part(self, p: ParagraphAnchor, part: str, following: bool = False) -> None:
        part = (part or "").strip()[:80]
        group = [p]
        if following:
            i = self.index(p)
            group += [q for q in self.paras[i + 1:] if q.part == p.part]
        old_part, old_pos = p.part, self.pos_in_part(p)
        for q in group:
            q.part = part
            if q.kind == ParagraphAnchor.Kind.PARAGRAPH and not q.label_pinned:
                q.label = self._temp_label()
        self.starts.append((old_part, old_pos))
        self.renumber_from(p)

    def set_kind(self, p: ParagraphAnchor, kind: str) -> None:
        if kind not in ParagraphAnchor.Kind.values:
            raise ValueError("Unknown paragraph kind.")
        if kind == p.kind:
            return
        p.kind = kind
        p.label = "" if kind == ParagraphAnchor.Kind.HEADING else self._temp_label()
        p.label_pinned = False
        p.level = 0
        self.renumber_from(p)

    def set_page(self, p: ParagraphAnchor, page: int | None) -> None:
        if page is None:
            p.page_manual = False
            self.ensure_spans(p)
            pages_mod.apply_spans(p)
            return
        total = pages_mod.page_count(self.page_text())
        if page < 1 or (total and page > total):
            raise ValueError(f"Page must be between 1 and {total}." if total else "Page must be 1 or more.")
        p.page, p.page_manual = page, True
        if p.page_end and p.page_end <= page:
            p.page_end = None

    def set_left_out(self, p: ParagraphAnchor, left_out: bool) -> None:
        """Keep the row but take it out of the pleading's content (or put it back)."""
        if p.left_out == bool(left_out):
            return
        p.left_out = bool(left_out)
        self.notes.append((LEFT_OUT, p, {"left_out": p.left_out}))

    def set_struck(self, p: ParagraphAnchor, start: int, end: int, struck: bool) -> None:
        """Strike out text[start:end] by hand, or take the strike-out off it."""
        marks_mod.strike(p, start, end, struck)
        self.notes.append((STRUCK, p, {"struck": bool(struck), "from": start, "to": end}))

    def reset_marks(self, p: ParagraphAnchor) -> None:
        """Back to what the PDF prints struck out and underlined."""
        if marks_mod.is_manual(p):
            p.marks = None  # worked out again when the edit is saved
            self.notes.append((STRUCK, p, {"reset": True}))

    def set_style(self, part: str, style: dict) -> None:
        styles = dict(self.dfv.paragraph_styles or {})
        styles[part or ""] = numbering.clean_style(style)
        self.dfv.paragraph_styles = styles
        self.dfv.save(update_fields=["paragraph_styles"])
        self.starts.append((part or "", 0))

    def link_target(self, i: int) -> ParagraphAnchor | None:
        """Where a deleted paragraph's links go: the nearest paragraph above, else below (never a heading)."""
        above = [q for q in reversed(self.paras[:i]) if q.kind != ParagraphAnchor.Kind.HEADING]
        below = [q for q in self.paras[i + 1 :] if q.kind != ParagraphAnchor.Kind.HEADING]
        return (above or below or [None])[0]

    def delete(self, p: ParagraphAnchor, into: ParagraphAnchor | None = None) -> ParagraphAnchor | None:
        i = self.index(p)
        if into is None:
            into = self.link_target(i)
        part, pos = p.part, self.pos_in_part(p)
        if into is None and _has_links(p):
            raise ValueError("This is the only paragraph, so its links have nowhere to move. Unlink them first.")
        if into is not None:
            move_links(p, into)
        self.paras.pop(i)
        self.deleted.append(p)
        self.starts.append((part, pos))
        return into

    # ---- saving --------------------------------------------------------------------------
    def finish(self, dry_run: bool = False, *, reading: marks_mod.Reading | None = None) -> list[dict]:
        """Save everything: document order, renumbered labels, and the activity-log entry."""
        for n, p in enumerate(self.paras, start=1):
            p.order = n
        before = {p.id: p.label for p in self.paras}
        items = [_item(p) for p in self.paras]
        by_id = {it.id: it for it in items}
        starts, rounds = list(self.starts), 0
        while starts and rounds < len(items) + len(self.starts) + 1:
            rounds += 1
            for pid, label in numbering.renumber(items, self.dfv.paragraph_styles, starts.pop(0)).items():
                by_id[pid].label = label
            if not starts:
                # Any paragraph still on a temporary label gets numbered from where it sits.
                starts = [
                    (it.part, [x for x in items if x.part == it.part].index(it))
                    for it in items
                    if it.kind == ParagraphAnchor.Kind.PARAGRAPH and it.label.startswith("~") and not it.pinned
                ][:1]
        for p, it in zip(self.paras, items):
            p.label = it.label
        self._check_unique()
        changes = [
            {"id": p.id, "old": before[p.id], "new": p.label}
            for p in self.paras
            if p.kind == ParagraphAnchor.Kind.PARAGRAPH and before[p.id] != p.label and not before[p.id].startswith("~")
        ]
        for p in self.deleted:
            p.delete()
        marks_mod.refresh(self.proceeding, self.dfv, self.paras, reading=reading)
        # Two steps so swapping labels never trips the "one label per Part" rule.
        ParagraphAnchor.objects.filter(
            id__in=[p.id for p in self.paras], kind=ParagraphAnchor.Kind.PARAGRAPH
        ).update(label=Concat(Value("~"), Cast("id", CharField())))
        ParagraphAnchor.objects.bulk_update(self.paras, EDITABLE_FIELDS)
        for action, p, detail in [] if dry_run else self.notes:
            audit.record(
                self.actor, action, target=("document_version", self.dfv.id, str(self.dfv)),
                proceeding=self.proceeding, detail={"paragraph": p.label or f"#{p.id}", "part": p.part, **detail},
            )
        if changes and not dry_run:
            audit.record(
                self.actor, RENUMBERED, target=("document_version", self.dfv.id, str(self.dfv)),
                proceeding=self.proceeding,
                detail={"changes": [[c["old"], c["new"]] for c in changes[:200]], "count": len(changes)},
            )
        return changes

    def _check_unique(self) -> None:
        seen: dict[tuple[str, str], ParagraphAnchor] = {}
        for p in self.paras:
            if p.kind != ParagraphAnchor.Kind.PARAGRAPH:
                continue
            key = (p.part, p.label)
            if key in seen:
                raise ValueError(f"¶ {p.label} is already used in {p.part or 'this document'}. Choose another label.")
            seen[key] = p

    def _prev_numbered(self, p: ParagraphAnchor) -> ParagraphAnchor | None:
        for q in reversed(self.paras[: self.index(p)]):
            if q.part != p.part:
                return None
            if q.kind == ParagraphAnchor.Kind.PARAGRAPH:
                return q
        return None

    @staticmethod
    def _temp_label() -> str:
        return f"~{uuid.uuid4().hex[:12]}"


def _item(p: ParagraphAnchor) -> numbering.Item:
    return numbering.Item(id=p.id, part=p.part, level=p.level, kind=p.kind, label=p.label, pinned=p.label_pinned)


def _has_links(p: ParagraphAnchor) -> bool:
    return (
        p.claim_links.exists() or p.response_matches.exists() or p.answered_paragraphs.exists()
        or p.relief_items.exists() or p.fact_links.exists()
    )


def move_links(src: ParagraphAnchor, dst: ParagraphAnchor) -> None:
    """Move every link from `src` to `dst`. A link `dst` already has to the same claim or party is kept, with notes joined."""
    note = f"(from ¶ {src.label})" if src.label else "(from a merged paragraph)"
    for link in ParagraphClaimLink.objects.filter(paragraph=src):
        existing = ParagraphClaimLink.objects.filter(paragraph=dst, claim_id=link.claim_id).first()
        if existing:
            if link.note and link.note not in existing.note:
                existing.note = f"{existing.note} {note} {link.note}".strip()[:300]
                existing.save(update_fields=["note"])
            link.delete()
        else:
            link.paragraph = dst
            link.save(update_fields=["paragraph"])
    for link in ParagraphFactLink.objects.filter(paragraph=src):
        if ParagraphFactLink.objects.filter(paragraph=dst, proposition_id=link.proposition_id).exists():
            link.delete()
        else:
            link.paragraph = dst
            link.save(update_fields=["paragraph"])
    for rm in ResponseMatch.objects.filter(source_paragraph=src):
        existing = ResponseMatch.objects.filter(source_paragraph=dst, responding_party_id=rm.responding_party_id).first()
        if existing:
            for field in ("summary", "qualification_text"):
                extra = getattr(rm, field)
                if extra and extra not in getattr(existing, field):
                    setattr(existing, field, f"{getattr(existing, field)}\n{note} {extra}".strip())
            existing.save(update_fields=["summary", "qualification_text"])
            rm.delete()
        else:
            rm.source_paragraph = dst
            rm.save(update_fields=["source_paragraph"])
    ResponseMatch.objects.filter(responding_paragraph=src).update(responding_paragraph=dst)
    src.relief_items.update(source_paragraph=dst)
    ParagraphMapping.objects.filter(old_paragraph=src).update(old_paragraph=dst)
    ParagraphMapping.objects.filter(new_paragraph=src).update(new_paragraph=dst)
    if dst.pleading_paragraph_id is None and src.pleading_paragraph_id:
        dst.pleading_paragraph_id = src.pleading_paragraph_id
    if dst.anchor_id is None and src.anchor_id:
        dst.anchor_id = src.anchor_id


def run(proceeding, family_id: int, version_id: int, actor, change, *, dry_run: bool = False) -> list[dict]:
    """Apply `change(edit)` in one transaction; a dry run reports the label changes and rolls back."""
    with transaction.atomic():
        edit = Edit(proceeding, family_id, version_id, actor)
        change(edit)
        changes = edit.finish(dry_run=dry_run)
        if dry_run:
            transaction.set_rollback(True)
    return changes

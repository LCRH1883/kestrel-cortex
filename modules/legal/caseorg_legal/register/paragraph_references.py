"""Resolve response references in the order and numbering of the visible filed paragraphs."""

from __future__ import annotations

import re
from collections import defaultdict

from .models import ParagraphAnchor
from .paragraph_words import _format_para_locator, _normalize_para_label


class ParagraphIndex:
    """The same printed number may occur in several Parts, versions and supplements."""

    def __init__(self, paragraphs: list[ParagraphAnchor]):
        self.rows = defaultdict(list)
        self.positions = defaultdict(lambda: defaultdict(list))
        self.printed = {}
        parents = {}
        for p in paragraphs:
            group = (p.family_version_id, p.part)
            printed = _normalize_para_label(p.source_label)
            label = _normalize_para_label(p.label)
            level = p.level or 0
            if printed.startswith("(") and level:
                # After a split Word/PDF may supply only "(c)" or "(ii)". Reconstruct
                # it under its printed parent, never under a different, renumbered one.
                parent = parents.get((group, level - 1))
                number = parent + printed if parent else ""
            else:
                number = printed or label
            parents[group, level] = number
            for deeper in range(level + 1, 3):
                parents.pop((group, deeper), None)
            self.printed[id(p)] = number
            self.positions[number][group].append(len(self.rows[group]))
            self.rows[group].append(p)

    def display(self, p: ParagraphAnchor) -> str:
        current = _format_para_locator(p)
        printed = self.printed[id(p)]
        if printed and printed != _normalize_para_label(p.label):
            original = p.source_label.strip()
            shown = original if _normalize_para_label(original) == printed else printed
            return f"{current} (printed ¶ {shown})"
        return current

    def resolve(self, ref: str, part: str | None = None) -> list[ParagraphAnchor]:
        ends = re.split(r"[-–—]", re.sub(r"\s+", "", ref or ""))
        if len(ends) > 2 or any(not 0 < len(label) <= 30 for label in ends):
            return []
        first, last = _normalize_para_label(ends[0]), _normalize_para_label(ends[-1])
        if not first or not last or (first.isdecimal() and last.isdecimal() and int(first) > int(last)):
            return []
        part_re = re.compile(rf"^part\s+{re.escape(part)}\b", re.I) if part else None
        out = []
        for group, starts in self.positions.get(first, {}).items():
            if part_re and not part_re.match((group[1] or "").strip()):
                continue
            rows = self.rows[group]
            if first == last:
                out.extend(rows[i] for i in starts)
                continue
            # Both endpoints must be unique and in order in this Part of this reading.
            stops = self.positions.get(last, {}).get(group, [])
            if len(starts) == len(stops) == 1 and starts[0] < stops[0]:
                out.extend(rows[starts[0]:stops[0] + 1])
        return out

    def ambiguous(self, resolved: list[ParagraphAnchor]) -> bool:
        return (len({(p.family_version_id, p.part) for p in resolved}) != 1
                or len({self.printed[id(p)] for p in resolved}) != len(resolved))

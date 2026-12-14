"""Paragraph labels for a registered pleading: numbering style per Part and automatic renumbering.

A paragraph has a level: 0 main ("7"), 1 sub-paragraph ("7(a)"), 2 sub-sub-paragraph ("7(a)(ii)").
Each Part has a numbering style (main 1 / A / a / I / i; sub (a) / (i) / (1) / (A)) and either
restarts its main numbering or continues from the Part before it.

Labels are worked out from the order and level. A label the user typed in is pinned: it is kept,
and the paragraphs after it count on from it ("8A" → "9", "(c)" → "(d)"). Headings carry no label
and do not take a number. Renumbering runs forward from the paragraph that changed, so the labels
before it are left as they are and seed the count.
"""

import re
from dataclasses import dataclass

MAIN_STYLES = ("1", "A", "a", "I", "i")
SUB_STYLES = ("(a)", "(i)", "(1)", "(A)", "(I)")
DEFAULT_STYLE = {"main": "1", "sub": "(a)", "subsub": "(i)", "restart": True}
MAX_LEVEL = 2
HEADING = "heading"

_ROMAN = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
          (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]
_ROMAN_RE = re.compile(r"^m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$", re.IGNORECASE)


def clean_style(raw: dict | None) -> dict:
    """A valid style dict; unknown values fall back to the defaults."""
    raw = raw or {}
    out = dict(DEFAULT_STYLE)
    if raw.get("main") in MAIN_STYLES:
        out["main"] = raw["main"]
    if raw.get("sub") in SUB_STYLES:
        out["sub"] = raw["sub"]
    if raw.get("subsub") in SUB_STYLES:
        out["subsub"] = raw["subsub"]
    if "restart" in raw:
        out["restart"] = bool(raw["restart"])
    return out


def style_for(styles: dict | None, part: str) -> dict:
    return clean_style((styles or {}).get(part or ""))


def _to_roman(n: int) -> str:
    out = []
    for value, sym in _ROMAN:
        while n >= value:
            out.append(sym)
            n -= value
    return "".join(out)


def _from_roman(s: str) -> int | None:
    if not s or not _ROMAN_RE.match(s):
        return None
    s = s.lower()
    total, i = 0, 0
    for value, sym in _ROMAN:
        while s.startswith(sym, i):
            total += value
            i += len(sym)
    return total or None


def _to_letters(n: int) -> str:
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("a") + rem) + out
    return out


def _from_letters(s: str) -> int | None:
    if not s or not s.isalpha() or len(s) > 3:
        return None
    total = 0
    for ch in s.lower():
        total = total * 26 + (ord(ch) - ord("a") + 1)
    return total


def _kind(style: str) -> tuple[str, bool]:
    """'(a)' → ('a', True); 'A' → ('A', False)."""
    if style.startswith("(") and style.endswith(")"):
        return style[1:-1], True
    return style, False


def format_counter(n: int, style: str) -> str:
    kind, wrap = _kind(style)
    n = max(n, 1)
    if kind == "1":
        body = str(n)
    elif kind in ("I", "i"):
        body = _to_roman(n)
        body = body.upper() if kind == "I" else body
    else:
        body = _to_letters(n)
        body = body.upper() if kind == "A" else body
    return f"({body})" if wrap else body


def counter_value(component: str, style: str) -> int | None:
    """The count a printed label stands for: '8A' → 8, '9.1' → 9, '(c)' → 3, 'iv' → 4 in a roman style."""
    kind, _wrap = _kind(style)
    s = component.strip().strip("()").rstrip(".").strip()
    if not s:
        return None
    m = re.match(r"\d+", s)
    if m:
        return int(m.group())
    m = re.match(r"[A-Za-z]+", s)
    if not m:
        return None
    word = m.group()
    if kind in ("I", "i"):
        return _from_roman(word) or _from_letters(word)
    return _from_letters(word) or _from_roman(word)


def last_component(label: str) -> str:
    """The part of a label that belongs to its own level: '8(b)(ii)' → '(ii)', '8' → '8'."""
    groups = re.findall(r"\([^()]*\)", label or "")
    return groups[-1] if groups else (label or "")


@dataclass
class Item:
    """What the renumbering needs to know about one paragraph, in document order."""

    id: int
    part: str
    level: int
    kind: str
    label: str
    pinned: bool


def _part_runs(items: list[Item]) -> list[tuple[str, list[int]]]:
    """Parts in order of first appearance, each with the indexes of its items."""
    order: list[str] = []
    members: dict[str, list[int]] = {}
    for idx, it in enumerate(items):
        if it.part not in members:
            order.append(it.part)
            members[it.part] = []
        members[it.part].append(idx)
    return [(part, members[part]) for part in order]


def _number_part(items: list[Item], idxs: list[int], style: dict, start: int, seed: int) -> tuple[dict[int, str], int]:
    """Labels for one Part's items from position `start` on. Returns ({index: label}, last main count)."""
    main_val, main_label = seed, ""
    sub_val, sub_label = 0, ""
    subsub_val = 0
    out: dict[int, str] = {}
    for pos, idx in enumerate(idxs):
        it = items[idx]
        if it.kind == HEADING:
            continue
        auto = pos >= start and not it.pinned
        level = max(0, min(it.level, MAX_LEVEL))
        if level == 0:
            if auto:
                main_val += 1
                label = format_counter(main_val, style["main"])
            else:
                label = it.label
                value = counter_value(label, style["main"])
                main_val = value if value is not None else main_val
            main_label, sub_val, sub_label, subsub_val = label, 0, "", 0
        elif level == 1:
            if auto:
                sub_val += 1
                label = main_label + format_counter(sub_val, style["sub"])
            else:
                label = it.label
                value = counter_value(last_component(label), style["sub"])
                sub_val = value if value is not None else sub_val
            sub_label, subsub_val = label, 0
        else:
            if auto:
                subsub_val += 1
                label = (sub_label or main_label) + format_counter(subsub_val, style["subsub"])
            else:
                label = it.label
                value = counter_value(last_component(label), style["subsub"])
                subsub_val = value if value is not None else subsub_val
        if pos >= start:
            out[idx] = label
    return out, main_val


def renumber(items: list[Item], styles: dict | None, start: tuple[str, int] | None = None) -> dict[int, str]:
    """New labels {item id: label} for the items whose label changes.

    `start` is (Part, position within that Part): numbering is redone from there on, and in every
    later Part that continues the numbering. `start=None` renumbers every Part from its beginning.
    """
    changes: dict[int, str] = {}
    chain = False  # the Part before was renumbered, so a Part that continues it must follow
    prev_last = 0
    for part, idxs in _part_runs(items):
        style = style_for(styles, part)
        seed = 0 if style["restart"] else prev_last
        if start is None:
            begin: int | None = 0
        elif part == start[0]:
            begin = max(0, start[1])
        elif chain and not style["restart"]:
            begin = 0
        else:
            begin = None
        if begin is None:
            # Untouched Part: only work out its last main count, for a Part that continues it.
            _labels, prev_last = _number_part(items, idxs, style, len(idxs), seed)
            chain = False
            continue
        labels, prev_last = _number_part(items, idxs, style, begin, seed)
        for idx, label in labels.items():
            if label != items[idx].label:
                changes[items[idx].id] = label
        chain = True
    return changes


def guess_level_and_label(text: str, prev_level: int | None, prev_label: str = "") -> tuple[int | None, str, str]:
    """Read a printed label off the start of selected text: '9. The …' → (0, '9', 'The …').

    Returns (level or None when no label was printed, printed label, remaining text).
    """
    m = re.match(
        r"^\s*(\d{1,3}(?:\.\d{1,3})?[A-Za-z]?)(?:\s?[.:]\s+|\s+(?=[A-Z\"“(]))(.*)$", text, re.DOTALL
    )
    if m:
        return 0, m.group(1), m.group(2).strip()
    m = re.match(r"^\s*\(([A-Za-z]{1,4}|\d{1,2})\)\s*(.*)$", text, re.DOTALL)
    if m:
        token = m.group(1)
        level = 1
        roman = _from_roman(token)
        if roman and prev_level is not None and prev_level >= 1:
            # "(i)" straight after a sub-paragraph "(h)" is the next letter, otherwise it opens a sub-sub list.
            prev_val = counter_value(last_component(prev_label), "(a)") if prev_label else None
            letter_val = _from_letters(token)
            if not (prev_level == 1 and prev_val is not None and letter_val == prev_val + 1):
                level = 2
        return level, f"({token})", m.group(2).strip()
    return None, "", text.strip()

"""Measures, node styles and text fitting shared by the diagram layout, its printed parts and the SVG writer."""

from __future__ import annotations

import html
import re
from functools import lru_cache

from caseorg_core.platform.fonts import font_path

FONT_FAMILY = "DejaVu Sans, Verdana, Arial, sans-serif"

NODE_W = 164.0
NODE_PAD = 8.0
HEADER_FS = 10.0
LABEL_FS = 12.0
LINE_H = 15.0
HEADER_H = 15.0
MAX_LABEL_LINES = 6
LAYER_GAP = 128.0
NODE_GAP = 26.0
DUMMY_H = 14.0
EDGE_LABEL_FS = 10.0
EDGE_LABEL_W = 100.0
EDGE_LABEL_LINE_H = 12.5
MARGIN = 24.0
ARROW = 8.0
PORT_PAD = 10.0
ARROW_STEP = ARROW + 2.0  # minimum vertical pitch between incoming arrowheads on a node's edge
MAX_PORT_NODE_H = 280.0  # cap node height growth so a single node still fits one A4 page at 9 pt

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Node kind -> (shape, words). Shape is drawn as well as the kind written inside the box: never colour alone.
KIND_STYLE = {
    "incident": ("double", "Incident"),
    "event": ("rounded", "Event"),
    "party": ("pill", "Party"),
    "person": ("pill", "Person"),
    "claim": ("notched", "Allegation"),
    "element": ("notched", "Element"),
    "prop": ("bar", "Proposition"),
    "proposition": ("bar", "Proposition"),
    "anchor": ("folded", "Source"),
    "source": ("folded", "Source"),
    "use": ("folded", "Source use"),
    "pin": ("thick", "Authority"),
    "authority": ("thick", "Authority"),
    "conclusion": ("thick", "Conclusion"),
    "group": ("rounded", "Group"),
    "premise": ("plain", "Premise"),
    "challenge": ("dashed", "Challenge"),
}

SHAPE_WORDS = {
    "double": "double border",
    "rounded": "rounded box",
    "pill": "oval ends",
    "notched": "cut corners",
    "bar": "bar on the left",
    "folded": "folded corner",
    "thick": "heavy border",
    "dashed": "dashed border",
    "plain": "plain box",
}


def clean(text: object) -> str:
    """Text safe for XML 1.0 and PDF: no control characters, normalised newlines."""
    s = "" if text is None else str(text)
    s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return _CTRL.sub(" ", s)


def esc(text: object) -> str:
    return html.escape(clean(text), quote=True)


def kind_style(kind: str) -> tuple[str, str]:
    key = (kind or "").strip().lower()
    if key in KIND_STYLE:
        return KIND_STYLE[key]
    words = key.replace("_", " ").strip().capitalize() or "Item"
    return ("plain", words)


# ---------------------------------------------------------------- text metrics


@lru_cache(maxsize=2)
def _metrics(bold: bool) -> tuple[dict[int, int], int] | None:
    path = font_path("DejaVuSans-Bold" if bold else "DejaVuSans")
    try:
        from fontTools.ttLib import TTFont

        font = TTFont(str(path), lazy=True)
        cmap = font.getBestCmap() or {}
        hmtx = font["hmtx"]
        upm = font["head"].unitsPerEm
        widths = {cp: hmtx[name][0] for cp, name in cmap.items() if name in hmtx.metrics}
        return widths, upm
    except Exception:  # pragma: no cover - metrics are only a refinement
        return None


def text_width(text: str, size: float, *, bold: bool = False) -> float:
    m = _metrics(bold)
    if m is None:
        return sum(_estimate(ch) for ch in text) * size
    widths, upm = m
    default = widths.get(ord("n"), int(upm * 0.6))
    return sum(widths.get(ord(ch), default) for ch in text) * size / upm


def _estimate(ch: str) -> float:
    if ch in "il.,:;'|!()[]{} ":
        return 0.34
    if ch.isupper() or ch in "mwMW@%":
        return 0.78
    return 0.62


def wrap(text: str, max_w: float, size: float, max_lines: int, *, bold: bool = False) -> list[str]:
    """Greedy word wrap by measured width; long words are split; overflow ends with an ellipsis."""
    words = clean(text).split()
    lines: list[str] = []
    cur = ""
    for word in words:
        while text_width(word, size, bold=bold) > max_w:
            cut = len(word)
            while cut > 1 and text_width(word[:cut], size, bold=bold) > max_w:
                cut -= 1
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:cut])
            word = word[cut:]
        trial = f"{cur} {word}" if cur else word
        if text_width(trial, size, bold=bold) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and text_width(last + "…", size, bold=bold) > max_w:
            last = last[:-1].rstrip()
        lines[-1] = last + "…"
    return lines or [""]

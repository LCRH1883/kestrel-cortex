"""Match OCR whitespace to a complete, geometrically located PDF text layer."""

import re
from pathlib import Path

from . import pdf_sparse


def transcript(path: Path) -> list[str]:
    # An optional sidecar can be absent, partial or refer to skipped pages.
    try:
        return path.read_text(encoding="utf-8").split("\f")
    except (OSError, UnicodeError):
        return []


def aligned_words(page, text: str):
    """Use the renderer's word order only if every token matches in full.

    Sorting individual overlapping glyphs by x can move digits across syllables.
    Tesseract also places spaces between Hangul glyphs inside words. Preserve the
    original rectangles while recovering only whitespace from the same OCR pass.
    """
    words = page.extract_words(keep_blank_chars=False, use_text_flow=True)
    lines = []
    start = index = 0
    for token in re.finditer(r"\S+", text):
        gap = text[start:token.start()]
        if not lines or "\n" in gap:
            lines.append([])
        separator = "\n\n" if gap.count("\n") >= 2 else "\n" if "\n" in gap else " "
        pos = token.start()
        while pos < token.end():
            if index == len(words):
                return None
            word = words[index]
            if not word["text"] or not text.startswith(word["text"], pos, token.end()):
                return None
            lines[-1].append((separator if index else "", word))
            pos += len(word["text"])
            index += 1
            separator = ""
        start = token.end()
    if not lines or index != len(words):
        return None
    # Reflow a soft wrap only inside one OCR paragraph, for wide prose
    # returning to the same left margin. Retain short lines and column gaps.
    width = float(page.width)
    for previous, current in zip(lines, lines[1:]):
        separator, first = current[0]
        left = float(previous[0][1]["x0"])
        # A gap larger than two full line heights is not a soft wrap.
        gap = float(first["top"]) - max(float(w["bottom"]) for _, w in previous)
        height = max(float(w["bottom"]) - float(w["top"]) for _, w in previous + current)
        if separator == "\n" and gap > 2 * height:
            current[0] = ("\n\n", first)
        elif (separator == "\n" and float(previous[-1][1]["x1"]) - left >= 0.65 * width
                and abs(float(first["x0"]) - left) < 0.03 * width
                and all(float(b["x0"]) - float(a["x1"]) < 0.04 * width
                        for (_, a), (_, b) in zip(previous, previous[1:]))):
            current[0] = (" ", first)
    pdf_sparse.split_cells(lines, width)
    return lines


def korean_prose(text: str) -> bool:
    """Avoid a monolingual retry for short, mixed-script or identifier-heavy pages."""
    hangul = len(re.findall("[가-힣]", text))
    return (hangul >= 50 and hangul >= 12 * sum(c.isalpha() and not "가" <= c <= "힣" for c in text)
            and not re.search(r"[A-Za-z]{5}|[A-Za-z]+\s+[A-Za-z]+|[A-Za-z][0-9]|[0-9][A-Za-z]|[@$€£]", text))


def improves_korean(first: list[str], retry: list[str]) -> bool:
    """Reject truncated retries and changes to significant number strings."""
    if len(first) != len(retry):
        return False
    for old, new in zip(first, retry, strict=True):
        if not korean_prose(new) or len(re.findall("[가-힣]", new)) < len(re.findall("[가-힣]", old)):
            return False
        if re.findall(r"[0-9]{3,}", old) != re.findall(r"[0-9]{3,}", new):
            return False
    return True


def numbers(pages: list[str]) -> list[list[str]]:
    return [re.findall(r"[0-9]+", page) for page in pages]

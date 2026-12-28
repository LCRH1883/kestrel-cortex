"""Accepting tracked changes that remove whole paragraphs, table rows or cells (used by ``wordfile``'s clean copy).

Deleted words are easy: their markup goes. A deleted paragraph mark, row or cell is only a flag on what stays, so
without this step the clean copy would keep an empty numbered paragraph (and every later number would be wrong) or an
empty table row.
"""

from __future__ import annotations

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath"
_GONE = (W + "del", W + "moveFrom")
_BLOCKS = (W + "p", W + "tbl", W + "sdt", W + "customXml", W + "sectPr")


def _next_block(p):
    node = p.getnext()
    while node is not None and node.tag not in _BLOCKS:
        node = node.getnext()
    return node


def _has_live_content(p) -> bool:
    """Whether anything besides deleted text and markers stands in the paragraph."""
    return any(not any(a.tag in _GONE for a in run.iterancestors()) for run in p.iter(W + "r", MATH))


def _is_needed(p) -> bool:
    """Word needs a paragraph at the end of a cell, note or text box, and between two tables."""
    before, after = p.getprevious(), _next_block(p)
    while before is not None and before.tag not in _BLOCKS:
        before = before.getprevious()
    if after is None or after.tag == W + "sectPr":
        return before is None or before.tag != W + "p"
    return after.tag == W + "tbl" and before is not None and before.tag == W + "tbl"


def _join_deleted_marks(root) -> None:
    """A deleted paragraph mark joins the paragraph to the next one, which keeps its own formatting (as in Word)."""
    for p in list(root.iter(W + "p")):
        ppr = p.find(W + "pPr")
        if ppr is None or ppr.find(W + "sectPr") is not None:
            continue
        if not any(ppr.find(f"{W}rPr/{tag}") is not None for tag in _GONE):
            continue
        following = _next_block(p)
        if following is not None and following.tag == W + "p":
            at = 1 if following.find(W + "pPr") is not None else 0
            for child in [c for c in p if c is not ppr]:
                following.insert(at, child)
                at += 1
            p.getparent().remove(p)
        elif not _has_live_content(p) and not _is_needed(p):
            p.getparent().remove(p)


def _remove_deleted_rows(root) -> None:
    for tc in list(root.iter(W + "tc")):
        if tc.find(f"{W}tcPr/{W}cellDel") is not None:
            tc.getparent().remove(tc)
    for tr in list(root.iter(W + "tr")):
        if tr.find(f"{W}trPr/{W}del") is not None or tr.find(f".//{W}tc") is None:
            table = tr.getparent()
            table.remove(tr)
            if table.tag == W + "tbl" and table.find(f".//{W}tr") is None:
                table.getparent().remove(table)
    for tag in ("cellIns", "cellMerge"):
        for el in list(root.iter(W + tag)):
            el.getparent().remove(el)


def remove_deleted_blocks(root) -> None:
    """Run before the change markup itself is stripped: these flags are part of it."""
    _remove_deleted_rows(root)
    _join_deleted_marks(root)

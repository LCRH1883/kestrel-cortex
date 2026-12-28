"""Write suggested edits into a Word draft as real tracked changes, each with a comment giving the reason.

An edit is ``{"find": ..., "replace": ..., "reason": ...}``. ``find`` must appear exactly once in the draft's
current text, inside one paragraph, and the words it changes must lie in plain text runs: not inside an existing
tracked change, a field (page numbers, cross-references), a footnote mark or a picture. The changed words (``find``
and ``replace`` with their common start and end trimmed back to whole words) become a ``w:del`` and/or ``w:ins`` by
``author`` (``AUTHOR`` for the AI), wrapped in a Word comment that carries the reason. Nothing is accepted: the person accepts or rejects
each change in the Word editor. An edit that no longer matches is skipped and reported, never forced.

Formatting is kept: inserted words take the formatting of the words they replace (or of the words beside them).
"""

from __future__ import annotations

import copy
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime

import docx
from lxml import etree

from . import word_text
from .wordfile import W_NS

AUTHOR = "AI suggestion"
QUOTATION_CHECK = "Quotation check"  # the person used "Use the source's words" and the like; no AI
INITIALS = {AUTHOR: "AI", QUOTATION_CHECK: "QC"}
MAX_TEXT = 1000

DOCUMENT_PART = "word/document.xml"
COMMENTS_PART = "word/comments.xml"
RELS_PART = "word/_rels/document.xml.rels"
TYPES_PART = "[Content_Types].xml"
COMMENTS_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
COMMENTS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

# Why an edit was not written.
NOT_FOUND = "The words to change are no longer in the draft."
NOT_UNIQUE = "The words to change appear more than once."
NOT_PLAIN = "The words to change are inside a tracked change, field, footnote mark or picture."
IN_NOTE = "The words to change are in a footnote or endnote. Change them in Word."
NO_CHANGE = "The suggestion would not change anything."
NOT_TEXT = "The suggestion is not plain text on one line."


def w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


_DEAD = (w("del"), w("moveFrom"))
_TRACKED = (w("del"), w("moveFrom"), w("ins"), w("moveTo"))
_PLAIN_CHILDREN = {w("rPr"), w("t"), w("tab"), w("lastRenderedPageBreak")}
_BETWEEN_RUNS = {w("proofErr"), w("bookmarkStart"), w("bookmarkEnd")}


@dataclass
class Edit:
    find: str
    replace: str
    reason: str = ""


@dataclass
class Result:
    data: bytes
    applied: list[int] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)


class _Skip(Exception):
    pass


# ------------------------------------------------------------------ what the change is


def changed_span(find: str, replace: str) -> tuple[int, int, str]:
    """(start, end, new text): the part of ``find`` that changes, trimmed back to whole words at both ends."""
    if find == replace:
        return len(find), len(find), ""

    def gap(text: str, i: int) -> bool:  # a word edge just before index i (space or punctuation on one side)
        return i <= 0 or i >= len(text) or not text[i - 1].isalnum() or not text[i].isalnum()

    p = 0
    limit = min(len(find), len(replace))
    while p < limit and find[p] == replace[p]:
        p += 1
    while p > 0 and not (gap(find, p) and gap(replace, p)):
        p -= 1
    s = 0
    limit = min(len(find), len(replace)) - p
    while s < limit and find[len(find) - 1 - s] == replace[len(replace) - 1 - s]:
        s += 1
    while s > 0 and not (gap(find, len(find) - s) and gap(replace, len(replace) - s)):
        s -= 1
    return p, len(find) - s, replace[p:len(replace) - s]


# ------------------------------------------------------------------ the text of a paragraph


@dataclass
class _Piece:
    run: etree._Element
    child: etree._Element
    start: int
    end: int
    plain: bool
    text: str = ""


def _own_paragraph(el) -> etree._Element | None:
    for a in el.iterancestors(w("p")):
        return a
    return None


def _inside(el, tags, stop) -> bool:
    for a in el.iterancestors():
        if a is stop:
            return False
        if a.tag in tags:
            return True
    return False


def _pieces(p) -> list[_Piece]:
    """The paragraph's visible text, run by run (deleted text left out), and whether each run may be edited."""
    out: list[_Piece] = []
    pos = 0
    in_field = 0
    for run in p.iter(w("r")):
        if _own_paragraph(run) is not p or _inside(run, _DEAD, p):
            continue
        plain = (
            in_field == 0
            and not _inside(run, _TRACKED + (w("fldSimple"), w("sdt")), p)
            and all(c.tag in _PLAIN_CHILDREN for c in run if isinstance(c.tag, str))
        )
        for child in run:
            tag = child.tag
            if tag == w("fldChar"):
                kind = child.get(w("fldCharType"))
                if kind == "begin":
                    in_field += 1
                elif kind == "end":
                    in_field = max(0, in_field - 1)
                continue
            if tag == w("t"):
                text = child.text or ""
            elif tag == w("tab"):
                text = "\t"
            elif tag in (w("br"), w("cr")):
                text = "\n"
            else:
                if isinstance(tag, str) and tag not in _PLAIN_CHILDREN:
                    # A footnote mark, picture or the like: zero width, but never inside an edit.
                    out.append(_Piece(run, child, pos, pos, False))
                continue
            out.append(_Piece(run, child, pos, pos + len(text), plain, text))
            pos += len(text)
    return out


def _text(pieces: list[_Piece]) -> str:
    return "".join(pc.text for pc in pieces)


def _paragraphs(body) -> list[etree._Element]:
    return list(body.iter(w("p")))


def _locate(body, find: str) -> tuple[etree._Element, int]:
    hits: list[tuple[etree._Element, int]] = []
    for p in _paragraphs(body):
        text = _text(_pieces(p))
        start = text.find(find)
        while start >= 0:
            hits.append((p, start))
            start = text.find(find, start + 1)
    if not hits:
        raise _Skip(NOT_FOUND)
    if len(hits) > 1:
        raise _Skip(NOT_UNIQUE)
    return hits[0]


def _starts_in_field(body, p) -> bool:
    """Whether a field opened in an earlier paragraph is still open here (a table of contents, say): Word rewrites it."""
    depth = 0
    for el in body.iter(w("p"), w("fldChar")):
        if el is p:
            return depth > 0
        if el.tag == w("fldChar"):
            depth += {"begin": 1, "end": -1}.get(el.get(w("fldCharType")), 0)
    return False


# ------------------------------------------------------------------ splitting runs


def _explode(run) -> list[etree._Element]:
    """A plain run with several text children becomes one run per child (same formatting)."""
    contents = [c for c in run if isinstance(c.tag, str) and c.tag != w("rPr")]
    if len(contents) <= 1:
        return [run]
    rpr = run.find(w("rPr"))
    parent = run.getparent()
    idx = parent.index(run)
    made = []
    for c in contents:
        r = etree.Element(w("r"))
        if rpr is not None:
            r.append(copy.deepcopy(rpr))
        r.append(c)  # moves the child
        parent.insert(idx, r)
        idx += 1
        made.append(r)
    parent.remove(run)
    return made


def _boundary(p, offset: int) -> None:
    """Make sure a run starts or ends exactly at ``offset`` (splitting a plain text run when needed)."""
    for pc in _pieces(p):
        if pc.start < offset < pc.end:
            if not pc.plain:
                raise _Skip(NOT_PLAIN)
            if len([c for c in pc.run if isinstance(c.tag, str) and c.tag != w("rPr")]) > 1:
                _explode(pc.run)
                return _boundary(p, offset)
            text = pc.child.text or ""
            cut = offset - pc.start
            second = copy.deepcopy(pc.run)
            pc.child.text = text[:cut]
            pc.child.set(XML_SPACE, "preserve")
            t2 = second.find(w("t"))
            t2.text = text[cut:]
            t2.set(XML_SPACE, "preserve")
            pc.run.addnext(second)
            return None
    return None


def _single(run) -> None:
    if len([c for c in run if isinstance(c.tag, str) and c.tag != w("rPr")]) > 1:
        _explode(run)


# ------------------------------------------------------------------ writing one change


def _mark(tag: str, ids, when: str, author: str) -> etree._Element:
    el = etree.Element(w(tag))
    el.set(w("id"), str(next(ids)))
    el.set(w("author"), author)
    el.set(w("date"), when)
    return el


def _text_run(text: str, rpr) -> etree._Element:
    r = etree.Element(w("r"))
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    t = etree.SubElement(r, w("t"))
    t.text = text
    t.set(XML_SPACE, "preserve")
    return r


def _apply_one(body, edit: Edit, ids, when: str, author: str) -> tuple[int, str]:
    """Write one edit; returns the comment id and the reason. Raises _Skip when it cannot be written safely."""
    if "\n" in edit.find or "\n" in edit.replace or not edit.find:
        raise _Skip(NOT_TEXT)
    start, end, new = changed_span(edit.find, edit.replace)
    if start == end and not new:
        raise _Skip(NO_CHANGE)
    p, at = _locate(body, edit.find)
    if _starts_in_field(body, p):
        raise _Skip(NOT_PLAIN)
    s, e = at + start, at + end
    # Everything the change touches must be plain text (checked before anything is split).
    for pc in _pieces(p):
        if s < e and pc.start < e and pc.end > s and not pc.plain:
            raise _Skip(NOT_PLAIN)
        if s < e and pc.start == pc.end and s < pc.start < e:
            raise _Skip(NOT_PLAIN)
    _boundary(p, s)
    _boundary(p, e)
    pieces = _pieces(p)
    inside = [pc for pc in pieces if s <= pc.start and pc.end <= e and pc.end > pc.start]
    for pc in inside:
        _single(pc.run)
    pieces = _pieces(p)
    runs: list[etree._Element] = []
    for pc in pieces:
        if s <= pc.start and pc.end <= e and pc.end > pc.start and pc.run not in runs:
            if not pc.plain:
                raise _Skip(NOT_PLAIN)
            runs.append(pc.run)

    placed: list[etree._Element] = []
    if runs:
        parent = runs[0].getparent()
        if any(r.getparent() is not parent for r in runs):
            raise _Skip(NOT_PLAIN)
        first, last = parent.index(runs[0]), parent.index(runs[-1])
        segment = list(parent)[first:last + 1]
        if any(el.tag not in (w("r"), *_BETWEEN_RUNS) or (el.tag == w("r") and el not in runs) for el in segment):
            raise _Skip(NOT_PLAIN)
        rpr = runs[0].find(w("rPr"))
        deleted = _mark("del", ids, when, author)
        parent.insert(first, deleted)
        for el in segment:
            deleted.append(el)
            if el.tag == w("r"):
                for t in el.iter(w("t")):
                    t.tag = w("delText")
                    t.set(XML_SPACE, "preserve")
        placed.append(deleted)
        anchor, before = deleted, False
    else:
        ending = [pc for pc in pieces if pc.end == s and pc.end > pc.start]
        starting = [pc for pc in pieces if pc.start == s and pc.end > pc.start]
        if ending:
            if not ending[-1].plain:
                raise _Skip(NOT_PLAIN)
            anchor, before, rpr = ending[-1].run, False, ending[-1].run.find(w("rPr"))
        elif starting:
            if not starting[0].plain:
                raise _Skip(NOT_PLAIN)
            anchor, before, rpr = starting[0].run, True, starting[0].run.find(w("rPr"))
        else:
            anchor, before, rpr = None, False, None
    if new:
        inserted = _mark("ins", ids, when, author)
        inserted.append(_text_run(new, rpr))
        if anchor is None:
            p.append(inserted)
        elif before:
            anchor.addprevious(inserted)
        else:
            anchor.addnext(inserted)
        placed.append(inserted)
    cid = next(ids)
    range_start = etree.Element(w("commentRangeStart"))
    range_start.set(w("id"), str(cid))
    range_end = etree.Element(w("commentRangeEnd"))
    range_end.set(w("id"), str(cid))
    reference = etree.Element(w("r"))
    etree.SubElement(reference, w("commentReference")).set(w("id"), str(cid))
    placed[0].addprevious(range_start)
    placed[-1].addnext(range_end)
    range_end.addnext(reference)
    return cid, edit.reason


# ------------------------------------------------------------------ the package


def _ids(*roots):
    top = 0
    for root in roots:
        if root is None:
            continue
        for el in root.iter():
            value = el.get(w("id")) if isinstance(el.tag, str) else None
            if value and re.fullmatch(r"-?\d+", value):
                top = max(top, int(value))
    n = top
    while True:
        n += 1
        yield n


def _comment(cid: int, reason: str, when: str, author: str) -> etree._Element:
    c = etree.Element(w("comment"))
    c.set(w("id"), str(cid))
    c.set(w("author"), author)
    c.set(w("date"), when)
    c.set(w("initials"), INITIALS.get(author, author[:2]))
    para = etree.SubElement(c, w("p"))
    mark = etree.SubElement(para, w("r"))
    etree.SubElement(mark, w("annotationRef"))
    para.append(_text_run(f" {reason}" if reason else " Suggested by AI.", None))
    return c


def _xml(root) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _register_comments(parts: dict[str, bytes]) -> None:
    rels = etree.fromstring(parts[RELS_PART])
    if not any(r.get("Type") == COMMENTS_REL for r in rels):
        taken = {r.get("Id") for r in rels}
        n = 1
        while f"rId{n}" in taken:
            n += 1
        rel = etree.SubElement(rels, f"{{{REL_NS}}}Relationship")
        rel.set("Id", f"rId{n}")
        rel.set("Type", COMMENTS_REL)
        rel.set("Target", "comments.xml")
        parts[RELS_PART] = _xml(rels)
    types = etree.fromstring(parts[TYPES_PART])
    if not any(o.get("PartName") == f"/{COMMENTS_PART}" for o in types.iter(f"{{{CT_NS}}}Override")):
        o = etree.SubElement(types, f"{{{CT_NS}}}Override")
        o.set("PartName", f"/{COMMENTS_PART}")
        o.set("ContentType", COMMENTS_TYPE)
        parts[TYPES_PART] = _xml(types)


def _comments_target(parts: dict[str, bytes]) -> str:
    rels = etree.fromstring(parts[RELS_PART])
    for r in rels:
        if r.get("Type") == COMMENTS_REL:
            target = r.get("Target") or "comments.xml"
            return target.lstrip("/") if target.startswith("/") else f"word/{target}"
    return COMMENTS_PART


def apply(data: bytes, edits: list[Edit], when: datetime, author: str = AUTHOR) -> Result:
    """A new package with each edit that still matches written as a tracked change with a comment."""
    stamp = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    with zipfile.ZipFile(io.BytesIO(data)) as src:
        infos = src.infolist()
        parts = {i.filename: src.read(i.filename) for i in infos}
    document = etree.fromstring(parts[DOCUMENT_PART])
    body = document.find(w("body"))
    target = _comments_target(parts)
    comments = etree.fromstring(parts[target]) if target in parts else None
    ids = _ids(document, comments)
    result = Result(data=data)
    made: list[tuple[int, str]] = []
    for i, edit in enumerate(edits):
        try:
            made.append(_apply_one(body, edit, ids, stamp, author))
            result.applied.append(i)
        except _Skip as why:
            reason = str(why)
            if reason == NOT_FOUND and any(edit.find in line for line in word_text.note_lines(docx.Document(io.BytesIO(data)))):
                reason = IN_NOTE
            result.skipped.append({"index": i, "find": edit.find[:200], "why": reason})
    if not made:
        return result
    if comments is None:
        comments = etree.Element(w("comments"), nsmap={"w": W_NS})
    for cid, reason in made:
        comments.append(_comment(cid, reason, stamp, author))
    parts[DOCUMENT_PART] = _xml(document)
    parts[target] = _xml(comments)
    _register_comments(parts)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        names = set()
        for info in infos:
            dst.writestr(info, parts[info.filename])
            names.add(info.filename)
        if target not in names:
            dst.writestr(target, parts[target])
    result.data = out.getvalue()
    return result

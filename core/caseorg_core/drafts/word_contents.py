"""What a Word file holds besides its plain text, and what a second copy of it is missing.

``contents`` lists each thing (footnote, field, tracked change, section setting...) by the words or setting that
identify it. ``missing`` compares two files and says, in plain words, what is in the first and not in the second.
The fidelity tests use it on every path that writes a Word file; a browser save uses it to warn before content that the
in-app editor cannot keep would be lost.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from collections import Counter

from docx.oxml.ns import qn
from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
W15 = "{http://schemas.microsoft.com/office/word/2012/wordml}"

OWN_MARK = " (own mark)"
SPLIT_MARK = " (own mark, apart from its note)"  # LibreOffice then prints a number as well as the mark

# What each kind is called on screen: one, several.
WORDS = {
    "footnotes": ("footnote", "footnotes"),
    "endnotes": ("endnote", "endnotes"),
    "comments": ("comment", "comments"),
    "replies": ("comment reply", "comment replies"),
    "resolved": ("resolved comment", "resolved comments"),
    "insertions": ("tracked insertion", "tracked insertions"),
    "deletions": ("tracked deletion", "tracked deletions"),
    "moves": ("tracked move", "tracked moves"),
    "format_changes": ("tracked formatting change", "tracked formatting changes"),
    "fields": ("page number or cross-reference", "page numbers or cross-references"),
    "form_fields": ("form field", "form fields"),
    "bookmarks": ("bookmark", "bookmarks"),
    "links": ("link", "links"),
    "numbering": ("numbered paragraph", "numbered paragraphs"),
    "list_formats": ("numbering format", "numbering formats"),
    "sections": ("section's page setup", "sections' page setup"),
    "headers": ("header or footer", "headers or footers"),
    "tables": ("table", "tables"),
    "table_layout": ("merged or repeated table cell", "merged or repeated table cells"),
    "pictures": ("picture", "pictures"),
    "text_boxes": ("text box", "text boxes"),
    "equations": ("equation", "equations"),
    "controls": ("fill-in box", "fill-in boxes"),
    "symbols": ("special character", "special characters"),
    "ruby": ("reading aid above text", "reading aids above text"),
    "breaks": ("page or column break", "page or column breaks"),
    "protected": ("editable range", "editable ranges"),
    "paragraph_styles": ("paragraph style", "paragraph styles"),
    "text_styles": ("text style", "text styles"),
    "paragraph_layout": ("paragraph layout setting", "paragraph layout settings"),
    "text_layout": ("text formatting", "text formatting"),
    "fonts": ("font", "fonts"),
    "embedded": ("embedded object", "embedded objects"),
    "hidden": ("piece of hidden text", "pieces of hidden text"),
    "tagged": ("tagged name or place", "tagged names or places"),
}
_TRACKED = {"ins": "insertions", "del": "deletions", "moveFrom": "moves", "moveTo": "moves"}
_SYMBOLS = ("sym", "noBreakHyphen", "softHyphen", "ptab")
_PARAGRAPH = ("tabs", "pBdr", "shd", "jc", "ind", "spacing", "keepNext", "keepLines", "pageBreakBefore", "framePr")
_TEXT = ("em", "w", "spacing", "vertAlign", "b", "i", "u", "strike", "caps", "smallCaps", "highlight", "color", "sz",
         "shd", "rtl", "lang")
_SECTION = ("type", "pgSz", "pgMar", "pgBorders", "lnNumType", "pgNumType", "cols", "titlePg", "footnotePr",
            "endnotePr", "textDirection", "vAlign", "bidi", "paperSrc")
_IGNORED_BOOKMARKS = {"_GoBack"}


def _setting(el) -> str:
    """An element and its settings as one line, without the ids Word renumbers on every save."""
    if el is None:
        return ""
    own = ",".join(f"{etree.QName(k).localname}={v}" for k, v in sorted(el.attrib.items())
                   if not etree.QName(k).localname.startswith(("rsid", "theme")))
    inner = "".join(_setting(c) for c in el if isinstance(c.tag, str))
    return f"{etree.QName(el).localname}[{own}{inner}]"


def _in_fallback(el) -> bool:
    return any(a.tag == MC + "Fallback" for a in el.iterancestors())


def _text(el) -> str:
    """The words under an element, deleted ones included; a text box's old-format copy is left out."""
    parts = []
    for t in el.iter(W + "t", W + "delText"):
        if not _in_fallback(t):
            parts.append(t.text or "")
    return " ".join("".join(parts).split())


class _File:
    def __init__(self, data: bytes):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.parts = {n: z.read(n) for n in z.namelist()}

    def xml(self, name: str):
        raw = self.parts.get(name)
        return etree.fromstring(raw) if raw else None

    def rels(self, part: str) -> dict[str, tuple[str, str]]:
        """Relationship id -> (kind, target), the target as a part name or an outside address."""
        folder, name = posixpath.split(part)
        root = self.xml(f"{folder}/_rels/{name}.rels")
        out = {}
        for rel in root if root is not None else ():
            target = rel.get("Target") or ""
            if rel.get("TargetMode") != "External":
                target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(f"{folder}/{target}")
            out[rel.get("Id")] = (posixpath.basename(rel.get("Type") or ""), target)
        return out

    def related(self, kind: str) -> str | None:
        return next((t for k, t in self.rels("word/document.xml").values() if k == kind), None)


# ------------------------------------------------------------------ the parts


def _fields(root) -> list[str]:
    """Field codes, whole: a code split over runs is joined, and a field inside another is its own entry."""
    out = [" ".join((f.get(W + "instr") or "").split()) for f in root.iter(W + "fldSimple")]
    open_codes: list[list[str]] = []
    for el in root.iter(W + "fldChar", W + "instrText", W + "delInstrText"):
        if _in_fallback(el):
            continue
        if el.tag == W + "fldChar":
            kind = el.get(W + "fldCharType")
            if kind == "begin":
                open_codes.append([])
            elif kind == "end" and open_codes:
                out.append(" ".join("".join(open_codes.pop()).split()))
        elif open_codes:
            open_codes[-1].append(el.text or "")
    return out


def _story(found: dict[str, Counter], file: _File, part: str, root) -> None:
    """Everything that can stand in the body, a header, a footer or a note."""
    rels = file.rels(part)
    add = lambda kind, value: found[kind].update([value])  # noqa: E731
    for code in _fields(root):
        add("fields", code)
    for el in root.iter():
        if not isinstance(el.tag, str) or _in_fallback(el):
            continue
        name = etree.QName(el).localname
        if el.tag.startswith(W):
            if name in _TRACKED:
                add(_TRACKED[name], f"{name}:{_text(el)}:{el.get(W + 'author')}")
            elif name.endswith("Change"):
                add("format_changes", f"{name}:{el.get(W + 'author')}")
            elif name == "ffData":
                add("form_fields", _setting(el))
            elif name == "bookmarkStart" and el.get(W + "name") not in _IGNORED_BOOKMARKS:
                add("bookmarks", el.get(W + "name"))
            elif name == "hyperlink":
                target = rels.get(el.get(R + "id"), ("", ""))[1]
                add("links", f"{target}#{el.get(W + 'anchor') or ''}:{_text(el)}")
            elif name == "tbl":
                add("tables", "table")
            elif name in ("gridSpan", "vMerge", "tblHeader"):
                add("table_layout", _setting(el))
            elif name == "txbxContent":
                old = any(a.tag == W + "pict" for a in el.iterancestors())
                add("text_boxes", ("old style: " if old else "") + _text(el))
            elif name == "vanish" and el.getparent().getparent().tag == W + "r":
                add("hidden", _text(el.getparent().getparent()))
            elif name in ("customXml", "smartTag", "bdo", "dir"):
                add("tagged", f"{name}:{_text(el)}")
            elif name == "sdtPr":
                kept = [_setting(c) for c in el if etree.QName(c).localname not in ("id", "placeholder", "rPr")]
                add("controls", "".join(kept))
            elif name in _SYMBOLS:
                add("symbols", _setting(el))
            elif name == "ruby":
                add("ruby", _text(el))
            elif name == "br" and el.get(W + "type"):
                add("breaks", el.get(W + "type"))
            elif name in ("permStart", "permEnd"):
                add("protected", name)
            elif name in ("object", "altChunk", "control"):
                add("embedded", name)
            elif name == "pStyle":
                add("paragraph_styles", el.get(W + "val"))
            elif name == "rStyle" and el.get(W + "val") != "CommentReference":
                add("text_styles", el.get(W + "val"))
            elif name == "rFonts":
                add("fonts", _setting(el))
            elif name in _PARAGRAPH and el.getparent().tag == W + "pPr":
                add("paragraph_layout", _setting(el))
            elif name in _TEXT and el.getparent().tag == W + "rPr":
                add("text_layout", _setting(el))
        elif el.tag == M + "oMath":
            add("equations", "".join(t.text or "" for t in el.iter(M + "t")))
        elif name == "blip":
            target = rels.get(el.get(R + "embed"), ("", ""))[1]
            add("pictures", _digest(file.parts.get(target)))


def _digest(data: bytes | None) -> str:
    import hashlib  # noqa: PLC0415

    return hashlib.sha256(data).hexdigest()[:16] if data else "missing picture"


def _notes(found, file: _File, body, kind: str) -> None:
    part = file.related(kind + "s")
    root = file.xml(part) if part else None
    if root is None:
        return
    notes = {n.get(W + "id"): n for n in root}
    for ref in body.iter(W + f"{kind}Reference"):
        note = notes.get(ref.get(W + "id"))
        mark = ""
        if ref.get(W + "customMarkFollows") in ("1", "true", "on"):
            mark = OWN_MARK if ref.getnext() is not None else SPLIT_MARK
        found[kind + "s"].update([(_text(note) if note is not None else "missing note") + mark])
    _story(found, file, part, root)


def _comments(found, file: _File, body) -> None:
    part = file.related("comments")
    root = file.xml(part) if part else None
    if root is None:
        return
    anchored = {ref.get(W + "id") for ref in body.iter(W + "commentReference")}
    by_para: dict[str, str] = {}
    for c in root:
        said = f"{c.get(W + 'author')}: {_text(c)}"
        if c.get(W + "id") in anchored:
            found["comments"].update([said])
        for p in c.iter(W + "p"):
            by_para[p.get(W14 + "paraId") or ""] = said
    extended = file.related("commentsExtended")
    links = file.xml(extended) if extended else None
    for ex in links if links is not None else ():
        said = by_para.get(ex.get(W15 + "paraId") or "", "")
        if ex.get(W15 + "paraIdParent"):
            found["replies"].update([f"{by_para.get(ex.get(W15 + 'paraIdParent'), '')} > {said}"])
        if ex.get(W15 + "done") in ("1", "true"):
            found["resolved"].update([said])


def _numbering(found, file: _File, body) -> None:
    """Each numbered paragraph with its level and that level's format, and where each list starts again."""
    part = file.related("numbering")
    root = file.xml(part) if part else None
    if root is None:
        return
    abstract = {a.get(W + "abstractNumId"): a for a in root.iter(W + "abstractNum")}
    lists = {n.get(W + "numId"): n for n in root.iter(W + "num")}
    order: list[str] = []
    for num_pr in body.iter(W + "numPr"):
        if num_pr.getparent().getparent().tag != W + "p":
            continue  # the numbering a tracked change replaced
        ref, lvl = num_pr.find(W + "numId"), num_pr.find(W + "ilvl")
        num_id = ref.get(W + "val") if ref is not None else ""
        ilvl = (lvl.get(W + "val") if lvl is not None else None) or "0"
        if num_id not in order:
            order.append(num_id)
        found["numbering"].update([f"list {order.index(num_id) + 1} level {ilvl}"])
    for n, num_id in enumerate(order, 1):
        num = lists.get(num_id)
        if num is None:
            continue
        base = abstract.get(num.find(W + "abstractNumId").get(W + "val"))
        for lvl in base.iter(W + "lvl") if base is not None else ():
            shape = "".join(_setting(lvl.find(W + t)) for t in ("start", "numFmt", "lvlText", "lvlRestart", "isLgl"))
            found["list_formats"].update([f"list {n} level {lvl.get(W + 'ilvl')} {shape}"])
        for override in num.iter(W + "lvlOverride"):
            found["list_formats"].update([f"list {n} {_setting(override)}"])


def _sections(found, file: _File, body) -> None:
    rels = file.rels("word/document.xml")
    for n, sect in enumerate((s for s in body.iter(W + "sectPr") if s.getparent().tag != W + "sectPrChange"), 1):
        for name in _SECTION:
            el = sect.find(W + name)
            if el is not None:
                found["sections"].update([f"section {n} {_setting(el)}"])
        for ref in sect.iter(W + "headerReference", W + "footerReference"):
            part = rels.get(ref.get(R + "id"), ("", ""))[1]
            root = file.xml(part)
            where = etree.QName(ref).localname.replace("Reference", "")
            text = _text(root) if root is not None else "missing"
            found["headers"].update([f"section {n} {ref.get(W + 'type')} {where}: {text}"])
            if root is not None:
                _story(found, file, part, root)
    settings = file.xml("word/settings.xml")
    if settings is not None and settings.find(qn("w:evenAndOddHeaders")) is not None:
        found["headers"].update(["different odd and even pages"])


def contents(data: bytes) -> dict[str, Counter]:
    """Kind -> how many times each thing of that kind is in the file."""
    file = _File(data)
    body = file.xml("word/document.xml").find(W + "body")
    found = {kind: Counter() for kind in WORDS}
    _story(found, file, "word/document.xml", body)
    for kind in ("footnote", "endnote"):
        _notes(found, file, body, kind)
    _comments(found, file, body)
    _numbering(found, file, body)
    _sections(found, file, body)
    return found


def missing(before: bytes, after: bytes) -> dict[str, Counter]:
    """What ``before`` holds that ``after`` does not, by kind (empty when nothing is missing)."""
    was, now = contents(before), contents(after)
    return {kind: lost for kind in WORDS if (lost := was[kind] - now[kind])}


def describe(lost: dict[str, Counter]) -> list[str]:
    """"2 footnotes", "1 text box": the kinds and numbers, in the order of WORDS."""
    out = []
    for kind, (one, several) in WORDS.items():
        n = sum(lost.get(kind, Counter()).values())
        if n:
            out.append(f"{n} {one if n == 1 else several}")
    return out


# The browser editor (SuperDoc 2.33.0) keeps all of these when it saves, but shows nothing, or only part, for them.
_KOREAN_NUMBERS = ("ganada", "chosung", "koreanDigital", "koreanDigital2", "koreanCounting", "koreanLegal")


def not_shown_in_browser(found: dict[str, Counter]) -> list[str]:
    """What is in the file but cannot be seen in the browser editor, in plain words."""
    def those(kind: str, test) -> Counter:
        return Counter({value: n for value, n in found[kind].items() if test(value)})

    out = describe({
        "ruby": found["ruby"],
        "form_fields": those("form_fields", lambda v: "checkBox" in v or "ddList" in v),
        "text_boxes": those("text_boxes", lambda v: v.startswith("old style: ")),
        "embedded": found["embedded"],
        "hidden": found["hidden"],
        "tagged": those("tagged", lambda v: v.startswith("customXml")),
    })
    if any(f"val={fmt}]" in value for value in found["list_formats"] for fmt in _KOREAN_NUMBERS):
        out.append("Korean list numbers (가, 나, 다)")
    return out


def may_change_in_browser(found: dict[str, Counter]) -> list[str]:
    """What editing its line in the browser editor would alter, in plain words."""
    marked = {kind: Counter({v: n for v, n in found[kind].items() if v.endswith(OWN_MARK)})
              for kind in ("footnotes", "endnotes")}
    return [f"{line} with {'its' if line.startswith('1 ') else 'their'} own mark" for line in describe(marked)]


_SPACES = re.compile(r"\s+")


def paragraphs(data: bytes) -> list[str]:
    """Every paragraph's words in order (deleted ones included): body, tables, boxes and fill-in boxes."""
    body = _File(data).xml("word/document.xml").find(W + "body")
    out = []
    for p in body.iter(W + "p"):
        if not _in_fallback(p) and (text := _SPACES.sub(" ", _text(p)).strip()):
            out.append(text)
    return out

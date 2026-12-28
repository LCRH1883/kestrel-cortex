"""Links in a draft: Markdown links (inline, reference-style, HTML <a>) and Word hyperlinks.

Pure parsing, no database: what a link points at is for the caller to say.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass

from lxml import etree


@dataclass
class Link:
    href: str
    text: str
    start: int = -1  # where the whole link stands in the Markdown text (-1 for Word links)
    end: int = -1


# ------------------------------------------------------------------ Markdown


_FENCE = re.compile(r"^\s{0,3}(```|~~~).*?^\s{0,3}\1[^\n]*$", re.MULTILINE | re.DOTALL)
_CODE_SPAN = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
_DEFINITION = re.compile(
    r"^\s{0,3}\[((?:\\.|[^\]\\])+)\]:\s*(<[^>\n]*>|\S+)(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^)\n]*\)))?\s*$",
    re.MULTILINE,
)
_HTML_A = re.compile(r"<a\s[^>]*?href\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)[^>]*>(.*?)</a\s*>",
                     re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
_EMPHASIS = re.compile(r"(?<!\\)(\*{1,3}|_{1,3})")
_UNESCAPE = re.compile(r"\\([!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])")


def _blank(m: re.Match) -> str:
    return " " * len(m.group(0))


def _norm_label(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip().casefold()


def plain_text(md: str) -> str:
    """Visible text of Markdown link text: emphasis markers and escapes removed, tags dropped."""
    text = _TAG.sub("", md)
    text = _EMPHASIS.sub("", text)
    text = _UNESCAPE.sub(r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _html_unescape(s: str) -> str:
    import html

    return html.unescape(s)


def _close_bracket(text: str, i: int) -> int:
    """Index of the ']' matching the '[' at i, or -1."""
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return i
        elif c == "\n" and i + 1 < n and text[i + 1] == "\n":
            return -1  # a link never spans paragraphs
        i += 1
    return -1


def _destination(text: str, i: int) -> tuple[str, int] | None:
    """Parse '(dest "title")' starting at the '(' at i; return (dest, index after ')')."""
    n = len(text)
    j = i + 1
    while j < n and text[j] in " \t\n":
        j += 1
    if j < n and text[j] == "<":
        k = text.find(">", j)
        if k == -1 or "\n" in text[j:k]:
            return None
        dest = text[j + 1:k]
        j = k + 1
    else:
        depth = 0
        start = j
        while j < n:
            c = text[j]
            if c == "\\" and j + 1 < n:
                j += 2
                continue
            if c in " \t\n":
                break
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    break
                depth -= 1
            j += 1
        dest = text[start:j]
    while j < n and text[j] in " \t\n":
        j += 1
    if j < n and text[j] in "\"'(":
        close = ")" if text[j] == "(" else text[j]
        k = j + 1
        while k < n and text[k] != close:
            k += 2 if text[k] == "\\" else 1
        j = k + 1
        while j < n and text[j] in " \t\n":
            j += 1
    if j >= n or text[j] != ")":
        return None
    return _UNESCAPE.sub(r"\1", dest), j + 1


def without_code_blocks(md: str) -> str:
    """The text with code blocks and link definitions blanked out; every other character keeps its place."""
    return _DEFINITION.sub(_blank_lines, _FENCE.sub(_blank_lines, md or ""))


def _blank_lines(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def unescape(md: str) -> str:
    """Markdown backslash escapes undone."""
    return _UNESCAPE.sub(r"\1", md)


def markdown_links(md: str) -> list[Link]:
    """Every link in Markdown text, in document order. Code is skipped; images are not links."""
    text = _FENCE.sub(_blank, md or "")
    text = _CODE_SPAN.sub(_blank, text)
    defs: dict[str, str] = {}

    def _define(m: re.Match) -> str:
        defs.setdefault(_norm_label(m.group(1)), m.group(2).strip("<>"))
        return _blank(m)

    text = _DEFINITION.sub(_define, text)
    found: list[tuple[int, Link]] = []

    def _html(m: re.Match) -> str:
        href = _html_unescape(m.group(1).strip("\"'"))
        found.append((m.start(), Link(href, plain_text(_html_unescape(m.group(2))), m.start(), m.end())))
        return _blank(m)

    text = _HTML_A.sub(_html, text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c != "[" or (i > 0 and text[i - 1] == "!"):
            i += 1
            continue
        end = _close_bracket(text, i)
        if end == -1:
            i += 1
            continue
        inner = text[i + 1:end]
        nxt = text[end + 1] if end + 1 < n else ""
        if nxt == "(":
            parsed = _destination(text, end + 1)
            if parsed:
                found.append((i, Link(parsed[0], plain_text(inner), i, parsed[1])))
                i = parsed[1]
                continue
        elif nxt == "[":
            close = _close_bracket(text, end + 1)
            if close != -1:
                label = text[end + 2:close] or inner
                href = defs.get(_norm_label(label))
                if href is not None:
                    found.append((i, Link(href, plain_text(inner), i, close + 1)))
                    i = close + 1
                    continue
        elif defs:
            href = defs.get(_norm_label(inner))
            if href is not None:
                found.append((i, Link(href, plain_text(inner), i, end + 1)))
                i = end + 1
                continue
        i += 1  # not a link: look inside it
    return [link for _, link in sorted(found, key=lambda x: x[0])]


# ------------------------------------------------------------------ Word


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_STORIES = ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml")
_HYPERLINK_INSTR = re.compile(r"HYPERLINK\s+(?:\\[a-z]\s+)*\"([^\"]*)\"", re.IGNORECASE)


def _w(tag: str) -> str:
    return f"{{{W}}}{tag}"


def relationships(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    folder, name = part.rsplit("/", 1)
    path = f"{folder}/_rels/{name}.rels"
    if path not in z.namelist():
        return {}
    root = etree.fromstring(z.read(path))
    return {r.get("Id"): r.get("Target", "") for r in root.iter(f"{{{PKG_REL}}}Relationship")}


def _run_text(el) -> str:
    """Visible text under el (deleted text and field instructions are not visible)."""
    out = []
    for node in el.iter(_w("t"), _w("tab"), _w("br"), _w("del")):
        if node.tag == _w("t"):
            if not any(a.tag == _w("del") for a in node.iterancestors()):
                out.append(node.text or "")
        elif node.tag in (_w("tab"), _w("br")):
            out.append(" ")
    return "".join(out)


def docx_links(data: bytes) -> list[Link]:
    """Hyperlinks in a .docx (w:hyperlink with an external target, HYPERLINK fields), in document order."""
    links: list[Link] = []
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return links
    with z:
        names = set(z.namelist())
        for part in _STORIES:
            if part not in names:
                continue
            root = etree.fromstring(z.read(part), parser=etree.XMLParser(resolve_entities=False, no_network=True))
            links.extend(links_under(root, relationships(z, part)))
    return links


def links_under(root, rels: dict[str, str]) -> list[Link]:
    """The links inside one element (a whole story, or one paragraph)."""
    links: list[Link] = []
    for el in root.iter(_w("hyperlink"), _w("fldSimple")):
        if el.tag == _w("hyperlink"):
            rid = el.get(f"{{{R}}}id")
            if rid and rid in rels:
                links.append(Link(rels[rid], re.sub(r"\s+", " ", _run_text(el)).strip()))
        else:
            m = _HYPERLINK_INSTR.search(el.get(_w("instr"), ""))
            if m:
                links.append(Link(m.group(1), re.sub(r"\s+", " ", _run_text(el)).strip()))
    links.extend(_complex_fields(root))
    return links


def _complex_fields(root) -> list[Link]:
    """HYPERLINK fields written with w:fldChar begin/separate/end runs."""
    out: list[Link] = []
    stack: list[dict] = []
    for node in root.iter(_w("fldChar"), _w("instrText"), _w("t")):
        if node.tag == _w("fldChar"):
            kind = node.get(_w("fldCharType"))
            if kind == "begin":
                stack.append({"instr": "", "shown": [], "showing": False})
            elif kind == "separate" and stack:
                stack[-1]["showing"] = True
            elif kind == "end" and stack:
                f = stack.pop()
                m = _HYPERLINK_INSTR.search(f["instr"])
                if m:
                    out.append(Link(m.group(1), re.sub(r"\s+", " ", "".join(f["shown"])).strip()))
                if stack and stack[-1]["showing"]:
                    stack[-1]["shown"].extend(f["shown"])
        elif node.tag == _w("instrText"):
            if stack and not stack[-1]["showing"]:
                stack[-1]["instr"] += node.text or ""
        elif stack and stack[-1]["showing"]:
            if not any(a.tag == _w("del") for a in node.iterancestors()):
                stack[-1]["shown"].append(node.text or "")
    return out

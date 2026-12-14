"""Find citation links in a draft: Markdown links (inline, reference-style, HTML <a>) and Word hyperlinks.

A citation is a link whose target is an in-app URL (see the step 8 contract):
- case: /c/<code>/authorities?id=<authorityId>[&pin=<pinpointId>]
- legislation: /c/<code>/legislation?section=<sectionId> (or ?inst=<instrumentId> for a whole instrument)
Nothing is guessed from visible text. Pure parsing, no database.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlsplit

from lxml import etree

TOA_PARAM = "toa"  # marks the entries of an inserted table of authorities; they are not citations themselves

_PATH = re.compile(r"^/c/([^/]+)/(authorities|legislation)/?$")


@dataclass
class Link:
    href: str
    text: str


@dataclass
class Ref:
    """What a citation link points at (ids as written; not yet checked)."""

    kind: str  # "case" | "legislation"
    code: str
    authority: str = ""
    pin: str = ""
    section: str = ""
    inst: str = ""
    toa: bool = False
    extra: dict = field(default_factory=dict)


def classify(href: str) -> Ref | None:
    """A Ref when the href looks like an in-app citation link, else None (ordinary links are ignored)."""
    try:
        parts = urlsplit((href or "").strip())
    except ValueError:
        return None
    if parts.scheme and parts.scheme not in ("http", "https"):
        return None
    m = _PATH.match(parts.path)
    if not m:
        return None
    q = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
    code = unquote(m.group(1))
    toa = q.get(TOA_PARAM, "") not in ("", "0")
    if m.group(2) == "authorities":
        if "id" not in q or q.get("tab"):
            return None  # the authorities list or the arguments tab, not a case
        return Ref("case", code, authority=q["id"].strip(), pin=q.get("pin", "").strip(), toa=toa)
    if "section" in q:
        return Ref("legislation", code, section=q["section"].strip(), toa=toa)
    if "inst" in q:
        return Ref("legislation", code, inst=q["inst"].strip(), toa=toa)
    return None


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
        found.append((m.start(), Link(href, plain_text(_html_unescape(m.group(2))))))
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
                found.append((i, Link(parsed[0], plain_text(inner))))
                i = parsed[1]
                continue
        elif nxt == "[":
            close = _close_bracket(text, end + 1)
            if close != -1:
                label = text[end + 2:close] or inner
                href = defs.get(_norm_label(label))
                if href is not None:
                    found.append((i, Link(href, plain_text(inner))))
                    i = close + 1
                    continue
        elif defs:
            href = defs.get(_norm_label(inner))
            if href is not None:
                found.append((i, Link(href, plain_text(inner))))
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


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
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
            rels = _rels(z, part)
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

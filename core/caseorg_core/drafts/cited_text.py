"""A saved draft as the citation check reads it: paragraphs, quotations, and the places that name a source.

Pure parsing of the saved Markdown or Word file; no database. Nothing is guessed: a quotation is words in quotation
marks, a quote block, or a Word paragraph in a quote style; a source is named by a link, or by a label such as
``EV-0042 p. 1``. Whether a label belongs to the case is for ``citation_check`` to say.

A prepared draft is kept in memory by the fingerprint of its text and file, because a Word file takes a while to read.
Only its words are kept: every permission is asked again each time.
"""

from __future__ import annotations

import hashlib
import html
import io
import re
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import cached_property
from threading import Lock
from urllib.parse import parse_qs, unquote, urlsplit

from lxml import etree

from caseorg_core.citations.quote_compare import Words, read

from . import text_links, word_text
from .models import WorkingDocument, WorkingRevision

ITEM, OTHER, MARKER = "item", "other", "marker"  # what a Mention names: a file of a case, something else, nothing yet

LABEL = r"[A-Z0-9]{1,10}-\d{1,8}"
_LABEL_ONLY = re.compile(rf"^{LABEL}$")
_LABEL = re.compile(rf"(?<![\w/=\-])(?P<label>{LABEL})(?!\w|-\w|\.\w)")
_PLACE = re.compile(
    r"(?:[\s,(]*v(?:ersion)?\.?\s*(?P<version>\d{1,4})\b)?"
    r"(?:[\s,:;(·—–-]*(?:at\s+)?(?:PDF\s+)?(?:(?P<many>pp|pages)|(?:page|pg|p))\.?\s*"
    r"(?P<pages>\d{1,6}(?:\s*(?:[-–—,&]|and|to)\s*\d{1,6})*))?",
    re.IGNORECASE,
)
_PAGE_STEP = re.compile(r"(\d+)|([-–—]|to)", re.IGNORECASE)
_MARKER = re.compile(r"\[\s*source needed\s*\]", re.IGNORECASE)
_ITEM_PATH = re.compile(r"^/c/([^/]+)/(?:read|evidence|evidence-emails|chats|correspondence)/([^/]+)/?$")
_MARKED = (
    re.compile(r'(?<!\w)["“”„]([^"“”„]+)["“”]'),
    re.compile(r"«([^«»]+)»"),
    re.compile(r"「([^「」]+)」"),
    re.compile(r"『([^『』]+)』"),
    re.compile(r"(?<!\w)‘([^‘’]+(?:’\w[^‘’]*)*)’(?!\w)"),
)
_UNCLOSED = re.compile(r"“([^“”\"]+)$")
_DASH = re.compile(r"^\s*(?:>\s*)*[—–-]")
_TAG = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]*(?:\s[^<>\n]*)?/?>")  # not an address such as <name@example.com>
MAX_PAGES = 200  # of one reference; "pp. 1–9999" is a slip, not a citation of ten thousand pages


@dataclass
class Paragraph:
    text: str
    heading: bool = False
    quoted: bool = False  # a quote block, or a Word quote style
    links: list[tuple[int, int, text_links.Link]] = field(default_factory=list)
    notes: list[int] = field(default_factory=list)  # paragraphs of the footnotes it cites
    line: int | None = None  # where it starts in the Markdown text, from 1
    span: tuple[int, int] | None = None  # its place in the Markdown text


@dataclass
class Mention:
    kind: str
    paragraph: int
    start: int
    end: int
    text: str
    code: str = ""  # of a link: the case it opens in
    label: str = ""
    version: int | None = None
    pages: tuple[int, ...] = ()
    href: str = ""  # of a link to something else than a file of the case
    link: text_links.Link | None = None  # a link that opens a file of a case


@dataclass
class Quotation:
    paragraph: int
    last: int  # the last paragraph of a quote block
    start: int
    end: int
    parts: list[str]
    block: bool = False

    @cached_property
    def words(self) -> Words:
        return read("\n\n".join(self.parts))


@dataclass
class DraftText:
    paragraphs: list[Paragraph]
    mentions: list[Mention]
    quotations: list[Quotation]
    index: object = None  # what ``passages`` prepares from these words
    raw: str = ""  # the Markdown as saved: a source's own words may look like Markdown, such as "[list](now)"

    @cached_property
    def words(self) -> Words:
        """The words of every paragraph; ``part_of`` gives the paragraph's number."""
        return read([p.text for p in self.paragraphs])

    @cached_property
    def raw_words(self) -> Words:
        return read(self.raw)


# ------------------------------------------------------------------ what names a source


def _pages(many: str | None, raw: str | None) -> tuple[int, ...]:
    if not raw:
        return ()
    out: list[int] = []
    through = False
    for number, dash in _PAGE_STEP.findall(raw):
        if dash:
            through = True
            continue
        n = int(number)
        if through and out:
            if not 0 < n - out[-1] <= MAX_PAGES:
                break
            out += range(out[-1] + 1, n + 1)
        elif out and not many:
            break  # "p. 1, 3 March": the second number is not a page
        else:
            out.append(n)
        through = False
    return tuple(out[:MAX_PAGES])


def _number(value: str) -> int | None:
    return int(value) if value.isdigit() and len(value) < 10 else None


def _linked(href: str) -> tuple[str, str, int | None, int | None] | None:
    """(case code, label, version, page) when the link opens one file of a case."""
    try:
        parts = urlsplit((href or "").strip())
    except ValueError:
        return None
    if parts.scheme == "caseorg":
        if parts.netloc in ("evidence", "read", "correspondence") and _LABEL_ONLY.match(label := parts.path.strip("/")):
            return "", label, None, None
        return None
    m = _ITEM_PATH.match(parts.path) if parts.scheme in ("", "http", "https") else None
    label = unquote(m.group(2)) if m else ""
    if not _LABEL_ONLY.match(label):
        return None
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    return unquote(m.group(1)), label, _number(q.get("v", "")), _number(q.get("page", ""))


def _mentions(index: int, p: Paragraph) -> list[Mention]:
    out: list[Mention] = []
    taken: list[tuple[int, int]] = []
    for start, end, link in p.links:
        found = _linked(link.href)
        if found is None:
            inside = _LABEL.search(link.text)
            if inside is None or "/c/" in link.href:
                out.append(Mention(OTHER, index, start, end, link.text, href=link.href))
                taken.append((start, end))
            continue  # an outside link on a label: the label itself counts
        code, label, version, page = found
        at = _PLACE.match(p.text, end)
        said = _LABEL.search(link.text)
        inner = _PLACE.match(link.text, said.end()) if said else None
        pages = (page,) if page else ()
        for place in (inner, at):
            if place is None:
                continue
            version = version or _number(place["version"] or "")
            written = _pages(place["many"], place["pages"])
            # The words the reader sees decide; "pp. 2–3" over a link that opens page 2 cites both.
            if written and (not pages or pages[0] in written or place is inner):
                pages = written
                end = max(end, place.end() if place is at else end)
        out.append(Mention(ITEM, index, start, end, p.text[start:end], code, label, version, pages, link=link))
        taken.append((start, end))
    for m in _LABEL.finditer(p.text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        place = _PLACE.match(p.text, m.end())
        out.append(Mention(ITEM, index, m.start(), place.end(), p.text[m.start():place.end()], "", m["label"],
                           _number(place["version"] or ""), _pages(place["many"], place["pages"])))
    out += [Mention(MARKER, index, m.start(), m.end(), m.group()) for m in _MARKER.finditer(p.text)]
    return sorted(out, key=lambda x: x.start)


# ------------------------------------------------------------------ quotations


def _without_citation(text: str, mentions: list[Mention]) -> str:
    """A quote block without the reference at its end: "> words (EV-0042 p. 1)" or "> — EV-0042 p. 1"."""
    lines = text.split("\n")
    if mentions and len(lines) > 1 and _DASH.match(lines[-1]) and mentions[-1].start >= len(text) - len(lines[-1]):
        return "\n".join(lines[:-1])
    if mentions and not text[mentions[-1].end:].strip(" \t).,;]"):
        return text[:mentions[-1].start].rstrip(" \t([—–-")
    return text


def _quotations(paragraphs: list[Paragraph], mentions: dict[int, list[Mention]]) -> list[Quotation]:
    out: list[Quotation] = []
    for i, p in enumerate(paragraphs):
        if p.heading or not p.text.strip():
            continue
        if p.quoted:
            if _DASH.match(p.text) and mentions.get(i) and out and out[-1].last == i - 1:
                continue  # the citation line under a quotation, in the same style
            words = _without_citation(p.text, mentions.get(i, []))
            before = out[-1] if out and out[-1].block and out[-1].last == i - 1 else None
            if before is not None and not mentions.get(before.last):
                before.parts.append(words)
                before.last, before.end = i, len(p.text)
            else:
                out.append(Quotation(i, i, 0, len(p.text), [words], block=True))
            continue
        found = sorted((m.start(), m.end(), m.group(1)) for pattern in _MARKED for m in pattern.finditer(p.text))
        end = 0
        for a, b, words in found:
            if a >= end:  # a quotation inside a quotation is part of it
                out.append(Quotation(i, i, a, b, [words]))
                end = b
        if (m := _UNCLOSED.search(p.text)) and m.start() >= end:  # it goes on in the next paragraph
            out.append(Quotation(i, i, m.start(), m.end(), [m.group(1)]))
    return out


def _assemble(paragraphs: list[Paragraph]) -> DraftText:
    by_paragraph = {i: _mentions(i, p) for i, p in enumerate(paragraphs) if not p.heading and p.text.strip()}
    return DraftText(paragraphs, [m for i in sorted(by_paragraph) for m in by_paragraph[i]],
                     _quotations(paragraphs, by_paragraph))


def plain_line(text: str) -> str:
    """Quoted words on one line, without the marks of a quote block."""
    return " ".join(re.sub(r"^\s*(?:>\s?)+", "", text, flags=re.MULTILINE).split())


# ------------------------------------------------------------------ Markdown


_HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s|$)")
_QUOTE = re.compile(r"^\s{0,3}>")
_ITEM_START = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])\s+\S")
_ROW = re.compile(r"^\s*\|")
_ADDRESS = re.compile(r"^\s*(?:[/#]|www\.|[a-z][a-z0-9+.\-]*:)", re.IGNORECASE)  # "[the list](now)" is just words


def _line_kind(line: str) -> str:
    if not line.strip():
        return "blank"
    for kind, pattern in (("heading", _HEADING), ("quote", _QUOTE), ("row", _ROW), ("item", _ITEM_START)):
        if pattern.match(line):
            return kind
    return "text"


def from_markdown(text: str) -> DraftText:
    source = text_links.without_code_blocks(text)
    links = [link for link in text_links.markdown_links(text) if _ADDRESS.match(link.href)]
    groups: list[tuple[str, int, int]] = []
    at = 0
    open_group = False
    for line in source.splitlines(keepends=True):
        kind, end = _line_kind(line), at + len(line)
        joins = open_group and (
            kind == groups[-1][0] == "quote" or (kind == "text" and groups[-1][0] in ("text", "item")))
        if joins:
            groups[-1] = (groups[-1][0], groups[-1][1], end)
        elif kind != "blank":
            groups.append((kind, at, end))
        open_group = kind not in ("blank", "heading", "row")
        at = end
    paragraphs = []
    k, line, counted = 0, 1, 0
    for kind, start, end in groups:
        while k < len(links) and links[k].start < start:
            k += 1
        out, marks, pos = "", [], start
        while k < len(links) and links[k].start < end:
            link = links[k]
            out += _plain(source[pos:link.start])
            marks.append((len(out), len(out) + len(link.text), link))
            out += link.text
            pos = max(pos, link.end)
            k += 1
        out += _plain(source[pos:end])
        line += source.count("\n", counted, start)
        counted = start
        paragraphs.append(Paragraph(out.rstrip(), kind == "heading", kind == "quote", marks, line=line, span=(start, end)))
    draft = _assemble(paragraphs)
    draft.raw = text
    return draft


def _plain(md: str) -> str:
    return text_links.unescape(html.unescape(_TAG.sub("", md)))


# ------------------------------------------------------------------ Word


W = word_text.W
_NOTES = (("footnote", "word/footnotes.xml"), ("endnote", "word/endnotes.xml"))
_HIDDEN = (W + "del", W + "moveFrom", word_text.FALLBACK)


def _styles(z: zipfile.ZipFile, parser) -> dict[str, str]:
    """{style id: names of the style and those it is based on}. Word keeps its own styles' names in English."""
    if "word/styles.xml" not in z.namelist():
        return {}
    own, based = {}, {}
    for style in etree.fromstring(z.read("word/styles.xml"), parser).iter(W + "style"):
        key = style.get(W + "styleId")
        name, base = style.find(W + "name"), style.find(W + "basedOn")
        own[key] = (name.get(W + "val") or "").casefold() if name is not None else ""
        based[key] = base.get(W + "val") if base is not None else None
    out = {}
    for key in own:
        names, step = [], key
        while step in own and len(names) < 10:
            names.append(own[step])
            step = based[step]
        out[key] = "\n".join(names)
    return out


def _word_paragraphs(root, styles: dict[str, str], rels: dict[str, str], notes: dict) -> list[Paragraph]:
    out = []
    for p in root.iter(W + "p"):
        if any(a.tag in _HIDDEN or (a.tag == W + "tr" and a.find(f"{W}trPr/{W}del") is not None)
               for a in p.iterancestors()):
            continue
        style = p.find(f"{W}pPr/{W}pStyle")
        names = styles.get(style.get(W + "val"), "") if style is not None else ""
        text = word_text.paragraph_text(p)
        marks, pos = [], 0
        for link in text_links.links_under(p, rels):
            at = text.find(link.text, pos) if link.text else -1
            if at >= 0:
                marks.append((at, at + len(link.text), link))
                pos = at + len(link.text)
        para = Paragraph(text, bool(re.search(r"^(heading|title|toc|table of)", names, re.MULTILINE)),
                         "quote" in names, marks)
        para.notes = [(kind, ref.get(W + "id")) for kind, _ in _NOTES for ref in p.iter(f"{W}{kind}Reference")
                      if (kind, ref.get(W + "id")) in notes]
        out.append(para)
    return out


def from_word(data: bytes) -> DraftText:
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        styles = _styles(z, parser)
        notes: dict[tuple[str, str], list[Paragraph]] = {}
        for kind, part in _NOTES:
            if part in names:
                rels = text_links.relationships(z, part)
                for note in etree.fromstring(z.read(part), parser).iter(W + kind):
                    notes[kind, note.get(W + "id")] = _word_paragraphs(note, styles, rels, {})
        body = etree.fromstring(z.read("word/document.xml"), parser)
        paragraphs = _word_paragraphs(body, styles, text_links.relationships(z, "word/document.xml"), notes)
    placed: dict[tuple[str, str], list[int]] = {}
    for para in list(paragraphs):  # the notes follow the body, each once, in the order they are cited
        numbers = []
        for key in para.notes:
            if key not in placed:
                placed[key] = list(range(len(paragraphs), len(paragraphs) + len(notes[key])))
                paragraphs += notes[key]
            numbers += placed[key]
        para.notes = numbers
    return _assemble(paragraphs)


# ------------------------------------------------------------------ one revision


_KEPT: OrderedDict[tuple, DraftText] = OrderedDict()
_KEEP = 8
_LOCK = Lock()


def of_revision(revision: WorkingRevision, document_format: str) -> DraftText:
    word = document_format == WorkingDocument.Format.DOCX
    key = (word, hashlib.sha256(revision.text.encode()).hexdigest(), revision.blob.sha256 if word else "")
    with _LOCK:
        if key in _KEPT:
            _KEPT.move_to_end(key)
            return _KEPT[key]
    if word:
        try:
            draft = from_word(revision.blob.path.read_bytes())
        except (OSError, KeyError, zipfile.BadZipFile, etree.XMLSyntaxError):
            # Its words are saved with the revision; styles and links are not.
            draft = _assemble([Paragraph(line) for line in revision.text.splitlines()])
    else:
        draft = from_markdown(revision.text)
    with _LOCK:
        _KEPT[key] = draft
        while len(_KEPT) > _KEEP:
            _KEPT.popitem(last=False)
    return draft

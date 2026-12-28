"""Read provincial laws into plain sections, safely and offline (no network, no entities, size caps).

- Ontario e-Laws (undocumented JSON from ontario.ca/laws/api/v2): `content` is HTML whose
  paragraphs carry classes: heading1/Pheading1 (path), headnote (the next section's heading),
  section (`<b>4 </b>` — the label comes from this number text, never the `BK` bookmark),
  subsection, paragraph/clause, subpara/subclause, definition, schedule. `citation` spans are
  amendment history and are left out of the text. Regulations add a `-e` suffix to classes.
- BC Laws XML (act:act / bcl:section …). Written from the element names BC documents
  (github.com/bcgov/bc-laws-api, the sample XSL); not yet checked against a live answer
  because BC Laws was returning 502. Elements are matched by local name so a namespace change
  does not break it.
- Plain text (A2AJ's unofficial text, or a saved page that is not recognised) is split by
  heuristics: a line starting "6 (1)", "6 " or "6." with a number higher than the last one
  starts a section; markdown "##" headings and "Part 1"/"Division 2" lines form the path.
  Such instruments are marked `structured = False`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date

from lxml import etree, html as lxml_html

from caseorg_core.extraction import html_encoding, html_layout

from .parser import MAX_TEXT_CHARS, TRUNCATED, ParsedInstrument, ParsedSection, ParseError, _dedupe

MAX_ONTARIO_BYTES = 40 * 1024 * 1024  # the Rules of Civil Procedure answer is ~1.6 MB
MAX_BC_BYTES = 40 * 1024 * 1024
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_SITEMAP_BYTES = 20 * 1024 * 1024
MAX_SECTIONS = 20_000
MAX_TITLE = 500

_WS = re.compile(r"[ \t\r\f\v    ​]+")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TRAILING_SEMIS = re.compile(r"(?:\s+;)+\s*$")
_ON_LABEL = re.compile(r"^\d+(?:\.\d+)*(?:\s*[-–]\s*\d+(?:\.\d+)*)?[A-Za-z]?$")
_REPEALED = re.compile(
    r"(?:Repealed|Revoked|Spent)(?:[.,:]?\s+(?=(?:\d{4}\b|[A-Z]\.|SBC\b|O\.?\s*Reg\b)).+)?[.:]?",
    re.IGNORECASE,
)


def clean(s: str | None) -> str:
    return _WS.sub(" ", _CTRL.sub("", s or "")).strip()


def _cap(text: str) -> str:
    if len(text) > MAX_TEXT_CHARS:
        return text[:MAX_TEXT_CHARS].rstrip() + TRUNCATED
    return text


def _iso_date(raw) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def is_repealed(text: str) -> bool:
    marker = text.strip().removesuffix(".")
    if marker.startswith("[") and marker.endswith("]"):
        marker = marker[1:-1].strip()
    return len(marker.splitlines()) == 1 and bool(_REPEALED.fullmatch(marker))


class _Builder:
    """Collects sections in order with unique labels."""

    def __init__(self):
        self.sections: list[ParsedSection] = []
        self.used: dict[str, int] = {}
        self.current: dict | None = None

    def start(self, label: str, *, heading: str = "", path: str = "", anchor: str = "", lines=None) -> None:
        self.finish()
        if len(self.sections) >= MAX_SECTIONS:
            raise ParseError("The law has more sections than the app accepts.")
        self.current = {"label": _dedupe(clean(label) or "Text", self.used), "heading": clean(heading)[:1000],
                        "path": path[:1000], "anchor": anchor[:120], "lines": list(lines or [])}

    def line(self, text: str, depth: int = 0) -> None:
        text = clean(text)
        if not text:
            return
        if self.current is None:
            self.start("Preamble")
        self.current["lines"].append("  " * depth + text)

    def finish(self) -> None:
        cur = self.current
        if cur is None:
            return
        self.current = None
        text = _cap("\n".join(cur["lines"]).strip())
        self.sections.append(ParsedSection(
            label=cur["label"], heading=cur["heading"], path=cur["path"], text=text, order=len(self.sections) + 1,
            anchor=cur["anchor"] or _anchor(cur["label"]), repealed=is_repealed(text),
        ))


def _anchor(label: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9.\-]+", "-", label).strip("-")
    return f"s-{slug}"[:120]


class _Path:
    def __init__(self):
        self.levels: dict[int, str] = {}

    def set(self, level: int, text: str) -> None:
        for lv in [lv for lv in self.levels if lv >= level]:
            del self.levels[lv]
        if text:
            self.levels[level] = text

    def append(self, level: int, text: str) -> None:
        if level in self.levels and text:
            self.levels[level] = f"{self.levels[level]} — {text}"
        else:
            self.set(level, text)

    def __str__(self) -> str:
        return " › ".join(self.levels[k] for k in sorted(self.levels))


# ------------------------------------------------------------------ HTML (Ontario e-Laws, saved pages)


def _html_parser() -> lxml_html.HTMLParser:
    return lxml_html.HTMLParser(no_network=True, remove_comments=True, remove_pis=True, remove_blank_text=False)


def parse_html(text: str):
    if not text or not text.strip():
        raise ParseError("The page is empty.")
    try:
        root = lxml_html.document_fromstring(html_encoding.decoded_markup(text), parser=_html_parser())
    except (etree.ParserError, ValueError) as exc:
        raise ParseError("The page could not be read as HTML.") from exc
    html_layout.remove_hidden(root)
    for bad in root.xpath("//script|//style|//noscript|//template"):
        if bad.getparent() is not None:
            bad.drop_tree()
    return root


def _classes(el) -> list[str]:
    return (el.get("class") or "").split()


def _on_class(el) -> str:
    """'subsection-e' → 'subsection'; French ('-f') paragraphs → ''."""
    classes = _classes(el)
    if not classes or "hidden" in classes or any(c.endswith("-f") for c in classes):
        return ""
    names = [c.removesuffix("-e") for c in classes]
    # A saved page can put a layout class before its semantic one.
    for name in names:
        if name in ON_CLASSES or name.startswith(("schedule", *ON_SKIP_PREFIX)):
            return name
    return names[0]


def _at_start(node, paragraph) -> bool:
    """Empty bookmarks and wrappers may precede the printed section number."""
    while node is not paragraph:
        parent = node.getparent()
        if clean(parent.text):
            return False
        for sibling in node.itersiblings(preceding=True):
            if clean(sibling.text_content()) or clean(sibling.tail):
                return False
        node = parent
    return True


def _drop_citations(el) -> None:
    for span in el.xpath(".//*[@class]"):
        if ("citation" in _classes(span) or "citation-e" in _classes(span)) and span.getparent() is not None:
            span.drop_tree()


def _lines_of(el) -> list[str]:
    for br in el.iter("br"):
        br.tail = "\n" + (br.tail or "")
    raw = "".join(el.itertext())
    # Separators left between removed amendment citations ("… court. ; ;") are dropped.
    return [c for c in (_TRAILING_SEMIS.sub("", clean(x)) for x in raw.split("\n")) if c]


def _tidy(text: str) -> str:
    """'Repealed:' left after removing the amendment citation → 'Repealed.'."""
    text = clean(text)
    text = re.sub(r"^(Repealed|Revoked|Spent)\s*:$", r"\1.", text)
    return text.rstrip(":").strip() if re.match(r"^\(\S+\)\s+(Repealed|Revoked|Spent):?$", text) else text


ON_HEADINGS = {
    "Pheadingx": 0, "headingx": 1, "partnum": 0, "partnumRevoked": 0, "headingpart": 0,
    "heading1": 1, "Pheading1": 1, "heading2": 2, "Pheading2": 2, "heading3": 3, "Pheading3": 3,
}
ON_HEADING_CONT = {"partheading": 0, "Ppartheading": 0}
ON_DEPTH = {
    "subsection": 0, "Ssubsection": 0, "Ssection": 0, "paranoindt": 0, "note": 0, "Pnote": 0, "ruleb": 0,
    "paragraph": 1, "clause": 1, "Sclause": 1, "definition": 1, "firstdef": 1, "Sdefinition": 1,
    "equation": 1, "equationind2": 2, "equationind3": 3, "equationind4": 4,
    "subpara": 2, "subclause": 2, "defclause": 2, "Ssubclause": 2,
    "subsubpara": 3, "subsubclause": 3,
}
ON_SKIP_PREFIX = ("TOC", "toc", "footnote", "line", "comment", "shorttitle", "regnumber", "regtitle", "version",
                  "MsoNormal", "Pfootnote", "chapter", "MsoFootnote")


ON_CLASSES = set(ON_HEADINGS) | set(ON_HEADING_CONT) | set(ON_DEPTH) | {
    "section", "table", "tableheading", "headnote", "headnoteitalic",
}


def looks_like_ontario(root) -> bool:
    n = 0
    for p in root.iter("p"):
        if _on_class(p) in ("section", "headnote", "Ssection"):
            n += 1
            if n >= 2:
                return True
    return False


def parse_ontario_html(content: str, *, kind: str, code: str) -> ParsedInstrument:
    root = parse_html(content)
    out = ParsedInstrument(kind=kind, code=code)
    b = _Builder()
    path = _Path()
    pending_heading = ""
    pending_lines: list[str] = []
    last_cls = ""
    in_schedule = False
    blocks = [el for el in root.iter("p", "table") if not any(a.tag == "table" for a in el.iterancestors())]
    for el in blocks:
        if el.tag == "table":
            if el.xpath('.//p[starts-with(@class, "TOC")]') or "hidden" in _classes(el):
                continue
            for row in el.iter("tr"):
                if next(row.iterancestors("table"), None) is not el:
                    continue
                line = _table_row(row)
                if line.strip(" |"):
                    b.line(line)
            last_cls = "table"
            continue
        cls = _on_class(el)
        if not cls or cls == "table" or cls.startswith(ON_SKIP_PREFIX):
            continue
        if cls not in ("Pnote", "note"):
            _drop_citations(el)  # amendment history; a pending-amendment note keeps its reference
        if cls == "tableheading" or ((cls in ON_HEADINGS or cls.startswith("schedule"))
                                     and _SCHEDULE_START.match(" ".join(_lines_of(el)))):
            cls = "schedule"
        if in_schedule and (cls in ON_HEADINGS or cls in ON_HEADING_CONT):
            b.line(" ".join(_lines_of(el)))
        elif cls in ON_HEADINGS:
            path.set(ON_HEADINGS[cls], " ".join(_lines_of(el)))
        elif cls in ON_HEADING_CONT:
            text = " ".join(_lines_of(el))
            if last_cls in ("partnum", "partnumRevoked"):
                path.append(ON_HEADING_CONT[cls], text)
            else:
                path.set(ON_HEADING_CONT[cls], text)
        elif cls == "headnote":
            text = " ".join(_lines_of(el))
            if pending_heading:
                pending_lines.append(text)
            else:
                pending_heading = text
        elif cls == "headnoteitalic":
            pending_lines.append(" ".join(_lines_of(el)))
        elif cls == "section":
            anchor = ""
            for a in el.iter("a"):
                if a.get("name"):
                    anchor = a.get("name")
                    break
            label = ""
            bold = next(el.iter("b", "strong"), None)
            if bold is not None:
                candidate = clean(bold.text_content()).removesuffix(".")
                # An emphasized number inside a sentence belongs to its text.
                if _ON_LABEL.fullmatch(candidate) and _at_start(bold, el):
                    label = candidate
                    bold.drop_tree()
            text = _tidy(" ".join(_lines_of(el)))
            if not label:
                m = re.match(r"^(\d+(?:\.\d+)*[A-Za-z]?)(?:\.?\s+|(?=\(\d)|$)(.*)$", text)
                if m:
                    label, text = m.group(1), m.group(2)
            if not label:
                b.line(text)
                continue
            b.start(label, heading=pending_heading, path=str(path), anchor=anchor,
                    lines=[clean(x) for x in pending_lines])
            in_schedule = False
            pending_heading, pending_lines = "", []
            b.line(text)
        elif cls == "schedule" or cls.startswith("schedule"):
            lines = _lines_of(el)
            if not lines:
                continue
            anchor = next((a.get("name") for a in el.iter("a") if a.get("name")), "")
            first = re.sub(r"\s+(Revoked|Repealed)\s*:?\s*$", "", lines[0])
            b.start(_schedule_label(first), heading=" ".join(lines[1:]), path="", anchor=anchor)
            if first != lines[0]:
                b.line("Revoked." if "Revoked" in lines[0] else "Repealed.")
            pending_heading, pending_lines = "", []
            in_schedule = True
        else:
            for x in pending_lines + ([pending_heading] if pending_heading else []):
                b.line(x)
            pending_heading, pending_lines = "", []
            depth = ON_DEPTH.get(cls, 0)
            text = _tidy(" ".join(_lines_of(el)))
            if cls in ("Pnote", "note") and not text.lower().startswith("note"):
                text = f"Note: {text}"
            b.line(text, depth)
        last_cls = cls
    b.finish()
    out.sections = b.sections
    if not out.sections:
        raise ParseError("No sections were found in the Ontario text.")
    return out


_SCHEDULE_START = re.compile(r"^(SCHEDULE|FORM|APPENDIX|TARIFF|TABLE OF FORMS)\b", re.IGNORECASE)


def _schedule_label(raw: str) -> str:
    raw = clean(raw)
    m = re.match(r"^(SCHEDULE|FORM|APPENDIX|TARIFF|TABLE)\b(.*)$", raw, re.IGNORECASE)
    if raw.upper().startswith("TABLE OF FORMS"):
        return "Table of forms"
    if m:
        return (m.group(1).capitalize() + m.group(2)).strip()[:80]
    return raw[:80] or "Schedule"


@dataclass
class OntarioLaw:
    parsed: ParsedInstrument
    title: str
    citation: str
    currency_date: date | None
    repealed: bool


def _need(data: dict, key: str, kinds: tuple) -> object:
    if key not in data:
        raise ParseError(f"Ontario's answer is missing '{key}'; its format may have changed.")
    value = data[key]
    if not isinstance(value, kinds):
        raise ParseError(f"Ontario's answer has an unexpected '{key}'; its format may have changed.")
    return value


def _html_text(fragment: str) -> str:
    if not fragment or not fragment.strip():
        return ""
    try:
        return clean(lxml_html.fragment_fromstring(fragment, create_parent="div", parser=_html_parser()).text_content())
    except (etree.ParserError, ValueError):
        return ""


def parse_ontario(data: bytes, *, kind: str, ref: str) -> OntarioLaw:
    """One law from ontario.ca/laws/api/v2/legislation/en/doc-search/<statute|regulation>/<ref>."""
    if len(data) > MAX_ONTARIO_BYTES:
        raise ParseError("Ontario's answer is larger than the app accepts.")
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ParseError("Ontario's answer was not the expected JSON.") from exc
    if not isinstance(doc, dict):
        raise ParseError("Ontario's answer was not the expected JSON object.")
    content = _need(doc, "content", (str,))
    title = clean(str(_need(doc, "title", (str,))))
    names = doc.get("actName") if isinstance(doc.get("actName"), dict) else {}
    act_name = clean(names.get("en") if isinstance(names.get("en"), str) else "")
    parsed = parse_ontario_html(content, kind=kind, code=ref)
    if kind == "regulation":
        volume = clean(doc.get("volume") if isinstance(doc.get("volume"), str) else "")
        citation = volume or _html_text(doc.get("regNmber") or "")
        short = title
        enabling = clean(doc.get("actTitle") if isinstance(doc.get("actTitle"), str) else "") or act_name
        parsed.long_title = f"{title}, a regulation under the {enabling}" if enabling else title
    else:
        short = act_name or title
        citation = title[len(act_name) + 2:] if act_name and title.startswith(act_name + ", ") else ""
        parsed.long_title = title
    parsed.short_title = short[:MAX_TITLE]
    parsed.long_title = parsed.long_title[:5000]
    parsed.citation = citation[:200]
    currency = _iso_date(doc.get("dateFrom"))
    parsed.in_force_start = currency
    state = str(doc.get("state") or "").lower()
    parsed.repealed = state in ("repealed", "revoked")
    return OntarioLaw(parsed=parsed, title=parsed.short_title, citation=parsed.citation, currency_date=currency,
                      repealed=parsed.repealed)


# ------------------------------------------------------------------ Ontario catalogue (sitemaps)


def _xml_parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False,
                           huge_tree=False, remove_comments=True, remove_pis=True)


def refuse_entities(data: bytes) -> None:
    head = data[:200_000]
    if b"<!ENTITY" in head or (b"<!DOCTYPE" in head and b"[" in head.split(b"<!DOCTYPE", 1)[1][:2000]):
        raise ParseError("The file declares XML entities, which the app does not read.")


def _local(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def parse_ontario_sitemap(data: bytes, *, kind: str) -> list[dict]:
    """[{ref, kind, title, citation, official_url, currency_date, last_modified}] from one e-Laws sitemap."""
    if len(data) > MAX_SITEMAP_BYTES:
        raise ParseError("The Ontario catalogue is larger than the app accepts.")
    refuse_entities(data)
    try:
        root = etree.fromstring(data, _xml_parser())
    except etree.XMLSyntaxError as exc:
        raise ParseError("The Ontario catalogue could not be read.") from exc
    folder = "statute" if kind == "act" else "regulation"
    rx = re.compile(rf"^https://www\.ontario\.ca/laws/{folder}/([A-Za-z0-9_]{{1,40}})$")
    rows: dict[str, dict] = {}
    for url in root:
        if _local(url) != "url":
            continue
        fields = {_local(c): clean(c.text) for c in url if _local(c)}
        m = rx.match(fields.get("loc", ""))
        if not m:
            continue
        if fields.get("state", "current") not in ("", "current"):
            continue
        full = fields.get("title", "")
        name = fields.get("act", "")
        if kind == "act":
            title = name or full
            citation = full[len(name) + 2:] if name and full.startswith(name + ", ") else ""
        else:
            title, citation = full, ""
            mm = re.match(r"^(.*?)\s*[-:–]\s*(.+)$", full)
            if mm and re.search(r"(Reg\.|Regulation|O\. Reg|R\.R\.O)", mm.group(1)):
                citation, title = mm.group(1), mm.group(2)
        rows[m.group(1)] = {
            "ref": m.group(1), "kind": kind, "title": (title or m.group(1))[:1000], "citation": citation[:300],
            "official_url": f"https://www.ontario.ca/laws/{folder}/{m.group(1)}",
            "currency_date": _iso_date(fields.get("datefrom")), "last_modified": _iso_date(fields.get("lastmod")),
        }
    return list(rows.values())


# ------------------------------------------------------------------ BC Laws XML


BC_NESTED = {"subsection": 0, "paragraph": 1, "subparagraph": 2, "clause": 3, "subclause": 4, "definition": 1}
BC_SKIP = {"hnote", "historicalnote", "multinote", "conseqnote", "marginalnote", "num", "currency", "oic",
           "scheduletitle"}
BC_TEXT = {"text", "transitionalhead", "centertext", "lefttext", "preambletext"}


def _bc_inline(el) -> str:
    parts: list[str] = []

    def walk(e, top=False):
        name = _local(e)
        if not top and name in BC_SKIP:
            if e.tail:
                parts.append(e.tail)
            return
        if name in ("term", "defterm"):
            parts.append("“" + "".join(e.itertext()) + "”")
        else:
            if e.text:
                parts.append(e.text)
            for c in e:
                if isinstance(c.tag, str):
                    walk(c)
                elif c.tail:
                    parts.append(c.tail)
        if not top and e.tail:
            parts.append(e.tail)

    walk(el, top=True)
    return re.sub(r"[\"“]“(.+?)”[\"”]", r"“\1”", clean("".join(parts)))


def _bc_num(el) -> str:
    for c in el:
        if _local(c) == "num":
            return clean("".join(c.itertext()))
    return ""


def _bc_child(el, name: str):
    for c in el:
        if _local(c) == name:
            return c
    return None


def _bc_block(el, depth: int, b: _Builder, *, label: str = "") -> None:
    first = True
    for c in el:
        name = _local(c)
        if not name or name in BC_SKIP:
            continue
        if name in BC_TEXT:
            text = _bc_inline(c)
            if first and label:
                text = f"{label} {text}"
                first = False
            b.line(text, depth)
        elif name in BC_NESTED:
            num = _bc_num(c)
            if num and not num.startswith("("):
                num = f"({num})"
            if first and label:
                b.line(label, depth)
                first = False
            _bc_block(c, BC_NESTED[name], b, label=num if name != "definition" else "")
        elif name in ("table", "tablegroup"):
            if first and label:
                b.line(label, depth)
                first = False
            for row in c.iter():
                if _local(row) in ("tablerow", "row", "tr"):
                    cells = [_bc_inline(x) for x in row if _local(x)]
                    line = " | ".join(cells)
                    if line.strip(" |"):
                        b.line(line, depth)
        else:
            text = _bc_inline(c)
            if text:
                b.line(text, depth)
    if first and label:
        b.line(label, depth)


def parse_bclaws(data: bytes, *, code: str) -> ParsedInstrument:
    """One BC Act or Regulation from BC Laws' document XML (unverified against a live answer; see module doc)."""
    if len(data) > MAX_BC_BYTES:
        raise ParseError("The BC Laws answer is larger than the app accepts.")
    refuse_entities(data)
    try:
        root = etree.fromstring(data, _xml_parser())
    except etree.XMLSyntaxError as exc:
        raise ParseError("The BC Laws answer was not well-formed XML.") from exc
    root_name = _local(root)
    if root_name not in ("act", "regulation", "reg"):
        raise ParseError(f"Unexpected BC Laws document ({root_name!r}).")
    kind = "act" if root_name == "act" else "regulation"
    out = ParsedInstrument(kind=kind, code=code)
    meta = {_local(c): c for c in root if _local(c)}
    title = _bc_inline(meta["title"]) if "title" in meta else ""
    out.short_title = title[:MAX_TITLE]
    out.long_title = title[:5000]
    if kind == "act":
        chapter = clean("".join(meta["chapter"].itertext())) if "chapter" in meta else ""
        year_el = meta.get("yearenacted")
        year = clean("".join(year_el.itertext())) if year_el is not None else ""
        prefix = "RSBC" if year_el is not None and (year_el.get("prefix") or "").upper().startswith("R") else "SBC"
        if chapter and year:
            out.citation = f"{prefix} {year}, c. {chapter}"
    else:
        regnum = meta.get("regnum")
        if regnum is None:
            regnum = meta.get("deposited")
        out.citation = clean("".join(regnum.itertext()))[:200] if regnum is not None else ""
    content = meta.get("content")
    if content is None:
        raise ParseError("The BC Laws document has no content.")
    b = _Builder()
    path = _Path()

    def walk(container) -> None:
        for el in container:
            name = _local(el)
            if name in ("part", "division"):
                level = 0 if name == "part" else 1
                num = _bc_num(el)
                text_el = _bc_child(el, "text")
                text = _bc_inline(text_el) if text_el is not None else ""
                head = f"{name.capitalize()} {num}".strip()
                parent = path.levels.copy()
                path.set(level, f"{head} — {text}" if text else head)
                walk(el)
                path.levels = parent
            elif name == "section":
                num = _bc_num(el)
                if not num:
                    raise ParseError("The BC Laws document contains a section without a number.")
                note = _bc_child(el, "marginalnote")
                b.start(num, heading=_bc_inline(note) if note is not None else "", path=str(path),
                        anchor=el.get("id") or "")
                _bc_block(el, 0, b)
            elif name in ("schedule", "appendix", "form"):
                title_el = _bc_child(el, "scheduletitle")
                if title_el is None:
                    title_el = _bc_child(el, "title")
                label = _schedule_label(_bc_inline(title_el) if title_el is not None else name)
                b.start(label, anchor=el.get("id") or "")
                path.levels.clear()
                for c in el:
                    if c is title_el:
                        continue
                    if _local(c) in ("section", "part", "division"):
                        walk(el)
                        break
                else:
                    _bc_block(el, 0, b)
            elif name == "preamble":
                b.start("Preamble")
                _bc_block(el, 0, b)
    walk(content)
    b.finish()
    for s in b.sections:
        s.text = s.text.replace("\n\n", "\n")
    out.sections = b.sections
    if not out.sections:
        raise ParseError("No sections were found in the BC Laws document.")
    return out


# ------------------------------------------------------------------ plain text (A2AJ, unrecognised pages)


_SEC = re.compile(r"^(\d{1,4}(?:\.\d{1,3}){0,3})(?:\.(?=\s)|(?=\s)|(?=\(\d))\s*(.*)$")
_STRUCT = re.compile(r"^(PART|Part|DIVISION|Division|SUBDIVISION|Subdivision)\s+([0-9IVXLC]+(?:\.\d+)?)\b\s*[—–:.-]?\s*(.*)$")
_SCHED = re.compile(r"^(SCHEDULE|Schedule|FORM|Form|APPENDIX|Appendix)\b(.*)$")
_ROMAN = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv"}


def _num_key(label: str) -> tuple:
    return tuple(int(x) for x in label.split("."))


def _md_inline(s: str) -> str:
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"“\1”", s)
    s = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"\1", s)
    return clean(s)


def _depth(line: str, last_letter: str) -> tuple[int, str]:
    m = re.match(r"^\(([0-9]+(?:\.[0-9]+)?|[a-z]{1,3}(?:\.\d+)?|[A-Z]{1,2})\)", line)
    if not m:
        return 0, last_letter
    tag = m.group(1)
    if tag[0].isdigit():
        return 0, last_letter
    if tag.isupper():
        return 3, last_letter
    if tag in _ROMAN and not (tag == "i" and last_letter == "h") and not (tag == "v" and last_letter == "u") \
            and not (tag == "x" and last_letter == "w"):
        return 2, last_letter
    return 1, tag


def _heading_candidate(line: str) -> bool:
    return 0 < len(line) <= 120 and not re.search(r"[.;:,]$", line) and not line.startswith("(") \
        and not _SEC.match(line)


def split_plain_text(text: str, *, kind: str, code: str, skip_lines: tuple[str, ...] = ()) -> ParsedInstrument:
    """Split unofficial plain text into sections by heuristics (structured = False)."""
    out = ParsedInstrument(kind=kind, code=code)
    b = _Builder()
    path = _Path()
    last_key: tuple | None = None
    last_letter = ""
    pending_heading = ""
    loose: list[str] = []  # lines before the first section, or between a section and the next heading
    skip = {clean(x).lower() for x in skip_lines if x}

    def flush_loose(keep_last_as_heading: bool) -> str:
        nonlocal loose
        heading = ""
        if keep_last_as_heading and loose and _heading_candidate(loose[-1]):
            heading = loose.pop()
        for x in loose:
            b.line(x, 0)
        loose = []
        return heading

    for raw in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        md = re.match(r"^(#{1,6})\s+(.*)$", raw.strip())
        line = _md_inline(md.group(2) if md else raw)
        if not line or line.lower() in skip:
            continue
        if md and len(md.group(1)) == 1 and not b.sections and b.current is None:
            continue  # the document title
        # HTML tables and Markdown tables both arrive as pipe-delimited rows.
        # A year in the first column must never swallow the next numbered section.
        if line.startswith("|") and line.endswith("|") and len(line) > 1:
            if pending_heading:
                loose.append(pending_heading)
                pending_heading = ""
            flush_loose(False)
            b.line(line[1:-1])
            continue
        st = _STRUCT.match(line)
        if st and (md or len(line) <= 150):
            flush_loose(False)
            level = 0 if st.group(1).lower() == "part" else (1 if st.group(1).lower() == "division" else 2)
            head = f"{st.group(1).capitalize()} {st.group(2)}"
            path.set(level, f"{head} — {st.group(3)}" if st.group(3) else head)
            pending_heading = ""
            continue
        sc = _SCHED.match(line)
        if sc and (md or len(line) <= 120) and (b.sections or b.current):
            flush_loose(False)
            b.start(_schedule_label(line))
            path.levels.clear()
            last_key = None
            continue
        if md:
            flush_loose(False)
            pending_heading = line
            continue
        m = _SEC.match(line)
        if m:
            key = _num_key(m.group(1))
            if last_key is None or key > last_key:
                heading = pending_heading or flush_loose(True)
                flush_loose(False)
                b.start(m.group(1), heading=heading, path=str(path))
                pending_heading = ""
                last_key = key
                last_letter = ""
                if m.group(2):
                    b.line(m.group(2), 0)
                continue
        if pending_heading:
            loose.append(pending_heading)
            pending_heading = ""
        if b.current is None or _heading_candidate(line):
            loose.append(line)  # before the first section, or maybe the next section's heading
            continue
        if loose:
            flush_loose(False)
        depth, last_letter = _depth(line, last_letter)
        b.line(line, depth)
    if pending_heading:
        loose.append(pending_heading)
    flush_loose(False)
    b.finish()
    if not b.sections:
        raise ParseError("No text was found.")
    out.sections = b.sections
    return out


# ------------------------------------------------------------------ uploads (a page the user saved)


ALLOWED_UPLOAD = (".html", ".htm", ".xml")
_BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table",
               "blockquote", "dd", "dt", "pre"}


def _decode(data: bytes) -> str:
    hint = html_encoding.declared(data)
    for enc in ((hint[0],) if hint else ("utf-8-sig", "cp1252")):
        try:
            return data.decode(enc)
        except (LookupError, ValueError, TypeError):
            continue
    raise ParseError("The file is not readable text.")


def _table_row(row) -> str:
    cells = []
    for cell in row:
        if cell.tag in ("td", "th"):
            for block in cell.iterdescendants():
                if block.tag in _BLOCK_TAGS:
                    block.tail = " " + (block.tail or "")
                    block.text = " " + (block.text or "")
            cells.append(" ".join(cell.text_content().split()))
    return " | ".join(cells)


def html_plain_text(root) -> str:
    body = root.find("body")
    node = body if body is not None else root
    for row in reversed(list(node.iter("tr"))):
        line = _table_row(row)
        if line.strip(" |"):
            row.clear(keep_tail=True)
            row.text = f"| {line} |"
    for el in node.iter():
        if isinstance(el.tag, str) and el.tag in _BLOCK_TAGS:
            el.tail = "\n" + (el.tail or "")
            if el.tag != "br":
                el.text = "\n" + (el.text or "")
    return "\n".join(clean(x) for x in node.text_content().split("\n"))


@dataclass
class Upload:
    parsed: ParsedInstrument
    structured: bool
    detected: str  # "ontario_html" | "bclaws_xml" | "plain_text"


def parse_upload(data: bytes, filename: str, *, kind: str, code: str, skip_lines: tuple[str, ...] = ()) -> Upload:
    name = (filename or "").lower()
    if not name.endswith(ALLOWED_UPLOAD):
        raise ParseError("Upload a saved page: .html, .htm or .xml.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ParseError("The file is larger than 20 MB.")
    if not data.strip():
        raise ParseError("The file is empty.")
    hint = html_encoding.declared(data)
    decoded = _decode(data) if hint and hint[1]["encoding_source"] == "bom" else None
    if decoded is not None:
        data = decoded.encode("utf-8")
    if b"\x00" in data:
        raise ParseError("The file is not a text page (it contains binary data).")
    head = data[:4096].lstrip().lower()
    if name.endswith(".xml") or (head.startswith(b"<?xml") and not re.search(rb"<html\b", head)):
        if decoded is not None:
            data = html_encoding.decoded_markup(decoded).encode("utf-8")
        refuse_entities(data)
        try:
            root = etree.fromstring(data, _xml_parser())
        except etree.XMLSyntaxError as exc:
            raise ParseError("The XML file is not well-formed.") from exc
        ns = etree.QName(root).namespace or ""
        if _local(root) in ("act", "regulation", "reg") and "gov.bc.ca" in ns:
            parsed = parse_bclaws(data, code=code)
            if kind and kind != parsed.kind:
                raise ParseError(f"The BC Laws file is a {parsed.kind}. Check the type selected.")
            return Upload(parsed, True, "bclaws_xml")
        if _local(root).lower() != "html":
            text = "\n".join(clean(x) for x in "\n".join(root.itertext()).split("\n"))
            return Upload(split_plain_text(text, kind=kind, code=code, skip_lines=skip_lines), False, "plain_text")
        if ns:
            for node in root.iter(f"{{{ns}}}*"):
                node.tag = _local(node)
        decoded = etree.tostring(root, encoding="unicode", method="html")
    text = decoded if decoded is not None else _decode(data)
    if "<!entity" in text.lower():
        raise ParseError("The file declares entities, which the app does not read.")
    root = parse_html(text)
    if looks_like_ontario(root):
        return Upload(parse_ontario_html(text, kind=kind, code=code), True, "ontario_html")
    return Upload(split_plain_text(html_plain_text(root), kind=kind, code=code, skip_lines=skip_lines), False,
                  "plain_text")

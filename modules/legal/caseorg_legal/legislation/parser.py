"""Read one Justice Canada consolidated Act or Regulation (LIMS XML) into plain sections.

Parsing is safe: lxml with no entity resolution, no DTD loading and no network.
Output is plain text; labels and order are kept, typography is not:

    (1) The Minister may ...
      (a) an agreement ...
        (i) for religious worship, or

- Body/Section → one section each (label "718.1"), heading = marginal note,
  path = the Part / Division headings above it ("PART 1 — Access › Exemptions").
- Each Schedule (or Form) → one section labelled from its heading ("Schedule I").
- Definitions keep the defined term in quotes; historical notes, footnotes and
  French-only items are left out. A section that only says "[Repealed, …]" is repealed.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date

from lxml import etree

LIMS = "{http://justice.gc.ca/lims}"
MAX_TEXT_CHARS = 300_000
TRUNCATED = "\n[… text shortened; see the official version]"

# Structural blocks: each starts a new line, indented one step under its parent.
NESTED = {
    "Subsection", "Paragraph", "Subparagraph", "Clause", "Subclause", "Subsubclause", "Definition",
    "DefinitionEnOnly", "Item", "Provision", "FormulaParagraph", "FormulaDefinition",
}
# Continued text after nested blocks stays at the parent's level.
CONTINUED_PREFIX = "Continued"
SKIP = {
    "Label", "MarginalNote", "HistoricalNote", "Footnote", "FootnoteRef", "BilingualItemFr", "RecentAmendments",
    "Identification", "ScheduleFormHeading", "Note", "AmendedText", "RunningHead", "ReaderNote", "Language",
}
LINE_TAGS = {"Text", "TitleText", "BilingualItemEn", "Repealed", "OriginatingRef", "GroupHeading"}
TABLE_TAGS = {"TableGroup", "table"}
_WS = re.compile(r"\s+")
_REPEALED = re.compile(r"^\[Repealed[^\]]*\]\.?$", re.IGNORECASE)
_SAFE_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ParseError(ValueError):
    pass


@dataclass
class ParsedSection:
    label: str
    heading: str
    path: str
    text: str
    order: int
    anchor: str
    repealed: bool
    missing_from_source: bool = False

    @property
    def text_sha(self) -> str:
        return text_sha(self.text)


@dataclass
class ParsedInstrument:
    kind: str
    code: str
    short_title: str = ""
    long_title: str = ""
    citation: str = ""
    in_force_start: date | None = None
    last_amended: date | None = None
    repealed: bool = False
    sections: list[ParsedSection] = field(default_factory=list)


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False, huge_tree=False,
        remove_comments=True, remove_pis=True,
    )


def _clean(s: str) -> str:
    return _WS.sub(" ", _SAFE_CHARS.sub("", s or "")).strip()


def inline_text(el) -> str:
    """Text of an inline run, skipping notes; defined terms in quotes."""
    parts: list[str] = []

    def walk(e):
        if not isinstance(e.tag, str):
            if e.tail:
                parts.append(e.tail)
            return
        if e.tag in SKIP and e is not el:
            pass
        elif e.tag == "DefinedTermEn":
            parts.append("“" + "".join(e.itertext()) + "”")
        else:
            if e.text:
                parts.append(e.text)
            for c in e:
                walk(c)
        if e is not el and e.tail:
            parts.append(e.tail)

    walk(el)
    return _clean("".join(parts))


def _has_blocks(el) -> bool:
    for d in el.iter():
        if d is el or not isinstance(d.tag, str):
            continue
        if d.tag in NESTED or d.tag in LINE_TAGS or d.tag in TABLE_TAGS or d.tag.startswith(CONTINUED_PREFIX):
            return True
    return False


def render_block(el, depth: int, out: list[str], *, label: str | None = None, top: bool = False) -> None:
    """Append the lines of a structural element; `label` prefixes its first line of text."""
    pending = label
    indent = "  " * depth

    def emit(s: str) -> None:
        nonlocal pending
        if pending:
            s = f"{pending} {s}".strip()
            pending = None
        if s:
            out.append(indent + s)

    for child in el:
        if not isinstance(child.tag, str):
            continue
        tag = child.tag
        if tag in SKIP:
            continue
        if tag in LINE_TAGS:
            emit(inline_text(child))
        elif tag in NESTED:
            if pending:
                emit("")
            child_depth = depth if (top and tag == "Subsection") else depth + 1
            render_block(child, child_depth, out, label=_clean(child.findtext("Label") or ""))
        elif tag.startswith(CONTINUED_PREFIX):
            render_block(child, depth, out)
        elif tag in TABLE_TAGS:
            if pending:
                emit("")
            for row in child.iter("row"):
                cells = [inline_text(e) for e in row.findall("entry")]
                line = " | ".join(c for c in cells)
                if line.strip(" |"):
                    out.append(indent + line)
        elif tag == "Heading":
            emit(heading_text(child))
        elif _has_blocks(child):
            if tag == "Section" and child.findtext("Label"):
                # A section printed inside a schedule (an agreement, a form).
                render_block(child, depth, out, label=_clean(child.findtext("Label") or ""), top=True)
            else:
                render_block(child, depth, out, label=pending if pending else None)
                pending = None
        else:
            emit(inline_text(child))
    if pending:
        out.append(indent + pending)


def heading_text(h) -> str:
    label = _clean(h.findtext("Label") or "")
    title = inline_text(h.find("TitleText")) if h.find("TitleText") is not None else ""
    if label and title:
        return f"{label} — {title}"
    return label or title


def _section_text(sec) -> str:
    lines: list[str] = []
    render_block(sec, 0, lines, top=True)
    text = "\n".join(lines).strip()
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS].rstrip() + TRUNCATED
    return text


def _is_repealed(text: str) -> bool:
    return bool(_REPEALED.match(text.strip()))


def _anchor(prefix: str, label: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9.\-]+", "-", label).strip("-")
    return f"{prefix}-{slug}"[:120]


def _date_from(el) -> date | None:
    if el is None:
        return None
    try:
        return date(int(el.findtext("YYYY")), int(el.findtext("MM")), int(el.findtext("DD")))
    except (TypeError, ValueError):
        return None


def _iso(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _citation(kind: str, ident) -> str:
    if kind == "regulation":
        return _clean(ident.findtext("InstrumentNumber") or "")
    chapter = ident.find("Chapter")
    if chapter is None:
        return ""
    consolidated = chapter.find("ConsolidatedNumber")
    annual = chapter.find("AnnualStatuteId")
    if annual is not None:
        number = _clean(annual.findtext("AnnualStatuteNumber") or "")
        year = _clean(annual.findtext("YYYY") or "")
        if annual.get("revised-statute") == "yes":
            return f"R.S.C. {year}, c. {number}"
        return f"S.C. {year}, c. {number}"
    if consolidated is not None and consolidated.get("official") == "yes":
        return f"R.S.C. 1985, c. {_clean(consolidated.text or '')}"
    return _clean(consolidated.text or "") if consolidated is not None else ""


def _dedupe(label: str, used: dict[str, int]) -> str:
    """Reserve space for the suffix inside Section.label, even for long schedule names."""
    label = label[:80]
    if label not in used:
        used[label] = 1
        return label
    n = used[label]
    while True:
        n += 1
        suffix = f" ({n})"
        out = label[:80 - len(suffix)].rstrip() + suffix
        if out not in used:
            used[label] = n
            used[out] = 1
            return out


def _schedule_label(raw: str) -> str:
    """'SCHEDULE I' → 'Schedule I'; 'FORM 28.1' → 'Form 28.1'; '' → 'Schedule'."""
    raw = _clean(raw)
    if not raw:
        return "Schedule"
    m = re.match(r"^(SCHEDULE|FORM|ANNEX|APPENDIX|TABLE)\b(.*)$", raw, re.IGNORECASE)
    if m:
        return (m.group(1).capitalize() + m.group(2)).strip()
    return raw


def parse_instrument(data: bytes, *, kind: str, code: str) -> ParsedInstrument:
    try:
        root = etree.fromstring(data, _parser())
    except etree.XMLSyntaxError as exc:
        raise ParseError(f"{code}: not well-formed XML ({exc})") from exc
    # A default namespace also qualifies Body, Section and all nested text. Leave
    # foreign elements and the namespaced LIMS attributes alone.
    namespace = etree.QName(root).namespace
    if namespace:
        for node in root.iter(f"{{{namespace}}}*"):
            node.tag = etree.QName(node).localname
    if root.tag not in ("Statute", "Regulation"):
        raise ParseError(f"{code}: unexpected root element {root.tag!r}")
    ident = root.find("Identification")
    if ident is None:
        raise ParseError(f"{code}: no Identification")
    out = ParsedInstrument(kind=kind, code=code)
    out.long_title = inline_text(ident.find("LongTitle")) if ident.find("LongTitle") is not None else ""
    out.short_title = inline_text(ident.find("ShortTitle")) if ident.find("ShortTitle") is not None else ""
    if not out.short_title and kind == "regulation":
        out.short_title = out.long_title
    out.long_title = out.long_title[:5000]
    out.short_title = out.short_title[:500]
    out.citation = _citation(kind, ident)[:200]
    consolidation = None
    for stage in ident.iter("Stages"):
        if stage.get("stage") == "consolidation":
            consolidation = _date_from(stage.find("Date"))
    if consolidation is None:
        consolidation = _date_from(ident.find("ConsolidationDate/Date"))
    out.in_force_start = consolidation
    out.last_amended = _iso(root.get(f"{LIMS}lastAmendedDate"))
    top_repealed = root.find("Repealed")
    out.repealed = top_repealed is not None

    used: dict[str, int] = {}
    order = 0
    headings: dict[int, str] = {}
    body = root.find("Body")
    if body is not None:
        for el in body:
            if not isinstance(el.tag, str):
                continue
            if el.tag == "Heading":
                try:
                    level = int(el.get("level") or 1)
                except ValueError:
                    level = 1
                for lv in [lv for lv in headings if lv >= level]:
                    del headings[lv]
                text = heading_text(el)
                if text:
                    headings[level] = text
                continue
            if el.tag != "Section":
                continue
            raw_label = _clean(el.findtext("Label") or "")
            if not raw_label:
                raise ParseError(f"{code}: section without a label")
            label = _dedupe(raw_label, used)
            heading = inline_text(el.find("MarginalNote")) if el.find("MarginalNote") is not None else ""
            if not heading:
                sub_note = el.find("Subsection/MarginalNote")
                heading = inline_text(sub_note) if sub_note is not None else ""
            text = _section_text(el)
            order += 1
            out.sections.append(ParsedSection(
                label=label, heading=heading[:1000], path=" › ".join(headings[k] for k in sorted(headings))[:1000],
                text=text, order=order, anchor=_anchor("s", label), repealed=_is_repealed(text),
            ))
    for sched in root.findall("Schedule"):
        head = sched.find("ScheduleFormHeading")
        raw = head.findtext("Label") if head is not None else ""
        label = _dedupe(_schedule_label(raw or ""), used)
        title = ""
        if head is not None and head.find("TitleText") is not None:
            title = inline_text(head.find("TitleText"))
        lines: list[str] = []
        if head is not None and head.find("OriginatingRef") is not None:
            lines.append(inline_text(head.find("OriginatingRef")))
        render_block(sched, 0, lines)
        text = "\n".join(x for x in lines if x.strip()).strip()
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS].rstrip() + TRUNCATED
        order += 1
        body_only = "\n".join(lines[1:]) if lines and head is not None and head.find("OriginatingRef") is not None \
            else text
        out.sections.append(ParsedSection(
            label=label, heading=title[:1000], path="", text=text, order=order, anchor=_anchor("sch", label),
            repealed=_is_repealed(body_only),
        ))
    if not out.sections and not out.repealed:
        raise ParseError(f"{code}: no sections or schedules in an active instrument")
    return out

"""Read a Word package's visible text into body, table and note sections, without converting the file."""

import re
from pathlib import Path

from lxml import etree

from caseorg_core.documents.workbooks import MAX_COLUMNS

from .sections import SectionText, StepFailed

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WORD_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def q(tag: str) -> str:
    return f"{{{W}}}{tag}"


W_P, W_R, W_T, W_TBL, W_TR, W_TC = q("p"), q("r"), q("t"), q("tbl"), q("tr"), q("tc")
W_DEL, W_MOVE_FROM, W_RPR, W_PPR, W_VANISH = q("del"), q("moveFrom"), q("rPr"), q("pPr"), q("vanish")
W_TAB, W_BR, W_CR, W_NBH, W_SDT, W_SDT_CONTENT = q("tab"), q("br"), q("cr"), q("noBreakHyphen"), q("sdt"), q("sdtContent")
W_INS, W_MOVE_TO = q("ins"), q("moveTo")
NOTE_TYPES = {"footnote": "footnotes", "endnote": "endnotes", "comment": "comments"}
NOTE_REFERENCE = {q(f"{kind}Reference"): kind for kind in NOTE_TYPES}
ALTERNATE_CONTENT = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"

SKIP_IN_PARAGRAPH = {W_PPR, W_RPR, q("drawing"), q("pict"), q("object"), q("commentReference"),
                     q("footnoteReference"), q("endnoteReference"), ALTERNATE_CONTENT}
FALSE_VALUES = {"0", "false", "off"}


def _hidden(rpr) -> bool | None:
    v = rpr.find(W_VANISH) if rpr is not None else None
    if v is None:
        return None
    return (v.get(q("val")) or "true").strip().lower() not in FALSE_VALUES


def _value(node, tag):
    prop = node.find(q(tag)) if node is not None else None
    return prop.get(q("val")) if prop is not None else None


def paragraph_text(p, stats: dict, references: dict[str, set[str]] | None = None, *,
                   styles=None, table_hidden=False) -> str:
    """Accepted-view text of one w:p: insertions kept, deletions and hidden runs dropped."""
    paragraph_hidden = (styles.paragraph_hidden(p) ^ table_hidden) if styles is not None else False
    out: list[str] = []

    def walk(el):
        for child in el:
            tag = child.tag
            if tag in (W_DEL, W_MOVE_FROM):
                stats["deleted_runs"] += 1
                continue
            if tag in SKIP_IN_PARAGRAPH or tag == W_TBL:
                continue
            if tag == W_R:
                props = child.find(W_RPR)
                hidden = _hidden(props)
                if hidden is None and styles:
                    hidden = paragraph_hidden ^ styles.toggle("character", _value(props, "rStyle"))
                if hidden:
                    stats["hidden_runs"] += 1
                    continue
                for rc in child:
                    if rc.tag == W_T:
                        out.append(rc.text or "")
                    elif rc.tag == W_TAB:
                        out.append("\t")
                    elif rc.tag == W_BR:
                        if rc.get(q("type")) in ("page", "column"):
                            continue
                        out.append("\n")
                    elif rc.tag == W_CR:
                        out.append("\n")
                    elif rc.tag == W_NBH:
                        out.append("-")
                    elif references is not None and rc.tag in NOTE_REFERENCE:
                        note_id = rc.get(q("id"), "")
                        if re.fullmatch(r"[0-9]{1,12}", note_id):
                            references[NOTE_REFERENCE[rc.tag]].add(note_id)
                continue
            if tag in (W_INS, W_MOVE_TO):
                stats["inserted_runs"] += 1
            walk(child)  # ins, hyperlink, smartTag, sdt/sdtContent, fldSimple, moveTo, customXml

    walk(p)
    text = "".join(out)
    return "\n".join(line.strip() for line in text.split("\n")).strip()


def _note_roots(relationships):
    roots = {}
    relationships = tuple(relationships)
    for kind, part_name in NOTE_TYPES.items():
        parts = [rel.target_part for rel in relationships
                 if not rel.is_external and rel.reltype == WORD_REL + part_name]
        if len(parts) != 1:
            continue
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        try:
            root = etree.fromstring(parts[0].blob, parser)
        except etree.XMLSyntaxError:
            continue
        if root.tag == q(part_name):
            roots[kind] = root
    return roots


class _Styles:
    def __init__(self, docx_path: Path):
        from docx import Document

        self.names: dict[str, str] = {}
        self.parents = {}
        self.defaults = {}
        self.toggles = {}
        self.conditional_visibility = set()
        try:
            doc = Document(str(docx_path))
            for style in doc.styles:
                if getattr(style, "style_id", None):
                    self.names[style.style_id] = (style.name or "").strip()
            root = doc.styles.element
            default_props = root.find(f"{q('docDefaults')}/{q('rPrDefault')}/{W_RPR}")
            self.default_hidden = bool(_hidden(default_props))
            for node in root.findall(q("style")):
                style_id, kind = node.get(q("styleId")), node.get(q("type"))
                if not style_id or kind not in ("paragraph", "character", "table"):
                    continue
                if kind == "table" and any(_hidden(prop.find(W_RPR)) for prop in node.findall(q("tblStylePr"))):
                    self.conditional_visibility.add(style_id)
                if node.get(q("default"), "0").lower() not in FALSE_VALUES:
                    self.defaults[kind] = style_id
                self.parents[kind, style_id] = (_value(node, "basedOn"), bool(_hidden(node.find(W_RPR))))
            self.body = doc.element.body
            self.notes = _note_roots(doc.part.rels.values())
        except Exception as exc:  # noqa: BLE001 - python-docx raises several types
            raise StepFailed("sections", f"Word structure could not be read ({type(exc).__name__})") from exc

    def toggle(self, kind: str, style_id: str | None) -> bool:
        """In styles, vanish toggles its parent. On a run it sets visibility directly."""
        style_id = style_id or self.defaults.get(kind)
        trail = {}
        while (kind, style_id) in self.parents and (kind, style_id) not in self.toggles:
            if kind == "table" and style_id in self.conditional_visibility:
                raise StepFailed("sections", "Word table text has conditional visibility. Check the original.",
                                 needs_review=True)
            if style_id in trail:
                raise StepFailed("sections", "Word styles form a cycle. Check the original.", needs_review=True)
            parent, flips = self.parents[kind, style_id]
            trail[style_id] = flips
            style_id = parent
        value = self.toggles.get((kind, style_id), False)
        for name, flips in reversed(trail.items()):
            value ^= flips
            self.toggles[kind, name] = value
        return value

    def paragraph_hidden(self, p) -> bool:
        return self.default_hidden ^ self.toggle("paragraph", _value(p.find(W_PPR), "pStyle"))

    def heading_level(self, p) -> int | None:
        ppr = p.find(W_PPR)
        if ppr is None:
            return None
        style = ppr.find(q("pStyle"))
        name = self.names.get(style.get(q("val")), style.get(q("val")) or "") if style is not None else ""
        low = name.lower()
        if low == "title":
            return 1
        m = re.match(r"heading\s*(\d)", low)
        if m:
            return int(m.group(1))
        outline = ppr.find(q("outlineLvl"))
        if outline is not None and re.fullmatch(r"[0-9]", outline.get(q("val")) or ""):
            level = int(outline.get(q("val"))) + 1
            return level if level <= 9 else None
        return None

    def is_list(self, p) -> bool:
        ppr = p.find(W_PPR)
        if ppr is None:
            return False
        if ppr.find(q("numPr")) is not None:
            return True
        style = ppr.find(q("pStyle"))
        name = self.names.get(style.get(q("val")), "") if style is not None else ""
        return name.lower().startswith("list")


def _grid_size(props, name: str, default: int) -> int:
    value = _value(props, name)
    if props is None or props.find(q(name)) is None:
        return default
    if not re.fullmatch(r"[0-9]{1,9}", value or "") or int(value) < default:
        raise StepFailed("sections", "A Word table has an invalid column position. Check the original.", needs_review=True)
    return int(value)


def sections_of(docx_path: Path) -> tuple[list[SectionText], dict]:
    styles = _Styles(docx_path)
    stats = {"deleted_runs": 0, "hidden_runs": 0, "inserted_runs": 0}
    out: list[SectionText] = []
    headings: list[tuple[int, str]] = []
    counters = {"p": 0, "t": 0}
    references = {kind: set() for kind in NOTE_TYPES}

    def path_now() -> list[str]:
        return [t for _, t in headings]

    def cell_text(tc, prefix: str, kind: str, body: bool, table_hidden: bool) -> str:
        parts = []
        nested = 0
        for child in _block_children(tc, stats=stats):
            if child.tag == W_P:
                t = paragraph_text(child, stats, references if body else None, styles=styles, table_hidden=table_hidden)
                if t:
                    parts.append(t)
            elif child.tag == W_TBL:
                nested += 1
                table(child, f"{prefix}/t{nested}", kind, body)
        return "\n".join(parts)

    def table(tbl, key: str, kind: str = "table_cell", body: bool = True):
        hidden = styles.toggle("table", _value(tbl.find(q("tblPr")), "tblStyle"))
        for r, tr in enumerate(_block_children(tbl, W_TR, stats=stats), start=1):
            if tr.find(f"{q('trPr')}/{W_DEL}") is not None:
                stats["deleted_runs"] += 1
                continue
            column = 1 + _grid_size(tr.find(q("trPr")), "gridBefore", 0)
            for tc in _block_children(tr, W_TC, stats=stats):
                c = column
                column += _grid_size(tc.find(q("tcPr")), "gridSpan", 1)
                if column - 1 > MAX_COLUMNS:
                    raise StepFailed("sections", "A Word table exceeds the column limit. Check the original.",
                                     needs_review=True)
                if tc.find(f"{q('tcPr')}/{q('cellDel')}") is not None:
                    stats["deleted_runs"] += 1
                    continue
                cell_key = f"{key}.r{r}.c{c}"
                if len(cell_key) > 200:
                    raise StepFailed("sections", "A Word table is nested too deeply to cite.", needs_review=True)
                text = cell_text(tc, cell_key, kind, body, hidden)
                if text:
                    out.append(SectionText(key=cell_key, type=kind, text=text, heading_path=path_now() if body else []))

    for child in _block_children(styles.body, stats=stats):
        if child.tag == W_P:
            counters["p"] += 1
            text = paragraph_text(child, stats, references, styles=styles)
            if not text:
                continue
            level = styles.heading_level(child)
            if level is not None:
                headings[:] = [h for h in headings if h[0] < level]
                out.append(SectionText(key=f"p{counters['p']}", type="heading", text=text, heading_path=path_now()))
                headings.append((level, text[:200]))
            else:
                kind = "list_item" if styles.is_list(child) else "paragraph"
                out.append(SectionText(key=f"p{counters['p']}", type=kind, text=text, heading_path=path_now()))
        elif child.tag == W_TBL:
            counters["t"] += 1
            table(child, f"t{counters['t']}")
    for kind, ids in references.items():
        if not ids:
            continue
        note_count = 0
        for note_id, note in _referenced_notes(styles.notes.get(kind), kind, ids):
            start = len(out)
            key = f"{kind}:{note_id}"
            counters = {"p": 0, "t": 0}
            for child in _block_children(note, stats=stats):
                if child.tag == W_P:
                    counters["p"] += 1
                    text = paragraph_text(child, stats, styles=styles)
                    if text:
                        out.append(SectionText(key=f"{key}.p{counters['p']}", type=kind, text=text, heading_path=[]))
                elif child.tag == W_TBL:
                    counters["t"] += 1
                    table(child, f"{key}.t{counters['t']}", kind, body=False)
            note_count += len(out) > start
        part_name = NOTE_TYPES[kind]
        stats[f"{part_name}_recovered"] = note_count
        stats[f"{part_name}_unavailable"] = len(ids) - note_count
    return out, stats


def _referenced_notes(root, kind: str, ids: set[str]):
    if root is None:
        return
    notes = {}
    for note in root.findall(q(kind)):
        note_id = note.get(q("id"))
        if note_id in ids and note.get(q("type"), "normal") == "normal":
            # Duplicate IDs cannot identify one source note.
            notes[note_id] = note if note_id not in notes else None
    yield from ((note_id, note) for note_id, note in notes.items() if note is not None)


def _block_children(el, *tags, stats=None):
    """Find structural children through content controls at the same level."""
    tags = tags or (W_P, W_TBL)
    for child in el:
        if child.tag == W_SDT:
            content = child.find(W_SDT_CONTENT)
            if content is not None:
                yield from _block_children(content, *tags, stats=stats)
        elif child.tag == q("customXml"):
            yield from _block_children(child, *tags, stats=stats)
        elif child.tag in (W_INS, W_MOVE_TO):
            if stats is not None:
                stats["inserted_runs"] += 1
            yield from _block_children(child, *tags, stats=stats)
        elif child.tag in (W_DEL, W_MOVE_FROM):
            if stats is not None:
                stats["deleted_runs"] += 1
        elif child.tag in tags:
            yield child

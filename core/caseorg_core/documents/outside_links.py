"""Word files that point to something kept elsewhere: a picture on a website, a template on another computer.

LibreOffice loads linked pictures while it converts, so an address written in a file would be contacted. Two locks:

- ``without`` makes the copy that is converted: everything the converter could load by itself points nowhere. Links a
  reader clicks stay. The stored file is never changed.
- ``block_in`` writes the setting that makes LibreOffice refuse linked content, for whatever the copy still holds.
"""

from __future__ import annotations

import io
import posixpath
import zipfile
from pathlib import Path

from lxml import etree

REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
R_NAMESPACES = ("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}",
                "{http://purl.oclc.org/ooxml/officeDocument/relationships}")
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
CLICKED = {"hyperlink", "hlinkClick", "hlinkHover", "hlinkMouseOver"}
PICTURES = {"blip", "svgBlip", "imagedata", "fill"}
NOWHERE = "omitted-external-resource"
MAX_DEPTH = 5  # a Word file inside a Word file, and so on

_BLOCK = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">
<prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
</oor:items>
"""


def block_in(profile: Path) -> None:
    """Tell the LibreOffice that will use this (new, throwaway) profile to load nothing a document links to."""
    folder = profile / "user"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "registrymodifications.xcu").write_text(_BLOCK, encoding="utf-8")


def _xml(raw: bytes):
    try:
        return etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    except etree.XMLSyntaxError:
        return None


def _uses(root) -> dict[str, list]:
    """Relationship id -> [(element, attribute name)] for everything in a part that uses one."""
    out: dict[str, list] = {}
    for el in root.iter(etree.Element):
        for name, value in el.attrib.items():
            if name.startswith(R_NAMESPACES):
                out.setdefault(value, []).append((el, etree.QName(name).localname))
    return out


def _part_of(rels_name: str) -> str:
    folder, name = posixpath.split(rels_name)
    return posixpath.join(posixpath.dirname(folder), name.removesuffix(".rels"))


def _missing_picture(el) -> bool:
    """A picture only linked to. One that Word also keeps in the file ("Insert and Link") is still shown."""
    if etree.QName(el).localname not in PICTURES or any(a.tag == FALLBACK for a in el.iterancestors()):
        return False
    return not any(el.get(ns + "embed") for ns in R_NAMESPACES)


def _scan(z: zipfile.ZipFile) -> tuple[dict[str, bytes], int]:
    """The relationship parts to replace, and how many pictures the file only links to."""
    changed: dict[str, bytes] = {}
    pictures = 0
    names = set(z.namelist())
    for name in sorted(n for n in names if n.endswith(".rels")):
        root = _xml(z.read(name))
        outside = [r for r in root.iter(REL) if r.get("TargetMode") == "External"] if root is not None else []
        if not outside:
            continue
        part = _xml(z.read(_part_of(name))) if _part_of(name) in names else None
        uses = _uses(part) if part is not None else {}
        touched = False
        for rel in outside:
            used = uses.get(rel.get("Id"), [])
            # The kind says what the link claims to be; LibreOffice goes by what uses it.
            if rel.get("Type", "").endswith("/hyperlink") and all(
                    etree.QName(el).localname in CLICKED and attr == "id" for el, attr in used):
                continue
            pictures += len({el for el, _ in used if _missing_picture(el)})
            rel.set("Target", NOWHERE)
            touched = True
        if touched:
            changed[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    return changed, pictures


def _opened(data: bytes) -> zipfile.ZipFile | None:
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return None


def linked_pictures(data: bytes) -> int:
    """How many pictures are only linked to, so a PDF made here does not show them."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return _scan(z)[1]


def without(data: bytes, depth: int = 0) -> bytes:
    """The bytes to convert: ``data`` itself when nothing in it loads from elsewhere."""
    z = _opened(data)
    if z is None:
        return data
    with z:
        changed, _ = _scan(z)
        if depth < MAX_DEPTH:
            for info in z.infolist():
                if info.filename.lower().endswith((".docx", ".dotx")):  # a Word file inserted whole
                    inner = z.read(info)
                    clean = without(inner, depth + 1)
                    if clean is not inner:
                        changed[info.filename] = clean
        if not changed:
            return data
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
            for info in z.infolist():
                new.writestr(info, changed.get(info.filename) or z.read(info))
    return out.getvalue()

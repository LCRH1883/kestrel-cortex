"""Word (.docx) reading: a fixed PDF rendering for display and page anchors, plus
semantic paragraph/table-cell sections for search.

1. Verify the original's hash. Copy it into the job directory; if the package
   links external resources (linked images, templates, frames), neutralize
   those relationship targets in the copy so the converter cannot fetch them.
2. Convert the copy with LibreOffice headless, using a private profile
   directory for this job only, a timeout, and an output size limit.
3. Extract words and geometry from every page of the fixed PDF. These page
   blocks are what the reader shows and what page anchors cite.
4. Read the original package with python-docx/lxml into sections: body
   paragraphs (stable key p<N>) and table cells (t<N>.r<R>.c<C>). Section text is
   the *accepted* view: tracked insertions kept, tracked deletions and hidden
   (w:vanish) runs left out, so they never reach search. Counts are recorded.

The fixed PDF shows what LibreOffice renders, which includes tracked-change
markup (deleted text struck through). That is recorded in run.details so the
reader can say so; page text is therefore display-only (not searched).
"""

import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path

from lxml import etree

from caseorg_core.platform import tools

from . import pdf
from .models import Rendition
from .pdf import DerivedFile, Extracted, SectionText, StepFailed

PIPELINE = "docx-v1"
LO_TIMEOUT_S = 180
MAX_PDF_BYTES = 300 * 1024 * 1024
MAX_PAGES = 3000
EXPORT_FILTER = "pdf:writer_pdf_Export"

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def q(tag: str) -> str:
    return f"{{{W}}}{tag}"


W_P, W_R, W_T, W_TBL, W_TR, W_TC = q("p"), q("r"), q("t"), q("tbl"), q("tr"), q("tc")
W_DEL, W_MOVE_FROM, W_RPR, W_PPR, W_VANISH = q("del"), q("moveFrom"), q("rPr"), q("pPr"), q("vanish")
W_TAB, W_BR, W_CR, W_NBH, W_SDT, W_SDT_CONTENT = q("tab"), q("br"), q("cr"), q("noBreakHyphen"), q("sdt"), q("sdtContent")
W_INS = q("ins")
SKIP_IN_PARAGRAPH = {W_PPR, W_RPR, q("drawing"), q("pict"), q("object"), q("commentReference"),
                     q("footnoteReference"), q("endnoteReference")}
FALSE_VALUES = {"0", "false", "off"}


# ------------------------------------------------------------------ conversion


def neutralize_external_links(src: Path, dest: Path) -> int:
    """Copy src to dest; rewrite external non-hyperlink relationship targets. Returns how many."""
    with zipfile.ZipFile(src) as z:
        rels = [n for n in z.namelist() if n.endswith(".rels")]
        changed: dict[str, bytes] = {}
        count = 0
        for name in rels:
            try:
                root = etree.fromstring(z.read(name), etree.XMLParser(resolve_entities=False, no_network=True))
            except etree.XMLSyntaxError:
                continue
            touched = False
            for rel in root.iter(f"{{{REL_NS}}}Relationship"):
                if rel.get("TargetMode") == "External" and not rel.get("Type", "").endswith("/hyperlink"):
                    rel.set("Target", "omitted-external-resource")
                    touched = True
                    count += 1
            if touched:
                changed[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        if not changed:
            shutil.copyfile(src, dest)
            return 0
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
            for info in z.infolist():
                out.writestr(info, changed.get(info.filename, z.read(info.filename)))
        return count


def _limits():  # runs in the converter child before exec
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_PDF_BYTES, MAX_PDF_BYTES))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def libreoffice_version() -> str:
    return (tools.version("soffice") or "unavailable")[:80]


def convert(docx: Path, work: Path) -> Path:
    """LibreOffice headless → PDF with a per-job profile. Raises StepFailed("render", ...)."""
    try:
        soffice = tools.require("soffice")
    except tools.ToolMissing as exc:
        raise StepFailed("render", f"{exc} Word files are stored but cannot be shown or searched until it is "
                         "installed; then retry this file from Health.", needs_review=True) from exc
    profile = work / "lo-profile"
    out_dir = work / "lo-out"
    profile.mkdir()
    out_dir.mkdir()
    cmd = [
        soffice, "--headless", "--invisible", "--norestore", "--nologo", "--nodefault", "--nolockcheck",
        "--nofirststartwizard", f"-env:UserInstallation={profile.as_uri()}",
        "--convert-to", EXPORT_FILTER, "--outdir", str(out_dir), str(docx),
    ]
    env = {
        "PATH": tools.search_path("soffice"), "HOME": str(work), "TMPDIR": str(work),
        "LANG": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8",
    }
    if sys.platform != "darwin":
        env["SAL_USE_VCLPLUGIN"] = "svp"
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=work,
                            start_new_session=True, preexec_fn=_limits)
    try:
        _, err = proc.communicate(timeout=LO_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise StepFailed("render", f"Word rendering took longer than {LO_TIMEOUT_S} seconds") from exc
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
    result = out_dir / (docx.stem + ".pdf")
    if proc.returncode != 0 or not result.exists() or result.stat().st_size == 0:
        # Converter stderr can name the file but not its text; keep only a short tail.
        tail = (err.decode("utf-8", "replace").strip().splitlines() or ["no output"])[-1][:120]
        raise StepFailed("render", f"LibreOffice could not render the Word file (exit {proc.returncode}: {tail})")
    return result


# ------------------------------------------------------------------ semantic sections


def _hidden(rpr) -> bool:
    if rpr is None:
        return False
    v = rpr.find(W_VANISH)
    return v is not None and (v.get(q("val")) or "true").lower() not in FALSE_VALUES


def paragraph_text(p, stats: dict) -> str:
    """Accepted-view text of one w:p: insertions kept, deletions and hidden runs dropped."""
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
                if _hidden(child.find(W_RPR)):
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
                continue
            if tag == W_INS:
                stats["inserted_runs"] += 1
            walk(child)  # ins, hyperlink, smartTag, sdt/sdtContent, fldSimple, moveTo, customXml

    walk(p)
    text = "".join(out)
    return "\n".join(line.strip() for line in text.split("\n")).strip()


class _Styles:
    def __init__(self, docx_path: Path):
        from docx import Document

        self.names: dict[str, str] = {}
        try:
            doc = Document(str(docx_path))
            for style in doc.styles:
                if getattr(style, "style_id", None):
                    self.names[style.style_id] = (style.name or "").strip()
            self.body = doc.element.body
        except Exception as exc:  # noqa: BLE001 - python-docx raises several types
            raise StepFailed("sections", f"Word structure could not be read ({type(exc).__name__})") from exc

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
        if outline is not None and (outline.get(q("val")) or "").isdigit():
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


def sections_of(docx_path: Path) -> tuple[list[SectionText], dict]:
    styles = _Styles(docx_path)
    stats = {"deleted_runs": 0, "hidden_runs": 0, "inserted_runs": 0}
    out: list[SectionText] = []
    headings: list[tuple[int, str]] = []
    counters = {"p": 0, "t": 0}

    def path_now() -> list[str]:
        return [t for _, t in headings]

    def cell_text(tc, prefix: str) -> str:
        parts = []
        nested = 0
        for child in _block_children(tc):
            if child.tag == W_P:
                t = paragraph_text(child, stats)
                if t:
                    parts.append(t)
            elif child.tag == W_TBL:
                nested += 1
                table(child, f"{prefix}/t{nested}")
        return "\n".join(parts)

    def table(tbl, key: str):
        for r, tr in enumerate(tbl.iterchildren(W_TR), start=1):
            for c, tc in enumerate(tr.iterchildren(W_TC), start=1):
                cell_key = f"{key}.r{r}.c{c}"
                text = cell_text(tc, cell_key)
                if text:
                    out.append(SectionText(key=cell_key, type="table_cell", text=text, heading_path=path_now()))

    for child in _block_children(styles.body):
        if child.tag == W_P:
            counters["p"] += 1
            text = paragraph_text(child, stats)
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
    return out, stats


def _block_children(el):
    """Body/cell children, looking through block-level content controls."""
    for child in el:
        if child.tag == W_SDT:
            content = child.find(W_SDT_CONTENT)
            if content is not None:
                yield from _block_children(content)
        elif child.tag in (W_P, W_TBL):
            yield child


def _compact(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def assign_page_hints(sections: list[SectionText], pages: list[pdf.PageText]) -> None:
    """Best-effort: the fixed-PDF page where each section's opening text appears."""
    compact_pages = [_compact(p.text) for p in pages]
    cursor = 0
    for s in sections:
        full = _compact(s.text)
        if not full:
            continue
        order = list(range(cursor, len(compact_pages))) + list(range(0, cursor))
        # A long probe first; a short one survives tracked-change markup in the rendering.
        for probe in dict.fromkeys((full[:40], full[:12])):
            hit = next((i for i in order if probe in compact_pages[i]), None)
            if hit is not None:
                s.page_hint = hit + 1
                cursor = hit
                break


# ------------------------------------------------------------------ entry point


def extract(src: Path, expected_sha256: str, work_dir: Path, languages: str = "eng+kor") -> Extracted:
    pdf.verify_original(src, expected_sha256)
    copy = work_dir / "input.docx"
    try:
        neutralized = neutralize_external_links(src, copy)
    except zipfile.BadZipFile as exc:
        raise StepFailed("open", "Word file is damaged or not a .docx package") from exc
    fixed = convert(copy, work_dir)
    pages = pdf.pages_of(fixed, "embedded")
    if len(pages) > MAX_PAGES:
        raise StepFailed("render", f"Rendering produced {len(pages)} pages (limit {MAX_PAGES})")
    sections, stats = sections_of(src)
    assign_page_hints(sections, pages)
    pdf.verify_original(src, expected_sha256, when="after")

    lo = libreoffice_version()
    profile = {
        "converter": lo,
        "filter": EXPORT_FILTER,
        "profile": "isolated per-job LibreOffice user installation",
        "fonts": "image fonts only (DejaVu, Noto CJK); no font downloads",
        "external_links_neutralized": neutralized,
        "page_count": len(pages),
    }
    tracked = {k: v for k, v in stats.items() if v}
    details = {
        "rendering": profile,
        "tracked_changes": {
            "deleted_runs": stats["deleted_runs"],
            "inserted_runs": stats["inserted_runs"],
            "hidden_runs": stats["hidden_runs"],
            "rendered_as_markup": bool(stats["deleted_runs"] or stats["inserted_runs"]),
            "search_view": "accepted (insertions kept; deletions and hidden text excluded)",
        } if tracked else None,
        "sections": len(sections),
    }
    versions = pdf.tool_versions()
    versions.update({"libreoffice": lo, "python-docx": _docx_version(), "pipeline": PIPELINE})
    versions.pop("ocrmypdf", None)
    versions.pop("tesseract", None)
    return Extracted(
        pages=pages,
        ocr_pages=[],
        rendition_path=None,
        tool_versions=versions,
        sections=sections,
        derived=[DerivedFile(kind=Rendition.Kind.FIXED_PDF, path=fixed, media_type="application/pdf",
                             options=profile, display=True)],
        page_search=False,
        details=details,
        pipeline=PIPELINE,
    )


def _docx_version() -> str:
    try:
        from importlib.metadata import version

        return version("python-docx")
    except Exception:  # noqa: BLE001
        return "unknown"

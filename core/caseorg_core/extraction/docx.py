"""Word (.docx) reading: a fixed PDF rendering for display and page anchors, plus
semantic paragraph/table-cell sections for search.

1. Verify the original's hash. Copy it into the job directory; if the package
   links external resources (linked images, templates, frames), neutralize
   those relationship targets in the copy so the converter cannot fetch them.
2. Read the original package with python-docx/lxml into sections: body
   paragraphs (stable key p<N>) and table cells (t<N>.r<R>.c<C>). Section text is
   the *accepted* view: tracked insertions kept, tracked deletions and hidden
   (w:vanish) runs left out, so they never reach search. Counts are recorded.
3. Convert the copy with LibreOffice headless, using a private profile
   directory for this job only, a timeout, and an output size limit.
4. Extract words and geometry from every page of the fixed PDF. These page
   blocks are what the reader shows and what page anchors cite.

The fixed PDF shows what LibreOffice renders, which includes tracked-change
markup (deleted text struck through). That is recorded in run.details so the
reader can say so; page text is therefore display-only (not searched).
"""

import re
import shutil
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path

from lxml import etree

from caseorg_core.documents import outside_links
from caseorg_core.platform import processes, tools

from . import pdf
from .docx_sections import NOTE_TYPES, sections_of
from .models import Rendition
from .pdf import DerivedFile, Extracted, SectionText, StepFailed

PIPELINE = "docx-v4"
LO_TIMEOUT_S = 180
MAX_PDF_BYTES = 300 * 1024 * 1024
MAX_PAGES = 3000
MAX_PACKAGE_MEMBERS = 20_000
MAX_PACKAGE_BYTES = 512 * 1024 * 1024
MAX_PART_BYTES = 100 * 1024 * 1024
EXPORT_FILTER = "pdf:writer_pdf_Export"

REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


# ------------------------------------------------------------------ conversion


def neutralize_external_links(src: Path, dest: Path) -> int:
    """Copy src to dest; rewrite external non-hyperlink relationship targets. Returns how many."""
    with zipfile.ZipFile(src) as z:
        members = z.infolist()
        if (len(members) > MAX_PACKAGE_MEMBERS or sum(part.file_size for part in members) > MAX_PACKAGE_BYTES
                or any(part.file_size > MAX_PART_BYTES for part in members)):
            raise StepFailed("open", "The Word package exceeds the local reading size limits.", needs_review=True)
        rels = [part.filename for part in members if part.filename.endswith(".rels")]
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
            for info in members:
                out.writestr(info, changed.get(info.filename, z.read(info.filename)))
        return count


def _limits():  # runs in the converter child before exec; Windows has no such limits and never calls it
    import resource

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
    outside_links.block_in(profile)  # and for what neutralize_external_links cannot see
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
    env |= processes.system_env(work)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=work,
                            **processes.own_group(_limits))
    try:
        _, err = proc.communicate(timeout=LO_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        processes.end_group(proc)
        proc.communicate()
        raise StepFailed("render", f"Word rendering took longer than {LO_TIMEOUT_S} seconds") from exc
    finally:
        if proc.poll() is None:
            processes.end_group(proc)
    result = out_dir / (docx.stem + ".pdf")
    if proc.returncode != 0 or not result.exists() or result.stat().st_size == 0:
        # Converter stderr can name the file but not its text; keep only a short tail.
        tail = (err.decode("utf-8", "replace").strip().splitlines() or ["no output"])[-1][:120]
        raise StepFailed("render", f"LibreOffice could not render the Word file (exit {proc.returncode}: {tail})")
    if result.stat().st_size > MAX_PDF_BYTES:
        raise StepFailed("render", "The rendered Word file is too large to show.", needs_review=True)
    return result


# ------------------------------------------------------------------ page hints


def _compact(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def assign_page_hints(sections: list[SectionText], pages: list[pdf.PageText]) -> None:
    """Best-effort: the fixed-PDF page where each section's opening text appears."""
    compact_pages = [_compact(p.text) for p in pages]
    cursor = 0
    for s in sections:
        if s.type in NOTE_TYPES:
            continue  # Note text may recur in the body or be absent from the fixed PDF.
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
    sections, stats = sections_of(src)
    fixed = convert(copy, work_dir)
    pages = pdf.pages_of(fixed, "embedded")
    if len(pages) > MAX_PAGES:
        raise StepFailed("render", f"Rendering produced {len(pages)} pages (limit {MAX_PAGES})")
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
    tracked = any(stats[k] for k in ("deleted_runs", "inserted_runs", "hidden_runs"))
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
        **{
            part_name: {key: stats[f"{part_name}_{key}"] for key in ("recovered", "unavailable")}
            for part_name in NOTE_TYPES.values() if f"{part_name}_recovered" in stats
        },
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

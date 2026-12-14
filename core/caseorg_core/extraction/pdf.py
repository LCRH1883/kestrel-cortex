"""PDF text extraction with OCR for scanned pages.

1. Verify the original's hash, then measure each page's native text and image cover.
2. If any page looks scanned, build an OCR reading copy with OCRmyPDF in
   `redo` mode: native text is kept, image regions are OCRed. The copy is a
   Rendition; the original is never touched.
3. Extract words and geometry from *every* page of the displayed copy
   (OCRmyPDF's sidecar can omit pages that already had text).
"""

import logging
import os
import subprocess
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
from django.conf import settings

from caseorg_core.documents import vault
from caseorg_core.platform import tools

from .pdf_fonts import PageResources

log = logging.getLogger(__name__)

PIPELINE = "pdf-v2"
MIN_NATIVE_CHARS = 25          # fewer than this: treat page as image-only
SCANNED_IMAGE_COVER = 0.5      # big image with little text: a scan with a header
SCANNED_MAX_CHARS = 300
OCR_TIMEOUT_S = 900
OCR_HELPERS = ("tesseract", "gs")  # programs OCRmyPDF starts itself


class StepFailed(Exception):
    def __init__(self, step: str, message: str, needs_review: bool = False):
        super().__init__(message)
        self.step = step
        self.needs_review = needs_review


@dataclass
class PageText:
    page: int
    text: str
    words: list[list[float]]
    width: float
    height: float
    rotation: int
    geometry: dict
    origin: str


@dataclass
class SectionText:
    """One section block (HTML/Markdown/DOCX): offsets are code points into `text`."""

    key: str
    type: str
    text: str
    heading_path: list[str] = field(default_factory=list)
    line_start: int | None = None
    line_end: int | None = None
    page_hint: int | None = None
    origin: str = "embedded"
    geometry: dict = field(default_factory=dict)


@dataclass
class DerivedFile:
    """A file made from the original (fixed PDF, OCR copy, sanitized preview)."""

    kind: str
    path: Path
    media_type: str
    options: dict = field(default_factory=dict)
    display: bool = False  # the copy page blocks and rectangles refer to (run.rendition)


@dataclass
class Extracted:
    pages: list[PageText]
    ocr_pages: list[int]
    rendition_path: Path | None
    tool_versions: dict = field(default_factory=dict)
    sections: list[SectionText] = field(default_factory=list)
    derived: list[DerivedFile] = field(default_factory=list)
    page_search: bool = True  # False: page text is display-only (search reads the sections)
    details: dict = field(default_factory=dict)
    pipeline: str = ""


def normalize_for_search(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    for dash in "‐‑‒–—−":
        text = text.replace(dash, "-")
    return " ".join(text.split())


def _open(path: Path):
    try:
        doc = pdfplumber.open(path)
        doc.rsrcmgr = PageResources()
        return doc
    except Exception as exc:  # pdfminer raises several unrelated types
        name = type(exc).__name__
        if "Password" in name or "Encrypt" in name:
            raise StepFailed("locked", "This PDF is encrypted. Request an unlocked copy.", needs_review=True) from exc
        raise StepFailed("open", f"PDF could not be read ({name})") from exc


def scanned_pages(path: Path) -> list[int]:
    result = []
    with _open(path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            chars = len([c for c in page.chars if not c["text"].isspace()])
            area = float(page.width * page.height) or 1.0
            cover = sum(
                max(0.0, float(img["x1"] - img["x0"])) * max(0.0, float(img["bottom"] - img["top"]))
                for img in page.images
            ) / area
            if chars < MIN_NATIVE_CHARS or (cover > SCANNED_IMAGE_COVER and chars < SCANNED_MAX_CHARS):
                result.append(i)
    return result


def _resolve_ocr_languages(requested: str) -> str:
    """Keep only requested Tesseract languages that are installed on this computer.

    Standard desktop Tesseract installs (e.g. Homebrew ``tesseract``) often ship with ``eng``
    only, while the default profile asks for ``eng+kor``. Dropping missing secondary languages
    lets OCR succeed instead of aborting with a missing-language error.
    """
    parts = [lang.strip() for lang in requested.split("+") if lang.strip()]
    if not parts:
        return requested
    installed = tools.tesseract_languages()
    if not installed:
        return requested
    installed_set = set(installed)
    available = [lang for lang in parts if lang in installed_set]
    if not available:
        raise StepFailed(
            "ocr",
            f"Tesseract OCR is missing language data for {requested} (installed: {', '.join(installed)}).",
            needs_review=True,
        )
    missing = [lang for lang in parts if lang not in installed_set]
    if missing:
        log.warning("Tesseract language data missing for %s; running OCR with %s", "+".join(missing), "+".join(available))
    return "+".join(available)


def run_ocr(
    src: Path,
    dest: Path,
    languages: str,
    extra: list[str] | None = None,
    *,
    deskew: bool = False,
) -> None:
    """OCRmyPDF; `extra` replaces the default `--mode redo` (e.g. `--image-dpi` for images)."""
    try:
        ocrmypdf_cmd = tools.command("ocrmypdf")
        for helper in OCR_HELPERS:
            tools.require(helper)
    except tools.ToolMissing as exc:
        raise StepFailed("ocr", f"OCR is not available: {exc} The file is stored, but its scanned pages cannot be "
                         "read until OCR is installed; then retry this file from Health.", needs_review=True) from exc
    resolved_languages = _resolve_ocr_languages(languages)
    profile = Path(settings.VAULT_DIR) / "tmp" / "home"
    profile.mkdir(parents=True, exist_ok=True)
    mode_args = list(extra) if extra is not None else ["--mode", "redo"]
    # OCRmyPDF rejects --deskew with --mode redo; only pass it when forcing/skipping or on image inputs.
    is_redo = "--redo-ocr" in mode_args or (
        "--mode" in mode_args
        and mode_args.index("--mode") + 1 < len(mode_args)
        and mode_args[mode_args.index("--mode") + 1] == "redo"
    )
    quality_args = ["--oversample", "300", "--tesseract-pagesegmode", "4"]
    if deskew and not is_redo:
        quality_args.append("--deskew")
    cmd = [
        # Use Tesseract's sandwich renderer so Hangul/CJK glyphs get a proper ToUnicode CMap
        # (OCRmyPDF's default hocr renderer drops non-Latin text from the invisible layer).
        *ocrmypdf_cmd, *mode_args, *quality_args, "-l", resolved_languages,
        "--pdf-renderer", "sandwich",
        "--output-type", "pdf", "--optimize", "0", "--jobs", "1", "--tesseract-timeout", "180", "--quiet",
        str(src), str(dest),
    ]
    env = {**os.environ, "HOME": str(profile), "OMP_THREAD_LIMIT": "1",
           "PATH": tools.search_path("ocrmypdf", *OCR_HELPERS)}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=OCR_TIMEOUT_S, env=env)
    except subprocess.TimeoutExpired as exc:
        raise StepFailed("ocr", f"OCR took longer than {OCR_TIMEOUT_S // 60} minutes") from exc
    if proc.returncode == 8:
        raise StepFailed("locked", "This PDF is encrypted. Request an unlocked copy.", needs_review=True)
    if proc.returncode != 0:
        # stderr can quote document text; keep only the last line's error class.
        tail = (proc.stderr.strip().splitlines() or ["no output"])[-1][:120]
        raise StepFailed("ocr", f"OCRmyPDF exit {proc.returncode}: {tail}")


def page_text(page, number: int, origin: str) -> PageText:
    """Words grouped into lines; offsets are code points into the page text."""
    crop = page.cropbox  # (x0, top, x1, bottom) in displayed, top-left coordinates
    cw = float(crop[2] - crop[0]) or 1.0
    ch = float(crop[3] - crop[1]) or 1.0
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
    words.sort(key=lambda w: (round(0.5 * (float(w["top"]) + float(w["bottom"])), 1), float(w["x0"])))

    lines: list[list[dict]] = []
    line_stats: list[tuple[float, float, float, float]] = []  # (mean_mid, min_top, max_bottom, mean_h)
    for w in words:
        w_top = float(w["top"])
        w_bot = float(w["bottom"])
        w_h = max(1.0, w_bot - w_top)
        w_mid = 0.5 * (w_top + w_bot)
        placed = False
        if lines:
            l_mid, l_top, l_bot, l_h = line_stats[-1]
            tol = max(2.5, 0.55 * max(l_h, w_h))
            overlap = min(w_bot, l_bot) - max(w_top, l_top)
            if abs(w_mid - l_mid) <= tol or overlap >= 0.4 * min(w_h, l_h):
                lines[-1].append(w)
                n = len(lines[-1])
                line_stats[-1] = (
                    (l_mid * (n - 1) + w_mid) / n,
                    min(l_top, w_top),
                    max(l_bot, w_bot),
                    (l_h * (n - 1) + w_h) / n,
                )
                placed = True
        if not placed:
            lines.append([w])
            line_stats.append((w_mid, w_top, w_bot, w_h))

    text_parts: list[str] = []
    out_words: list[list[float]] = []
    pos = 0
    for li, line in enumerate(lines):
        line.sort(key=lambda w: float(w["x0"]))
        if li:
            text_parts.append("\n")
            pos += 1
        for wi, w in enumerate(line):
            if wi:
                text_parts.append(" ")
                pos += 1
            t = w["text"]
            start, end = pos, pos + len(t)
            text_parts.append(t)
            pos = end
            out_words.append([
                start, end,
                round((float(w["x0"]) - float(crop[0])) / cw, 5),
                round((float(w["top"]) - float(crop[1])) / ch, 5),
                round((float(w["x1"]) - float(crop[0])) / cw, 5),
                round((float(w["bottom"]) - float(crop[1])) / ch, 5),
            ])

    return PageText(
        page=number,
        text="".join(text_parts),
        words=out_words,
        width=cw,
        height=ch,
        rotation=int(page.rotation),
        geometry={
            "mediabox": [float(v) for v in page.mediabox],
            "cropbox": [float(v) for v in crop],
            "convention": "word boxes normalized 0..1 to cropbox, top-left origin, after /Rotate",
        },
        origin=origin,
    )


def tool_versions() -> dict:
    versions = {"pdfplumber": pdfplumber.__version__, "pipeline": PIPELINE}
    for name in ("ocrmypdf", "tesseract"):
        versions[name] = tools.version(name) or "unavailable"
    return versions


def extract(
    src: Path, expected_sha256: str, work_dir: Path, languages: str = "eng+kor", force_ocr: bool = False,
    *, original_review_limit: int = 0,
) -> Extracted:
    """`force_ocr` (user asked for OCR): OCR every page, replacing whatever text layer the file
    has, e.g. a garbled or partial one. The original is untouched; the result is a reading copy."""
    if vault.sha256_of(src) != expected_sha256:
        raise StepFailed("verify", "Original file does not match its recorded hash", needs_review=True)

    with _open(src) as doc:
        total_pages = len(doc.pages)
    if force_ocr:
        ocr_pages = list(range(1, total_pages + 1))
    else:
        ocr_pages = scanned_pages(src)
    reading = src
    rendition_path = None
    details = {}
    keep_original = 0 < total_pages <= original_review_limit
    if ocr_pages:
        rendition_path = work_dir / "ocr.pdf"
        # When forcing OCR or when every page is image-only/scanned, --mode force + --deskew
        # straightens scanned pages and avoids dropping margin paragraph numbers. Mixed PDFs keep
        # --mode redo so native digital text on non-scanned pages is preserved untouched.
        all_scanned = total_pages > 0 and len(ocr_pages) == total_pages
        use_force = force_ocr or all_scanned
        try:
            run_ocr(
                src,
                rendition_path,
                languages,
                extra=["--mode", "force"] if use_force else None,
                deskew=use_force,
            )
        except StepFailed as exc:
            if not keep_original or exc.step != "ocr":
                raise
            details["warning"] = "Standard OCR failed. The original is available for alternate OCR review."
            rendition_path, ocr_pages = None, []
        else:
            reading = rendition_path

    pages = []
    with _open(reading) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            pages.append(page_text(page, i, "ocr" if i in ocr_pages else "embedded"))
            page.flush_cache()
        if pdf.rsrcmgr.incomplete:
            details.setdefault("warning", "Some embedded font characters could not be read. Check the page or run OCR.")
    if keep_original and rendition_path and (details.get("warning") or any(not p.text.strip() for p in pages)):
        pages = pages_of(src, "embedded")
        details["warning"] = "Standard OCR was incomplete. The original is available for alternate OCR review."
        rendition_path, ocr_pages = None, []

    # The original must be byte-identical after processing.
    if vault.sha256_of(src) != expected_sha256:
        raise StepFailed("verify", "Original file changed during processing", needs_review=True)

    return Extracted(pages=pages, ocr_pages=ocr_pages, rendition_path=rendition_path, tool_versions=tool_versions(),
                     pipeline=PIPELINE, details=details)


def pages_of(path: Path, origin: str) -> list[PageText]:
    """Words and geometry of every page of a derived PDF (fixed rendering or OCR copy)."""
    out = []
    with _open(path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            out.append(page_text(page, i, origin))
            page.flush_cache()
    return out


def verify_original(src: Path, expected_sha256: str, when: str = "before") -> None:
    if vault.sha256_of(src) != expected_sha256:
        message = (
            "Original file does not match its recorded hash" if when == "before"
            else "Original file changed during processing"
        )
        raise StepFailed("verify", message, needs_review=True)

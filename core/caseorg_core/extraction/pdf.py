"""PDF text extraction with OCR for scanned pages.

1. Verify the original's hash, then measure each page's native text and image cover.
2. If any page looks scanned, build an OCR reading copy with OCRmyPDF in
   `redo` mode: native text is kept, image regions are OCRed. The copy is a
   Rendition; the original is never touched.
3. Extract words and geometry from *every* page of the displayed copy
   (OCRmyPDF's sidecar can omit pages that already had text).
"""

import os
import subprocess
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
from django.conf import settings

from caseorg_core.documents import vault

PIPELINE = "pdf-v1"
MIN_NATIVE_CHARS = 25          # fewer than this: treat page as image-only
SCANNED_IMAGE_COVER = 0.5      # big image with little text: a scan with a header
SCANNED_MAX_CHARS = 300
OCR_TIMEOUT_S = 900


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
        return pdfplumber.open(path)
    except Exception as exc:  # pdfminer raises several unrelated types
        name = type(exc).__name__
        if "Password" in name or "Encrypt" in name:
            raise StepFailed("open", "PDF is encrypted; request an unlocked copy", needs_review=True) from exc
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


def run_ocr(src: Path, dest: Path, languages: str, extra: list[str] | None = None) -> None:
    """OCRmyPDF; `extra` replaces the default `--mode redo` (e.g. `--image-dpi` for images)."""
    profile = Path(settings.VAULT_DIR) / "tmp" / "home"
    profile.mkdir(parents=True, exist_ok=True)
    cmd = [
        # Use Tesseract's sandwich renderer so Hangul/CJK glyphs get a proper ToUnicode CMap
        # (OCRmyPDF's default hocr renderer drops non-Latin text from the invisible layer).
        "ocrmypdf", *(extra if extra is not None else ["--mode", "redo"]), "-l", languages,
        "--pdf-renderer", "sandwich",
        "--output-type", "pdf", "--optimize", "0", "--jobs", "1", "--tesseract-timeout", "180", "--quiet",
        str(src), str(dest),
    ]
    env = {**os.environ, "HOME": str(profile), "OMP_THREAD_LIMIT": "1"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=OCR_TIMEOUT_S, env=env)
    except subprocess.TimeoutExpired as exc:
        raise StepFailed("ocr", f"OCR took longer than {OCR_TIMEOUT_S // 60} minutes") from exc
    if proc.returncode == 8:
        raise StepFailed("ocr", "PDF is encrypted; request an unlocked copy", needs_review=True)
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
    words.sort(key=lambda w: (round(float(w["top"]), 1), float(w["x0"])))

    lines: list[list[dict]] = []
    for w in words:
        if lines:
            last = lines[-1]
            ref = last[0]
            tol = max(2.0, 0.5 * float(ref["bottom"] - ref["top"]))
            if abs(float(w["top"]) - float(ref["top"])) <= tol:
                last.append(w)
                continue
        lines.append([w])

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
    for name, cmd in {"ocrmypdf": ["ocrmypdf", "--version"], "tesseract": ["tesseract", "--version"]}.items():
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            versions[name] = (out.stdout or out.stderr).splitlines()[0].strip()
        except (OSError, subprocess.TimeoutExpired, IndexError):
            versions[name] = "unavailable"
    return versions


def extract(
    src: Path, expected_sha256: str, work_dir: Path, languages: str = "eng+kor", force_ocr: bool = False
) -> Extracted:
    """`force_ocr` (user asked for OCR): OCR every page, replacing whatever text layer the file
    has, e.g. a garbled or partial one. The original is untouched; the result is a reading copy."""
    if vault.sha256_of(src) != expected_sha256:
        raise StepFailed("verify", "Original file does not match its recorded hash", needs_review=True)

    if force_ocr:
        with _open(src) as doc:
            ocr_pages = list(range(1, len(doc.pages) + 1))
    else:
        ocr_pages = scanned_pages(src)
    reading = src
    rendition_path = None
    if ocr_pages:
        rendition_path = work_dir / "ocr.pdf"
        run_ocr(src, rendition_path, languages, extra=["--mode", "force"] if force_ocr else None)
        reading = rendition_path

    pages = []
    with _open(reading) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            pages.append(page_text(page, i, "ocr" if i in ocr_pages else "embedded"))
            page.flush_cache()

    # The original must be byte-identical after processing.
    if vault.sha256_of(src) != expected_sha256:
        raise StepFailed("verify", "Original file changed during processing", needs_review=True)

    return Extracted(pages=pages, ocr_pages=ocr_pages, rendition_path=rendition_path, tool_versions=tool_versions(),
                     pipeline=PIPELINE)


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

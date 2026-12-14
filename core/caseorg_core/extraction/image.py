"""Images: keep the captured original; make a local OCR reading copy with its own lineage.

1. Verify the hash; open with Pillow under a pixel limit.
2. Make a normalized working PNG: EXIF orientation applied (as browsers display
   the original), transparency flattened onto white (OCRmyPDF refuses alpha),
   first frame only. DPI comes from the file, or 150 is assumed and recorded.
3. OCRmyPDF turns that PNG into a one-page PDF whose page box is exactly the
   image, so word boxes normalized to the page are also normalized to the
   displayed original (top-left origin). That PDF is a Rendition (ocr_pdf)
   with the lineage recorded in its options.
"""

import warnings

from PIL import Image, ImageOps

from . import pdf
from .models import Rendition
from .pdf import DerivedFile, Extracted, StepFailed

PIPELINE = "image-v1"
MAX_PIXELS = 60_000_000
ASSUMED_DPI = 150
MIN_DPI, MAX_DPI = 50, 1200


def prepare(src, dest) -> dict:
    """Write the normalized working PNG; return the facts recorded as lineage."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(src) as probe:
                width, height = probe.size
                if width * height > MAX_PIXELS:
                    raise StepFailed("open", f"Image is too large to read ({width}×{height} pixels)")
                frames = getattr(probe, "n_frames", 1)
                fmt = probe.format
                dpi = probe.info.get("dpi")
                orientation = probe.getexif().get(0x0112, 1)
                probe.seek(0)
                img = ImageOps.exif_transpose(probe)
                if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
                    rgba = img.convert("RGBA")
                    flat = Image.new("RGB", rgba.size, (255, 255, 255))
                    flat.paste(rgba, mask=rgba.split()[-1])
                    img = flat
                elif img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                try:
                    x, y = (float(dpi[0]), float(dpi[1])) if dpi else (0.0, 0.0)
                except (TypeError, ValueError, IndexError):
                    x = y = 0.0
                assumed = not (MIN_DPI <= x <= MAX_DPI and MIN_DPI <= y <= MAX_DPI)
                use_dpi = ASSUMED_DPI if assumed else int(round(x))
                img.save(dest, format="PNG", dpi=(use_dpi, use_dpi))
                display = img.size
    except StepFailed:
        raise
    except (OSError, ValueError, Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise StepFailed("open", f"Image could not be read ({type(exc).__name__})") from exc
    return {
        "format": fmt,
        "stored_size": [width, height],
        "display_size": list(display),
        "exif_orientation": orientation,
        "exif_transposed": orientation not in (None, 1),
        "frames": frames,
        "frame_used": 1,
        "dpi": use_dpi,
        "dpi_assumed": assumed,
        "coordinates": "normalized 0..1 to the displayed (EXIF-oriented) image, top-left origin",
    }


def extract(src, expected_sha256: str, work_dir, languages: str = "eng+kor") -> Extracted:
    pdf.verify_original(src, expected_sha256)
    working = work_dir / "page.png"
    facts = prepare(src, working)
    out = work_dir / "ocr.pdf"
    pdf.run_ocr(working, out, languages, extra=["--image-dpi", str(facts["dpi"])])
    pages = pdf.pages_of(out, "ocr")
    pdf.verify_original(src, expected_sha256, when="after")
    lineage = {
        **facts,
        "lineage": "original image → oriented, flattened PNG (first frame) → OCRmyPDF page sized to the image",
        "languages": languages,
    }
    details = {"image": facts}
    if facts["frames"] > 1:
        details["warning"] = f"Only the first of {facts['frames']} frames was read"
    return Extracted(
        pages=pages,
        ocr_pages=[p.page for p in pages],
        rendition_path=None,
        tool_versions=pdf.tool_versions() | {"pipeline": PIPELINE},
        derived=[DerivedFile(kind=Rendition.Kind.OCR_PDF, path=out, media_type="application/pdf",
                             options=lineage, display=True)],
        details=details,
        pipeline=PIPELINE,
    )

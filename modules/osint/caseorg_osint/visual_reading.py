"""Render only verified local bytes to a bounded opaque raster in an isolated process."""

from hashlib import sha256
from io import BytesIO
import json
import math
import resource
import sys

MAX_EDGE = 2048
MAX_PIXELS = 50_000_000


def render_pdf(data, number):
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(data) as doc:
        if not 1 <= number <= len(doc):
            raise ValueError
        page = doc[number - 1]
        try:
            width, height = page.get_size()
            if not all(math.isfinite(v) and v > 0 for v in (width, height)):
                raise ValueError
            bitmap = page.render(scale=min(2.0, (MAX_EDGE - 1) / max(width, height)))
            try:
                return bitmap.to_pil().convert("RGB"), len(doc)
            finally:
                bitmap.close()
        finally:
            page.close()


def render_image(data, number):
    import pillow_heif
    from PIL import Image, ImageOps

    # One thread keeps the decoder inside this process's memory limit.
    pillow_heif.options.DECODE_THREADS = 1
    pillow_heif.register_heif_opener()
    with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP", "TIFF", "HEIF"]) as source:
        if source.width * source.height > MAX_PIXELS:
            raise ValueError
        count = source.n_frames if source.format == "TIFF" else 1
        # A HEIC file opens at its main photo. Others in it can be a depth map or part of a burst.
        still = source.format in ("TIFF", "HEIF") or not getattr(source, "is_animated", False)
        if not 1 <= number <= count or not still:
            raise ValueError
        if source.format != "HEIF":
            source.seek(number - 1)
        if source.width * source.height > MAX_PIXELS:
            raise ValueError
        # Honor the camera orientation before measuring. Strip metadata and hidden color channels.
        oriented = ImageOps.exif_transpose(source)
        oriented.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
        overlay = oriented.convert("RGBA")
        image = Image.new("RGB", overlay.size, "white")
        image.paste(overlay, mask=overlay.getchannel("A"))
        return image, count


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (7, 7))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2, 768 * 1024**2))
    page = int(sys.argv[1])
    data = sys.stdin.buffer.read(32 * 1024**2 + 1)
    if len(data) > 32 * 1024**2:
        raise ValueError
    image, count = (render_pdf if data.startswith(b"%PDF-") else render_image)(data, page)
    image.info.clear()
    info = {
        "page_count": count, "page_width": image.width, "page_height": image.height,
        "preview_sha256": sha256(f"{image.width}x{image.height}:".encode() + image.tobytes()).hexdigest(),
    }
    if len(sys.argv) > 2:
        x, y, width, height = map(int, sys.argv[2:])
        if not (0 <= x < x + width <= image.width and 0 <= y < y + height <= image.height):
            raise ValueError
        image = image.crop((x, y, x + width, y + height))
        info.update(x=x, y=y, width=width, height=height)
    result = BytesIO()
    image.save(result, format="PNG", compress_level=3)
    sys.stdout.buffer.write(json.dumps(info).encode() + b"\n" + result.getvalue())


if __name__ == "__main__":
    main()

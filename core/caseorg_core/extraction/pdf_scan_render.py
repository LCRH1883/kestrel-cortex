"""Render one already verified review page in an isolated, resource-limited child."""
import json
import math
import resource
import sys


def render():
    import pypdfium2 as pdfium

    resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    data = sys.stdin.buffer.read(20 * 1024**2 + 1)
    if len(data) > 20 * 1024**2:
        raise ValueError
    with pdfium.PdfDocument(data) as doc:
        if len(doc) != 1:
            raise ValueError
        page = doc[0]
        width, height = page.get_size()
        if not all(math.isfinite(x) and 1 <= x <= 5999 for x in (width, height)):
            raise ValueError
        scale = min(300/72, 5999/max(width, height), math.sqrt(15_900_000/(width*height)))
        if scale < 1:
            raise ValueError
        bitmap = page.render(scale=scale)
        try:
            image = bitmap.to_pil().convert("RGB")
            info = [width, height, image.width, image.height, round(72 * scale)]
            sys.stdout.buffer.write(json.dumps(info).encode() + b"\n" + image.tobytes())
        finally:
            bitmap.close()
            page.close()


if __name__ == "__main__":
    render()

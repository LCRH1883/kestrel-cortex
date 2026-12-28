"""Read embedded PDF text in a bounded helper process."""

import json
import resource
import sys

from .read_original import MAX_PAGES, PAGE_LIMIT, TEXT_LIMIT


def read(path):
    import pypdfium2 as pdfium

    pages = []
    remaining = TEXT_LIMIT
    partial = False
    with pdfium.PdfDocument(path) as doc:
        partial = len(doc) > MAX_PAGES
        for idx in range(min(len(doc), MAX_PAGES)):
            if remaining <= 0:
                partial = True
                break
            page = doc[idx]
            try:
                text_page = page.get_textpage()
                try:
                    n = text_page.count_chars()
                    count = min(n, PAGE_LIMIT, remaining)
                    text = text_page.get_text_range(0, count) if count else ""
                    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
                    partial |= count < n or not text.strip()
                    pages.append(text)
                    remaining -= len(text)
                finally:
                    text_page.close()
            finally:
                page.close()
    if not any(p.strip() for p in pages):
        return {"status": "unavailable", "pages": []}
    return {"status": "partial" if partial else "ready", "pages": pages}


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    print(json.dumps(read(sys.argv[1]), ensure_ascii=True))

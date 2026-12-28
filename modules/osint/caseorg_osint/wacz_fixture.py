"""A synthetic, two-date collection for the focused archive import/replay tests."""

import base64
import gzip
import hashlib
from io import BytesIO
import json
from uuid import UUID
from zipfile import ZipFile


PAGE_URL = "https://survey.example.test/harbour"
FIRST = "2024-05-01T10:00:00Z"
SECOND = "2024-05-02T10:00:00Z"


def sample_wacz(*, wrong_hash=False, omit_second=False, first_page_date=FIRST, list_pages=True, include_html=True):
    pages = [{"format": "json-pages-1.0", "id": "pages", "title": "All Pages"},
             {"url": PAGE_URL, "ts": first_page_date, "title": "Harbour survey"},
             {"url": PAGE_URL, "ts": SECOND, "title": "Second survey"}]
    early = (b'<h1>Harbour survey</h1><p>Beacon station opened.</p>'
             b'<img src="/flag.png" alt="Survey flag"><img src="/missing.png" alt="Missing flag">')
    late = b"<h1>Second survey</h1><p>Beacon station closed.</p>"
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNQqFgAAAH0ATnWiNJaAAAAAElFTkSuQmCC")
    warc = bytearray()
    index = []
    for number, (url, date, mime, body) in enumerate([
        (PAGE_URL, FIRST, "text/html", early), (PAGE_URL, SECOND, "text/html", late),
        ("https://survey.example.test/flag.png", FIRST, "image/png", png),
    ], 1):
        if (omit_second and date == SECOND) or (not include_html and mime == "text/html"):
            continue
        http = f"HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
        header = (f"WARC/1.1\r\nWARC-Type: response\r\nWARC-Record-ID: <urn:uuid:{UUID(int=number)}>\r\n"
                  f"WARC-Target-URI: {url}\r\nWARC-Date: {date}\r\nContent-Type: application/http; msgtype=response\r\n"
                  f"Content-Length: {len(http)}\r\n\r\n").encode()
        member = gzip.compress(header + http + b"\r\n\r\n", mtime=0)
        cdx = {"url": url, "status": "200", "mime": mime, "offset": str(len(warc)), "length": str(len(member)),
               "digest": base64.b32encode(hashlib.sha1(body).digest()).decode(), "filename": "survey.warc.gz"}
        datekey = "".join(c for c in date if c.isdigit())
        index.append("test,example,survey)/" + url.rsplit("/", 1)[1] + " " + datekey + " " + json.dumps(cdx))
        warc.extend(member)
    resources = {"archive/survey.warc.gz": bytes(warc),
                 "pages/pages.jsonl": "\n".join(json.dumps(p) for p in (pages if list_pages else pages[:1])).encode() + b"\n",
                 "indexes/index.cdxj": "\n".join(sorted(index)).encode() + b"\n"}
    manifest = {"profile": "data-package", "wacz_version": "1.1.1", "title": "Synthetic harbour archive", "resources": [
        {"name": path.rsplit("/", 1)[1], "path": path, "bytes": len(raw), "hash": "sha256:" + hashlib.sha256(raw).hexdigest()}
        for path, raw in resources.items()]}
    if wrong_hash:
        manifest["resources"][0]["hash"] = "sha256:" + "0" * 64
    manifest_bytes = json.dumps(manifest).encode()
    result = BytesIO()
    with ZipFile(result, "w") as archive:
        for path, data in resources.items():
            archive.writestr(path, data)
        archive.writestr("datapackage.json", manifest_bytes)
        archive.writestr("datapackage-digest.json", json.dumps({"path": "datapackage.json",
            "hash": "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()}))
    return result.getvalue()

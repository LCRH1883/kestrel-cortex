"""Read bounded WARC records from an already expanded local archive member."""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from gzip import GzipFile
from io import BytesIO
import re
from urllib.parse import urlsplit, urlunsplit
import zlib

from warcio.bufferedreaders import ChunkedDataException, ChunkedDataReader
from warcio.exceptions import ArchiveLoadFailed
from warcio.recordloader import ArcWarcRecordLoader
from warcio.statusandheaders import StatusAndHeadersParserException


MIB = 1024 * 1024
MAX_WARC = 96 * MIB
MAX_BODY = 8 * MIB
MAX_RECORDS = 20_000


class WaczError(ValueError):
    pass


@dataclass
class Budget:
    expanded: int = 0
    decoded: int = 0
    records: int = 0


@dataclass(frozen=True)
class WaczResponse:
    url: str
    captured_at: datetime
    status: int
    content_type: str
    body: bytes
    unavailable: str = ""
    location: str = ""


@dataclass(frozen=True)
class Capture:
    response: WaczResponse
    record_id: str
    revisit: bool
    refers_to: str
    target: str
    target_date: str


def timestamp(value):
    if not isinstance(value, str) or len(value) > 70:
        raise WaczError("A page or WARC record has an invalid capture timestamp.")
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is None:
            raise ValueError
        return date.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise WaczError("A page or WARC record has an invalid capture timestamp.") from exc


def url_key(value):
    if not isinstance(value, str) or len(value) > 8192 or any(ord(c) < 32 or c == chr(127) for c in value):
        return ""
    try:
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return ""
        netloc = parts.netloc
        if parts.port == {"http": 80, "https": 443}[parts.scheme]:
            netloc = netloc.rsplit(":", 1)[0]
        userinfo, separator, host = netloc.rpartition("@")
        return urlunsplit((parts.scheme, userinfo + separator + host.lower(), parts.path or "/", parts.query, ""))
    except ValueError:
        return ""


class HeaderStream(BytesIO):
    """Bound the header parser before it constructs header strings or tuples."""
    def start_headers(self):
        self.header_bytes = 0
        self.header_lines = 0

    def readline(self, size=-1):
        line = super().readline(min(size, 16_385) if size >= 0 else 16_385)
        self.header_bytes += len(line)
        self.header_lines += 1
        if len(line) > 16_384 or self.header_bytes > 65_536 or self.header_lines > 512:
            raise WaczError("A WARC or HTTP header exceeds the archive reading limits.")
        return line


def gzip_bytes(raw, maximum):
    with GzipFile(fileobj=BytesIO(raw)) as gz:
        return gz.read(maximum + 1)


def _deflate(raw):
    for mode in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            decoder = zlib.decompressobj(mode)
            decoded = decoder.decompress(raw, MAX_BODY + 1)
            if len(decoded) <= MAX_BODY and (not decoder.eof or decoder.unused_data):
                raise zlib.error("Incomplete HTTP deflate body")
            return decoded
        except zlib.error:
            if mode < 0:
                raise


def _body(stream, http, budget):
    if stream.limit > MAX_BODY:
        return b"", "Captured resource exceeds the 8 MiB replay limit."
    data = stream.read()
    transfer = (http.get_header("Transfer-Encoding") or "").lower().strip()
    encoding = (http.get_header("Content-Encoding") or "").lower().strip()
    try:
        if transfer == "chunked":
            data = ChunkedDataReader(BytesIO(data), raise_exceptions=True).read()
        elif transfer not in ("", "identity"):
            return b"", "The HTTP transfer encoding is unsupported."
        if encoding in ("gzip", "x-gzip"):
            data = gzip_bytes(data, MAX_BODY)
        elif encoding == "deflate":
            data = _deflate(data)
        elif encoding not in ("", "identity"):
            return b"", "The HTTP content encoding is unsupported."
    except (OSError, EOFError, ChunkedDataException, zlib.error, ValueError):
        return b"", "The archived HTTP body could not be decoded."
    budget.decoded += len(data)
    if budget.decoded > MAX_WARC:
        raise WaczError("The archive exceeds the 96 MiB decoded response limit.")
    if len(data) > MAX_BODY:
        return b"", "Captured resource exceeds the 8 MiB replay limit."
    return data, ""


def _capture(record, loader, budget):
    headers = record.rec_headers
    url = headers.get_header("WARC-Target-URI")
    if record.rec_type not in ("response", "revisit", "resource") or not url_key(url):
        return None
    date = timestamp(headers.get_header("WARC-Date"))
    reason, mime, location, body, status = "", "", "", b"", 0
    if record.rec_type == "resource":
        mime = headers.get_header("Content-Type") or ""
        status = 200
        if record.raw_stream.limit > MAX_BODY:
            reason = "Captured resource exceeds the 8 MiB replay limit."
        else:
            body = record.raw_stream.read()
    else:
        try:
            http = loader.load_http_headers(record.rec_type, url, record.raw_stream, record.length)
        except (StatusAndHeadersParserException, EOFError, ValueError):
            http = None
        if http and re.fullmatch(r"[1-5][0-9]{2}", http.get_statuscode() or ""):
            status = int(http.get_statuscode())
            mime = http.get_header("Content-Type") or ""
            location = http.get_header("Location") or ""
            if record.rec_type == "response":
                size = record.raw_stream.limit
                declared = http.get_header("Content-Length")
                has_length = declared and declared.isascii() and declared.isdigit()
                if (has_length and str(size) != (declared.lstrip("0") or "0") and status not in (204, 304)
                        and not http.get_header("Transfer-Encoding")):
                    reason = "The archived HTTP body differs from its declared length."
                elif status == 206:
                    reason = "This response contains a partial byte range."
                else:
                    body, reason = _body(record.raw_stream, http, budget)
        elif record.rec_type == "response":
            reason = "This response has no readable HTTP status or headers."
    if headers.get_header("WARC-Truncated") or headers.get_header("WARC-Segment-Number"):
        reason = "Only part of this WARC resource was captured."
    return Capture(WaczResponse(url, date, status, mime, body if not reason else b"", reason, location),
                   headers.get_header("WARC-Record-ID") or "", record.rec_type == "revisit",
                   headers.get_header("WARC-Refers-To") or "", headers.get_header("WARC-Refers-To-Target-URI") or "",
                   headers.get_header("WARC-Refers-To-Date") or "")


def read_records(raw, compressed, budget):
    remaining = MAX_WARC - budget.expanded
    data = gzip_bytes(raw, remaining) if compressed else raw
    if not data or len(data) > remaining:
        raise WaczError("A WARC is empty or the archive exceeds 96 MiB of expanded WARC data.")
    budget.expanded += len(data)
    stream = HeaderStream(data)
    loader = ArcWarcRecordLoader(verify_http=True, arc2warc=False)
    captures = []
    while stream.tell() < len(data):
        stream.start_headers()
        first = stream.readline()
        while first in (b"\n", b"\r\n"):
            first = stream.readline()
        if not first:
            break
        if first.rstrip(b"\r\n") not in (b"WARC/1.0", b"WARC/1.1"):
            raise WaczError("A WARC record has an invalid version or boundary.")
        budget.records += 1
        if budget.records > MAX_RECORDS:
            raise WaczError("An archive may contain up to 20,000 WARC records.")
        try:
            record = loader.parse_record_stream(stream, statusline=first, known_format="warc", no_record_parse=True)
        except (ArchiveLoadFailed, StatusAndHeadersParserException, EOFError, ValueError) as exc:
            raise WaczError("A WARC record header is invalid.") from exc
        length = record.rec_headers.get_header("Content-Length") or ""
        if not length.isascii() or not length.isdigit() or len(length) > 12:
            raise WaczError("A WARC record has an invalid content length.")
        end = stream.tell() + int(length)
        if end > len(data):
            raise WaczError("A WARC record ends before its declared content length.")
        stream.start_headers()
        capture = _capture(record, loader, budget)
        if capture:
            captures.append(capture)
        stream.seek(end)
    return captures


def resolve_records(captures):
    """A revisit may borrow a payload only from its explicitly identified local record."""
    by_id = {c.record_id: c.response for c in captures if not c.revisit and c.record_id}
    by_date = {(url_key(c.response.url), c.response.captured_at): c.response for c in captures if not c.revisit}
    for capture in captures:
        result = capture.response
        if not capture.revisit or result.unavailable:
            yield result
            continue
        origin = by_id.get(capture.refers_to)
        if not origin and capture.target and capture.target_date:
            origin = by_date.get((url_key(capture.target.strip("<>")), timestamp(capture.target_date)))
        if not origin:
            yield replace(result, unavailable="The referenced WARC revisit payload is unavailable in this archive.")
        else:
            yield replace(result, status=result.status or origin.status, content_type=result.content_type or origin.content_type,
                          body=origin.body, unavailable=origin.unavailable, location=result.location or origin.location)

"""Inspect a single local WACZ 1.x package (specs.webrecorder.net/wacz/1.1.1/)."""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
from io import BytesIO
import json
import re
from stat import S_ISLNK
import struct
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile, _ECD_ENTRIES_TOTAL, _ECD_SIZE, _EndRecData
import zlib

from .wacz_records import Budget, MIB, WaczError, WaczResponse, read_records, resolve_records, timestamp, url_key


MAX_ARCHIVE = 32 * MIB
MAX_ZIP_EXPANDED = 64 * MIB
MAX_PAGES = 200
# Page entries may record navigation start while the WARC timestamps the response.
PAGE_CAPTURE_SKEW = timedelta(minutes=5)


@dataclass(frozen=True)
class WaczPage:
    number: int
    title: str
    url: str
    captured_at: datetime
    inferred: bool = False


def _closest(records, date):
    if not records:
        return None
    idx = bisect_left(records, date, key=lambda row: row.captured_at)
    return min(records[max(0, idx - 1):idx + 1], key=lambda row: abs(row.captured_at - date))


class WaczArchive:
    def __init__(self, title, version, pages, captures):
        self.title = title
        self.version = version
        responses = list(resolve_records(captures))
        catalog = list(pages)
        listed_urls = {url_key(page.url) for page in pages}
        inferred = set()
        for response in responses:
            url = url_key(response.url)
            key = (url, response.captured_at)
            mime = response.content_type.partition(";")[0].strip().lower()
            if (url in listed_urls or key in inferred or response.unavailable
                    or mime not in {"text/html", "application/xhtml+xml"} or 300 <= response.status < 400):
                continue
            inferred.add(key)
            if len(catalog) < MAX_PAGES:
                catalog.append(WaczPage(len(catalog) + 1, response.url[:240], response.url, response.captured_at, True))
        self.pages = tuple(catalog)
        self.inferred_page_count = len(catalog) - len(pages)
        self.omitted_page_count = len(inferred) - self.inferred_page_count
        self.response_count = len(responses)
        self._resources = defaultdict(list)
        self._pages = {}
        page_dates = defaultdict(list)
        for page in self.pages:
            page_dates[url_key(page.url)].append(page)
        for dates in page_dates.values():
            dates.sort(key=lambda p: p.captured_at)
        for response in responses:
            url = url_key(response.url)
            self._resources[url].append(response)
            page = _closest(page_dates.get(url), response.captured_at)
            if page is not None and abs(response.captured_at - page.captured_at) <= PAGE_CAPTURE_SKEW:
                # Assign this capture to one listed timestamp so a missing visit
                # to a URL never borrows the response of another listed visit.
                key = (url, page.captured_at)
                prior = self._pages.get(key)
                if prior is None or abs(response.captured_at - page.captured_at) < abs(prior.captured_at - page.captured_at):
                    self._pages[key] = response
        for responses in self._resources.values():
            responses.sort(key=lambda response: response.captured_at)

    def lookup(self, url: str, at: datetime) -> WaczResponse | None:
        return _closest(self._resources.get(url_key(url)), at)

    def page_response(self, page: WaczPage) -> WaczResponse | None:
        return self._pages.get((url_key(page.url), page.captured_at))


def _json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise WaczError("An archive metadata object contains a repeated key.")
            result[key] = value
        return result
    try:
        value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=pairs)
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise WaczError("An archive metadata file contains invalid JSON.") from exc
    if not isinstance(value, dict):
        raise WaczError("An archive metadata entry must be a JSON object.")
    return value


def _human_text(value, limit):
    if not isinstance(value, str) or "\0" in value:
        raise WaczError("An archive title or URL is invalid.")
    value.encode("utf-8")
    return value[:limit]


def _read_pages(raw, pages):
    if len(raw) > 8 * MIB:
        raise WaczError("A page list exceeds 8 MiB.")
    for number, line in enumerate(BytesIO(raw)):
        if not line.strip():
            continue
        entry = _json(line)
        if number == 0 and entry.get("format") and not entry.get("url"):
            continue
        url = entry.get("url")
        if not url_key(url):
            raise WaczError("The page list contains an invalid HTTP or HTTPS URL.")
        url = _human_text(url, 8192)
        date = timestamp(entry.get("ts"))
        title = _human_text(entry.get("title") or url, 240)
        pages.append(WaczPage(len(pages) + 1, title, url, date))
        if len(pages) > MAX_PAGES:
            raise WaczError("An archive may list up to 200 pages.")


def _members(archive):
    entries = {}
    total = 0
    parts = archive.infolist()
    if len(parts) > 2_000:
        raise WaczError("A WACZ may contain up to 2,000 ZIP members.")
    for info in parts:
        path = info.orig_filename
        if not path or not info.filename:
            raise WaczError("The WACZ contains an empty ZIP member name.")
        clean = path[:-1] if info.is_dir() else path
        if (not clean or "\\" in clean or ":" in clean or any(part in ("", ".", "..") for part in clean.split("/"))
                or any(ord(c) < 32 for c in clean) or S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1):
            raise WaczError("The WACZ contains an invalid, encrypted or linked member.")
        if info.is_dir():
            continue
        if path in entries or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
            raise WaczError("The WACZ contains a repeated name or unsupported ZIP compression.")
        entries[path] = info
        total += info.file_size
    if total > MAX_ZIP_EXPANDED:
        raise WaczError("The WACZ exceeds 64 MiB of expanded ZIP members.")
    return entries


def _check_hash(data, declared):
    if not isinstance(declared, str):
        raise WaczError("A manifest resource is missing its hash.")
    algorithm, colon, digest = declared.lower().partition(":")
    if not colon:
        algorithm, digest = "md5", algorithm  # Frictionless Data Resource default.
    if algorithm not in {"sha256", "sha512", "sha1", "md5"}:
        raise WaczError("The manifest uses an unsupported hash algorithm.")
    if hashlib.new(algorithm, data).hexdigest() != digest:
        raise WaczError("An archive member does not match its manifest hash.")


def _package(archive):
    entries = _members(archive)
    manifest_name, digest_name = "datapackage.json", "datapackage-digest.json"
    if manifest_name not in entries or "pages/pages.jsonl" not in entries:
        raise WaczError("Choose a WACZ with a root datapackage.json and pages/pages.jsonl.")
    if any(entries[p].file_size > 2 * MIB for p in (manifest_name, digest_name) if p in entries):
        raise WaczError("The WACZ manifest exceeds 2 MiB.")
    raw_manifest = archive.read(manifest_name)
    manifest = _json(raw_manifest)
    version = manifest.get("wacz_version")
    if manifest.get("profile") != "data-package" or not isinstance(version, str) or not re.fullmatch(r"1\.\d+\.\d+", version):
        raise WaczError("Choose a single WACZ 1.x data package.")
    if digest_name in entries:
        digest = _json(archive.read(digest_name))
        if digest.get("path") != manifest_name:
            raise WaczError("The WACZ digest identifies an unexpected manifest path.")
        _check_hash(raw_manifest, digest.get("hash"))
    listed = manifest.get("resources")
    if not isinstance(listed, list) or len(listed) > 2_000:
        raise WaczError("The WACZ manifest has an invalid resource list.")
    seen, page_files, captures, budget = set(), {}, [], Budget()
    for resource in listed:
        path = resource.get("path") if isinstance(resource, dict) else None
        if not isinstance(path, str) or path not in entries or path in {manifest_name, digest_name} or path in seen:
            raise WaczError("The manifest refers to a missing, repeated or invalid archive member.")
        seen.add(path)
        if type(resource.get("bytes")) is not int or resource["bytes"] != entries[path].file_size:
            raise WaczError("An archive member does not match its declared size.")
        data = archive.read(entries[path])
        _check_hash(data, resource.get("hash"))
        if path.startswith("archive/") and path.endswith((".warc", ".warc.gz")):
            captures.extend(read_records(data, path.endswith(".gz"), budget))
        elif path.startswith("pages/") and path.endswith(".jsonl"):
            page_files[path] = data
    if seen != entries.keys() - {manifest_name, digest_name}:
        raise WaczError("The WACZ contains members missing from the manifest.")
    if budget.records == 0:
        raise WaczError("The WACZ contains no WARC records.")
    pages = []
    for path in sorted(page_files, key=lambda p: (p != "pages/pages.jsonl", p)):
        _read_pages(page_files[path], pages)
    title = manifest.get("title") or (pages[0].title if pages else "Web archive")
    return WaczArchive(_human_text(title, 240), version, pages, captures)


def read_wacz(raw: bytes) -> WaczArchive:
    if len(raw) > MAX_ARCHIVE:
        raise WaczError("A WACZ may be up to 32 MiB.")
    try:
        stream = BytesIO(raw)
        # Check the ZIP/ZIP64 footer before ZipFile allocates a ZipInfo for every entry.
        # These are the same decoded footer fields used by CPython's ZipFile.
        footer = _EndRecData(stream)
        if not footer or footer[_ECD_ENTRIES_TOTAL] > 2_000 or footer[_ECD_SIZE] > 2 * MIB:
            raise WaczError("The WACZ has an invalid or oversized ZIP member directory.")
        with ZipFile(stream) as archive:
            return _package(archive)
    except WaczError:
        raise
    except (BadZipFile, EOFError, NotImplementedError, OSError, UnicodeError, struct.error, zlib.error) as exc:
        raise WaczError("The WACZ ZIP, text or compressed WARC data is damaged.") from exc

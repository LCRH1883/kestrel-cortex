"""Network access for legislation: one GitHub API call and one streamed tarball. Nothing else.

Only used when the user clicks Download/Update. Nothing about any case is sent: the
requests name only the public repository and a commit. Each request attempted writes a
ResearchRequestLog row (provider "github"), like every other outbound request, and a line in
the server log.

The tarball (`codeload.github.com/.../tar.gz/<sha>`) is read as a stream, never held
whole in memory or written to disk. Only `eng/acts/*.xml` (and `eng/regulations/*.xml`
when asked) are read, each into memory up to MAX_MEMBER_BYTES, and handed to the
parser; every other member is skipped unread. Unsafe members (absolute paths, `..`,
links, devices) are rejected, and the stream stops past the size caps.
"""

from __future__ import annotations

import logging
import re
import tarfile
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath

log = logging.getLogger(__name__)

REPO = "justicecanada/laws-lois-xml"
COMMIT_URL = f"https://api.github.com/repos/{REPO}/commits/main"
TARBALL_URL = "https://codeload.github.com/" + REPO + "/tar.gz/{sha}"
USER_AGENT = "CaseOrganizer/1.0"
TIMEOUT_S = 60
MAX_API_BYTES = 64 * 1024
SHA_MEDIA_TYPE = "application/vnd.github.sha"  # GitHub answers with the bare 40-character sha
MAX_DOWNLOAD_BYTES = 1536 * 1024 * 1024  # compressed bytes read from the network
MAX_MEMBER_BYTES = 64 * 1024 * 1024  # one XML file (the largest Act is ~14 MB)
MAX_TOTAL_BYTES = 1024 * 1024 * 1024  # all XML files read, uncompressed
MAX_MEMBERS = 20_000  # XML files read
PREFIXES = {"act": ("eng", "acts"), "regulation": ("eng", "regulations")}
_SHA = re.compile(r"^[0-9a-f]{40}$")
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.,_\-]{0,79}$")

_urlopen = urllib.request.urlopen  # replaced in tests


class FetchError(Exception):
    pass


class UnsafeArchive(FetchError):
    pass


@dataclass
class TarStats:
    members_seen: int = 0
    read: int = 0
    bytes_read: int = 0
    rejected: list[str] = field(default_factory=list)


def _request(url: str, accept: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})


PROVIDER = "github"


def _log_row(*, url: str, step: str, user, extra: dict | None = None):
    """An unsaved ResearchRequestLog row for one GitHub request (the caller saves it, success or not)."""
    from caseorg_legal.research.models import ResearchRequestLog

    return ResearchRequestLog(
        user=user if getattr(user, "pk", None) else None, provider=PROVIDER,
        action=ResearchRequestLog.Action.FETCH, query=REPO, params={"url": url, "step": step, **(extra or {})},
        actor=ResearchRequestLog.Actor.USER,
    )


def _status_of(exc: Exception) -> int | None:
    code = getattr(exc, "code", None)
    return code if isinstance(code, int) else None


def latest_sha(*, user=None) -> str:
    """One GitHub API call: the commit sha of `main`. Logged (ResearchRequestLog and the server log)."""
    log.info("legislation: GET %s", COMMIT_URL)
    row = _log_row(url=COMMIT_URL, step="latest_commit", user=user)
    try:
        try:
            with _urlopen(_request(COMMIT_URL, SHA_MEDIA_TYPE), timeout=TIMEOUT_S) as resp:
                status = getattr(resp, "status", 200)
                row.status_code = status
                body = resp.read(MAX_API_BYTES + 1)
        except Exception as exc:  # noqa: BLE001 - any network failure is reported the same way
            row.status_code = _status_of(exc)
            log.warning("legislation: GitHub commit lookup failed: %s", exc)
            raise FetchError("Could not reach GitHub to check for the latest legislation.") from exc
        log.info("legislation: GitHub commit lookup status %s, %d bytes", status, len(body))
        if len(body) > MAX_API_BYTES:
            raise FetchError("GitHub's answer was unexpectedly large.")
        try:
            sha = body.decode("ascii").strip().lower()
        except UnicodeDecodeError as exc:
            raise FetchError("GitHub's answer could not be read.") from exc
        if not _SHA.match(sha):
            raise FetchError("GitHub returned an unexpected commit id.")
        row.ok = True
        row.result_count = 1
        row.params["commit"] = sha
        return sha
    finally:
        row.save()


class _CountingReader:
    """A read-only stream that stops past `limit` bytes."""

    def __init__(self, raw, limit: int):
        self.raw = raw
        self.limit = limit
        self.count = 0

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            n = 1024 * 1024
        chunk = self.raw.read(n)
        self.count += len(chunk)
        if self.count > self.limit:
            raise UnsafeArchive("The download is larger than expected; stopped.")
        return chunk


def member_target(name: str, kinds: set[str]) -> tuple[str, str] | None:
    """(kind, code) when `name` is an XML file we want, else None. Raises UnsafeArchive for unsafe names."""
    if not name or name.startswith("/") or "\\" in name or "\x00" in name:
        raise UnsafeArchive(f"unsafe member name {name!r}")
    parts = PurePosixPath(name).parts
    if any(p == ".." for p in parts) or (parts and re.match(r"^[A-Za-z]:", parts[0])):
        raise UnsafeArchive(f"unsafe member name {name!r}")
    # GitHub tarballs have one top-level directory: <owner>-<repo>-<sha>/
    rest = parts[1:]
    if len(rest) != 3 or not rest[2].endswith(".xml"):
        return None
    for kind in kinds:
        if rest[:2] == PREFIXES[kind]:
            code = rest[2][:-4]
            if not _CODE.match(code):
                raise UnsafeArchive(f"unexpected file name {name!r}")
            return kind, code
    return None


def iter_xml(fileobj, *, include_regulations: bool, stats: TarStats | None = None) -> Iterator[tuple[str, str, bytes]]:
    """Yield (kind, code, xml bytes) for each wanted member of a .tar.gz stream, safely."""
    stats = stats if stats is not None else TarStats()
    kinds = {"act", "regulation"} if include_regulations else {"act"}
    with tarfile.open(fileobj=fileobj, mode="r|gz") as tar:
        for member in tar:
            stats.members_seen += 1
            try:
                target = member_target(member.name, kinds)
            except UnsafeArchive as exc:
                stats.rejected.append(str(exc))
                log.warning("legislation: rejected archive member: %s", exc)
                continue
            if target is None:
                continue  # not ours (French, lookup, xslt...): never read
            if not member.isreg():
                stats.rejected.append(f"not a regular file: {member.name!r}")
                log.warning("legislation: rejected non-file member %r", member.name)
                continue
            if member.size > MAX_MEMBER_BYTES:
                stats.rejected.append(f"too large: {member.name!r}")
                log.warning("legislation: rejected oversized member %r (%d bytes)", member.name, member.size)
                continue
            if stats.read + 1 > MAX_MEMBERS or stats.bytes_read + member.size > MAX_TOTAL_BYTES:
                raise UnsafeArchive("The archive holds more legislation than expected; stopped.")
            f = tar.extractfile(member)
            if f is None:
                continue
            data = f.read(MAX_MEMBER_BYTES + 1)
            if len(data) > MAX_MEMBER_BYTES:
                stats.rejected.append(f"too large: {member.name!r}")
                continue
            stats.read += 1
            stats.bytes_read += len(data)
            yield target[0], target[1], data


def open_tarball(sha: str, *, user=None):
    """Open the streamed tarball for `sha` (a context manager yielding a size-capped reader).

    Logged: the ResearchRequestLog row is written when the request is made and updated with the
    bytes read and the outcome when the stream closes.
    """
    if not _SHA.match(sha or ""):
        raise FetchError("Unexpected commit id.")
    url = TARBALL_URL.format(sha=sha)
    log.info("legislation: GET %s", url)
    row = _log_row(url=url, step="tarball", user=user, extra={"commit": sha})
    try:
        resp = _urlopen(_request(url, "application/x-gzip"), timeout=TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        row.status_code = _status_of(exc)
        row.save()
        log.warning("legislation: tarball request failed: %s", exc)
        raise FetchError("Could not download the legislation from GitHub.") from exc
    row.status_code = getattr(resp, "status", None) or 200
    row.save()
    return _Stream(resp, row)


class _Stream:
    def __init__(self, resp, row=None):
        self.resp = resp
        self.row = row
        self.reader = _CountingReader(resp, MAX_DOWNLOAD_BYTES)

    def __enter__(self):
        return self.reader

    def __exit__(self, exc_type, exc, tb):
        try:
            self.resp.close()
        finally:
            log.info("legislation: tarball stream closed after %d bytes", self.reader.count)
            if self.row is not None:
                self.row.ok = exc_type is None
                self.row.params = {**self.row.params, "bytes": self.reader.count}
                self.row.save(update_fields=["ok", "params"])
        return False

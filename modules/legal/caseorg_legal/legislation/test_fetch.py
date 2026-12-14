"""Safe tar streaming and the GitHub calls (faked; sockets are refused)."""

import io
import socket
import tarfile
import urllib.error

import pytest

from caseorg_legal.research.models import ResearchRequestLog

from . import fetch
from .conftest import SHA1, NetworkBlocked, make_tarball


def _read(data: bytes, include_regulations=False):
    stats = fetch.TarStats()
    out = list(fetch.iter_xml(io.BytesIO(data), include_regulations=include_regulations, stats=stats))
    return out, stats


def _info(name: str, *, type_=tarfile.REGTYPE, size: int = 0, linkname: str = "") -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = type_
    info.size = size
    info.linkname = linkname
    return info


def test_only_english_acts_unless_regulations_asked():
    data = make_tarball({"eng/acts/A-1.xml": b"<a/>", "eng/regulations/SOR-1.xml": b"<r/>",
                         "fra/lois/A-1.xml": b"<f/>", "eng/acts/notes.txt": b"x", "eng/acts/sub/B.xml": b"<b/>",
                         "lookup/lookup.xml": b"<l/>"})
    out, stats = _read(data)
    assert out == [("act", "A-1", b"<a/>")]
    out, _ = _read(data, include_regulations=True)
    assert sorted((k, c) for k, c, _ in out) == [("act", "A-1"), ("regulation", "SOR-1")]
    assert stats.rejected == []


@pytest.mark.parametrize("name", [
    "/abs/eng/acts/A.xml", "top/../eng/acts/A.xml", "top/eng/acts/../../../etc/A.xml", "top/eng/acts/a\\b.xml",
])
def test_unsafe_names_are_rejected(name):
    with pytest.raises(fetch.UnsafeArchive):
        fetch.member_target(name, {"act"})


def test_links_and_odd_names_are_rejected_not_read():
    top = "justicecanada-laws-lois-xml-1"
    extra = [
        _info(f"{top}/eng/acts/L.xml", type_=tarfile.SYMTYPE, linkname="/etc/passwd"),
        _info(f"{top}/eng/acts/H.xml", type_=tarfile.LNKTYPE, linkname=f"{top}/eng/acts/A.xml"),
        _info(f"{top}/../eng/acts/E.xml", size=3),
        _info(f"{top}/eng/acts/bad name;.xml", size=3),
    ]
    data = make_tarball({"eng/acts/A.xml": b"<a/>"}, top=top, extra=extra)
    out, stats = _read(data)
    assert [c for _, c, _ in out] == ["A"]
    assert len(stats.rejected) == 4
    assert any("not a regular file" in r and "L.xml" in r for r in stats.rejected)
    assert any("unsafe member name" in r for r in stats.rejected)


def test_size_caps(monkeypatch):
    data = make_tarball({"eng/acts/A.xml": b"<a/>", "eng/acts/Big.xml": b"x" * 200})
    monkeypatch.setattr(fetch, "MAX_MEMBER_BYTES", 100)
    out, stats = _read(data)
    assert [c for _, c, _ in out] == ["A"] and "too large" in stats.rejected[0]
    monkeypatch.setattr(fetch, "MAX_MEMBER_BYTES", 1000)
    monkeypatch.setattr(fetch, "MAX_TOTAL_BYTES", 100)
    with pytest.raises(fetch.UnsafeArchive):
        _read(data)
    monkeypatch.setattr(fetch, "MAX_TOTAL_BYTES", 10_000)
    monkeypatch.setattr(fetch, "MAX_MEMBERS", 1)
    with pytest.raises(fetch.UnsafeArchive):
        _read(data)


def test_download_cap_stops_the_stream():
    reader = fetch._CountingReader(io.BytesIO(b"x" * 50), 20)
    with pytest.raises(fetch.UnsafeArchive):
        while reader.read(8):
            pass


def test_latest_sha_and_tarball_requests(db, github):
    assert fetch.latest_sha() == SHA1
    with fetch.open_tarball(SHA1) as stream:
        out = list(fetch.iter_xml(stream, include_regulations=False))
    assert sorted(c for _, c, _ in out) == ["A-1.3", "C-46", "F-12"]
    tarball = f"https://codeload.github.com/justicecanada/laws-lois-xml/tar.gz/{SHA1}"
    assert github.urls == [fetch.COMMIT_URL, tarball]
    with pytest.raises(fetch.FetchError):
        fetch.open_tarball("main; rm -rf /")
    # Both requests are in the research request log, like every other outbound request; the refused
    # sha never left, so it has no row.
    rows = list(ResearchRequestLog.objects.order_by("id"))
    assert [(r.provider, r.action, r.query, r.ok, r.status_code, r.params["url"], r.params["step"]) for r in rows] == [
        ("github", "fetch", fetch.REPO, True, 200, fetch.COMMIT_URL, "latest_commit"),
        ("github", "fetch", fetch.REPO, True, 200, tarball, "tarball"),
    ]
    assert rows[0].params["commit"] == SHA1 and rows[1].params["commit"] == SHA1
    assert rows[1].params["bytes"] > 0 and all(r.actor == "user" and r.proceeding is None for r in rows)


def test_github_errors_are_reported(db, github):
    github.error = urllib.error.URLError("offline")
    with pytest.raises(fetch.FetchError, match="Could not reach GitHub"):
        fetch.latest_sha()
    github.error = urllib.error.HTTPError(fetch.COMMIT_URL, 503, "busy", {}, io.BytesIO(b""))
    with pytest.raises(fetch.FetchError, match="Could not reach GitHub"):
        fetch.latest_sha()
    github.error = None
    github.sha = "not-a-sha"
    with pytest.raises(fetch.FetchError, match="unexpected commit id"):
        fetch.latest_sha()
    github.error = OSError("offline")
    with pytest.raises(fetch.FetchError, match="Could not download"):
        fetch.open_tarball(SHA1)
    rows = list(ResearchRequestLog.objects.order_by("id"))
    assert [(r.provider, r.ok, r.status_code, r.params["step"]) for r in rows] == [
        ("github", False, None, "latest_commit"), ("github", False, 503, "latest_commit"),
        ("github", False, 200, "latest_commit"), ("github", False, None, "tarball")]


def test_stream_failure_marks_the_log_row(db, github, monkeypatch):
    monkeypatch.setattr(fetch, "MAX_DOWNLOAD_BYTES", 10)
    with pytest.raises(fetch.UnsafeArchive):
        with fetch.open_tarball(SHA1) as stream:
            list(fetch.iter_xml(stream, include_regulations=False))
    row = ResearchRequestLog.objects.get()
    assert row.provider == "github" and row.ok is False and row.params["step"] == "tarball"


def test_sockets_are_blocked(db):
    with pytest.raises(NetworkBlocked):
        socket.create_connection(("api.github.com", 443))
    with pytest.raises(fetch.FetchError):
        fetch.latest_sha()  # the real opener is replaced by one that refuses
    assert ResearchRequestLog.objects.get().ok is False

"""Legislation test helpers: no real network, a fake GitHub serving a small in-memory tarball, and a fake
for the provincial sites (Ontario e-Laws, BC Laws) and A2AJ."""

from __future__ import annotations

import io
import json
import socket
import tarfile
import urllib.error
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from caseorg_legal.research import a2aj

from . import fetch, provincial

FIXTURES = Path(__file__).parent / "fixtures"
SHA1 = "1" * 40
SHA2 = "2" * 40
TOP = "justicecanada-laws-lois-xml-1111111"


class NetworkBlocked(AssertionError):
    pass


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def default_members() -> dict[str, bytes]:
    return {
        "eng/acts/A-1.3.xml": fixture_bytes("A-1.3.xml"),
        "eng/acts/C-46.xml": fixture_bytes("C-46.xml"),
        "eng/acts/F-12.xml": fixture_bytes("F-12.xml"),
        "eng/regulations/C.R.C.,_c._1015.xml": fixture_bytes("C.R.C.,_c._1015.xml"),
        "fra/lois/C-46.xml": b"<Statute>pas lu</Statute>",
        "lookup/lookup.xml": b"<Lookup/>",
        "README.md": b"readme",
    }


def make_tarball(members: dict[str, bytes], *, top: str = TOP, extra: list[tarfile.TarInfo] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        d = tarfile.TarInfo(top)
        d.type = tarfile.DIRTYPE
        tar.addfile(d)
        for name, data in members.items():
            info = tarfile.TarInfo(f"{top}/{name}" if top else name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info in extra or []:
            tar.addfile(info, io.BytesIO(b"x" * info.size) if info.isreg() else None)
    return buf.getvalue()


class FakeResponse(io.BytesIO):
    status = 200


class FakeGitHub:
    """Stands in for urllib's opener: the commit API and codeload tarballs. Records every URL."""

    def __init__(self):
        self.sha = SHA1
        self.members = default_members()
        self.urls: list[str] = []
        self.error: Exception | None = None

    def __call__(self, req, timeout=None):
        assert timeout == fetch.TIMEOUT_S
        url = req.full_url
        self.urls.append(url)
        assert req.get_header("User-agent") == fetch.USER_AGENT
        if self.error is not None:
            raise self.error
        if url == fetch.COMMIT_URL:
            assert req.get_header("Accept") == fetch.SHA_MEDIA_TYPE
            return FakeResponse(self.sha.encode())
        if url == fetch.TARBALL_URL.format(sha=self.sha):
            return FakeResponse(make_tarball(self.members))
        raise AssertionError(f"unexpected URL {url}")


def _database_hosts() -> set[str]:
    from django.conf import settings

    return {str(db.get("HOST") or "") for db in settings.DATABASES.values()} - {""}


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Refuse every connection except to the test database.

    A test that opens a fresh database connection (``transaction=True`` tests, migration tests) must still
    reach the database host; whether a connection is already open depends on test order.
    """
    def refuse(*args, **kwargs):
        raise NetworkBlocked("A test tried to open a real network connection.")

    db_hosts = _database_hosts()
    db_addrs: set[str] = set()
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def getaddrinfo(host, *args, **kwargs):
        if host not in db_hosts:
            refuse()
        infos = real_getaddrinfo(host, *args, **kwargs)
        db_addrs.update(str(info[4][0]) for info in infos)
        return infos

    def allowed(address) -> bool:
        # A str address is a Unix socket (a local database); anything else is (host, port, ...).
        return isinstance(address, str) or address[0] in db_hosts or address[0] in db_addrs

    def connect(self, address):
        if not allowed(address):
            refuse()
        return real_connect(self, address)

    def connect_ex(self, address):
        if not allowed(address):
            refuse()
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(fetch, "_urlopen", lambda *a, **k: refuse())
    monkeypatch.setattr(provincial, "_urlopen", lambda *a, **k: refuse())
    monkeypatch.setattr(a2aj, "_urlopen", lambda *a, **k: refuse())


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(fetch, "_urlopen", fake)
    return fake


def http_error(url: str, code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "error", {}, io.BytesIO(b""))


class FakeProvinces:
    """Stands in for urllib's opener in legislation.provincial and research.a2aj. Records every URL.

    `routes` maps a full URL (Ontario, BC Laws) or an A2AJ path ("/fetch", "/search") to bytes, a JSON-able
    object, or an exception to raise. A2AJ /fetch answers by citation from `a2aj_laws`.
    """

    def __init__(self):
        self.urls: list[str] = []
        self.routes: dict[str, object] = {
            provincial.ONTARIO_DOC_URL.format(folder="statute", ref="02l24"): fixture_bytes("on_statute_02l24.json"),
            provincial.ONTARIO_DOC_URL.format(folder="regulation", ref="900194"):
                fixture_bytes("on_regulation_900194.json"),
            provincial.ONTARIO_SITEMAP_URL.format(folder="statute"): fixture_bytes("on_sitemap_statute.xml"),
            provincial.ONTARIO_SITEMAP_URL.format(folder="regulation"): fixture_bytes("on_sitemap_regulation.xml"),
            provincial.BCLAWS_DOC_URL.format(ref="12013_01"): fixture_bytes("bc_12013_01.xml"),
        }
        bc = json.loads(fixture_bytes("a2aj_law_sbc_2012_c13.json"))["results"][0]
        ab = {
            "citation_en": "RSA 2000, c L-12", "dataset": "LEGISLATION-AB", "name_en": "Limitations Act",
            "source_url_en": "https://kings-printer.alberta.ca/1266.cfm?page=L12.cfm&leg_type=Acts",
            "upstream_license": "Users are responsible for complying with reproduction restrictions.",
            "unofficial_text_en": "# Limitations Act\n\nRSA 2000, c L-12\n\n### Definitions\n\n1 In this Act,\n\n"
                                  "(a) \"claimant\" means the person who seeks a remedial order;\n\n"
                                  "### Limitation periods\n\n3(1) Subject to section 11, if a claimant does not "
                                  "seek a remedial order within 2 years, the defendant is entitled to immunity.\n\n"
                                  "(2) The limitation period runs from the date of discovery.",
        }
        self.a2aj_laws = {bc["citation_en"]: bc, ab["citation_en"]: ab}
        self.search_results = [{
            "citation_en": "SBC 2012, c 13", "dataset": "LEGISLATION-BC", "name_en": "Limitation Act",
            "source_url_en": "https://www.bclaws.gov.bc.ca/civix/document/id/complete/statreg/12013_01/xml",
        }, {
            "citation_en": "RSA 2000, c L-12", "dataset": "LEGISLATION-AB", "name_en": "Limitations Act",
            "source_url_en": "https://kings-printer.alberta.ca/1266.cfm?page=L12.cfm&leg_type=Acts",
        }]

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.urls.append(url)
        assert req.get_header("User-agent") == provincial.USER_AGENT
        parts = urlsplit(url)
        if parts.netloc == "api.a2aj.ca":
            key = parts.path
            body = self.routes.get(key)
            if body is None and key == "/fetch":
                citation = parse_qs(parts.query)["citation"][0]
                raw = self.a2aj_laws.get(citation)
                if raw is None:
                    raise http_error(url, 404)
                body = {"results": [raw]}
            elif body is None and key == "/search":
                dataset = parse_qs(parts.query).get("dataset", [""])[0]
                body = {"results": [r for r in self.search_results if r["dataset"] == dataset]}
        else:
            assert timeout == provincial.TIMEOUT_S
            body = self.routes.get(url)
            if body is None:
                raise http_error(url, 404)
        if isinstance(body, Exception):
            raise body
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        return FakeResponse(body)

    def count(self, needle: str) -> int:
        return sum(1 for u in self.urls if needle in u)


@pytest.fixture
def provinces(monkeypatch):
    fake = FakeProvinces()
    monkeypatch.setattr(provincial, "_urlopen", fake)
    monkeypatch.setattr(a2aj, "_urlopen", fake)
    sleeps: list[float] = []
    monkeypatch.setattr(provincial, "_sleep", sleeps.append)
    fake.sleeps = sleeps
    return fake

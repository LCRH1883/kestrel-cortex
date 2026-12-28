"""Fetch only a user-selected public HTML page. No cookies, proxy, redirects or subresources."""
from http.client import HTTPSConnection
from ipaddress import ip_address
import re
import socket
from time import monotonic
from urllib.parse import urlsplit


def address(url):
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.netloc.lower() != host or "." not in host or
            not re.fullmatch(r"[a-z0-9.-]+", host) or parts.query or parts.fragment or
            not url.isascii() or "\\" in url or any(ord(ch) <= 32 for ch in url)):
        raise ValueError("Choose a public HTTPS page without a port, query, fragment or credentials.")
    return host, parts.path or "/"


class PublicPage(HTTPSConnection):
    def connect(self):
        # Resolve once, then connect directly to an approved numeric address with the original TLS name.
        hosts = socket.getaddrinfo(self.host, 443, socket.AF_INET, socket.SOCK_STREAM)
        if not hosts or any(not ip_address(row[4][0]).is_global or ip_address(row[4][0]).is_multicast for row in hosts):
            raise ValueError("A public IPv4 address is required.")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(self.timeout)
            sock.connect(hosts[0][4])
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def fetch(url):
    host, path = address(url)
    conn = PublicPage(host, timeout=8)
    end = monotonic() + 20
    try:
        conn.request("GET", path, headers={"User-Agent": "Kestrel-OSINT-Page-Watch/1", "Accept": "text/html"})
        with conn.getresponse() as response:
            if (response.status != 200 or response.headers.get_content_type() != "text/html"
                    or response.getheader("Content-Encoding", "identity") != "identity"):
                raise ValueError("Expected an uncompressed public HTML page.")
            data = bytearray()
            while block := response.read1(65536):
                data.extend(block)
                if len(data) > 2 * 1024 * 1024 or monotonic() > end:
                    raise ValueError("Page exceeds limits.")
            if not data or response.length or b"\0" in data:
                raise ValueError("Incomplete page.")
            data.decode("utf-8")
            return bytes(data)
    finally:
        conn.close()

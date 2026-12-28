"""Render one WACZ capture as static HTML. Every lookup is inside the preserved archive."""

import base64
import binascii
from html import escape
from html.parser import HTMLParser
import re
from urllib.parse import urldefrag, urljoin, urlsplit

import nh3

from .browser_replay import OMIT_CONTENT, STRUCTURE
from .read_original import PAGE_LIMIT, text_reading
from .wacz_media import MAX_IMAGE, MAX_MARKUP, decode_text, image_data, media_type
from .wacz_styles import declarations, referenced_urls, stylesheet


HTML = {"text/html", "application/xhtml+xml"}
TEXT = {"text/plain", "application/json", "text/csv"}
REDIRECTS = {301, 302, 303, 307, 308}
STYLES_LIMIT = 128_000
MAX_REFS = 256
MAX_NODES = 25_000
OMITTED_STYLES = "Complex styles, fonts and CSS images are omitted from this static replay."
ATTRIBUTES = {"*": {"id", "class", "style"}, "td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan"},
              "img": {"src", "alt", "width", "height"}}
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"


def web_url(base, value):
    if not value or len(value) > 4096 or value.startswith("#"):
        return ""
    try:
        url = urldefrag(urljoin(base, value.strip()))[0]
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.hostname and parts.username is None:
            return url
    except ValueError:
        pass
    return ""


def resolve(archive, response, url, at):
    """Follow only recorded HTTP redirects; a missing hop is reported at its own URL."""
    seen = set()
    while response and response.status in REDIRECTS and not response.unavailable:
        target = web_url(response.url, response.location)
        if not target or target in seen or len(seen) >= 8:
            return None, url, "The captured redirect could not be followed."
        seen.add(target)
        url = target
        response = archive.lookup(target, at)
    return response, url, ""


def selected_response(archive, page):
    return resolve(archive, archive.page_response(page), page.url, page.captured_at)


def read_wacz_page_text(archive, page):
    """Return a bounded citation surface and whether its capture was unavailable or truncated."""
    response, _, _ = selected_response(archive, page)
    if not response or response.unavailable:
        return "", True
    mime = media_type(response)
    if mime not in HTML | TEXT:
        return "", True
    text = decode_text(response)
    if mime in HTML:
        text = nh3.clean(text, tags=STRUCTURE, attributes={}, clean_content_tags=OMIT_CONTENT, link_rel=None)
    status, sections = text_reading(text, ".html" if mime in HTML else ".txt")
    text = sections[0][:PAGE_LIMIT] if sections else ""
    return text, len(response.body) > MAX_MARKUP or len(sections) > 1 or status == "partial"


def html_attributes(values):
    return "".join(f' {key}="{escape(value, quote=True)}"' for key, value in values.items())


class Replay(HTMLParser):
    def __init__(self, archive, page, base, at):
        super().__init__(convert_charrefs=True)
        self.archive, self.page, self.base, self.at = archive, page, base, at
        self.parts = []
        self.response_at = None
        self.body_attributes = {}
        self.html_attributes = {}
        self.styles = []
        self.links = {}
        self.missing = {}
        self.notes = {}
        self.resource_cache = {}
        self.references_complete = True
        self.image_budget = 4 * 1024 * 1024
        self.image_cache = {}
        self.pixel_budget = 16_000_000
        self.style_budget = STYLES_LIMIT
        self.seen_base = False
        self.in_head = False
        self.skip = ""
        self.style_text = None
        self.nodes = 0
        self.page_targets = {}
        for candidate in archive.pages:
            url = web_url(base, candidate.url)
            old = self.page_targets.get(url)
            if old is None or abs(candidate.captured_at - at) < abs(old.captured_at - at):
                self.page_targets[url] = candidate

    def note(self, text):
        self.notes[text] = None

    def lookup_resource(self, url):
        return resolve(self.archive, self.archive.lookup(url, self.at), url, self.at)

    def resource(self, base, value):
        url = web_url(base, value)
        if not url:
            return None
        if url not in self.resource_cache:
            if len(self.resource_cache) >= MAX_REFS:
                self.references_complete = False
                self.note("Only the first 256 distinct resource addresses were checked.")
                return None
            response, final, reason = self.lookup_resource(url)
            if reason:
                self.note(reason)
            elif not response:
                self.missing[final] = None
            elif response.status >= 400:
                self.note(f"The captured resource returned HTTP {response.status} at {final}")
            elif response.unavailable:
                self.note(f"A captured resource could not be decoded: {final}")
            elif abs((response.captured_at - self.at).total_seconds()) > 300:
                self.note("Some resources come from captures more than five minutes from the page response.")
            self.resource_cache[url] = response if response and not response.unavailable and 200 <= response.status < 300 else None
        return self.resource_cache[url]

    def css(self, source, base, inline=False):
        if len(source) > self.style_budget:
            self.references_complete = False
            self.note("Styles exceed the replay size limit.")
            return ""
        self.style_budget -= len(source)
        for value in referenced_urls(source):
            self.resource(base, value)
        clean, dropped = declarations(source) if inline else stylesheet(source)
        if dropped:
            self.note(OMITTED_STYLES)
        return clean

    def keep_attributes(self, attrs):
        values = {}
        for key in ("id", "class"):
            value = attrs.get(key, "")
            if value and len(value) <= 512 and re.fullmatch(r"[\w -]+", value):
                values[key] = value
        if attrs.get("style"):
            clean = self.css(attrs["style"], self.base, inline=True)
            if clean:
                values["style"] = clean
        return values

    def image(self, value, attrs):
        alt = attrs.get("alt", "")[:1000]
        raw = b""
        mime = ""
        if value.startswith("data:"):
            header, _, body = value.partition(",")
            if header.endswith(";base64") and len(body) <= (MAX_IMAGE + 2) // 3 * 4:
                mime = header[5:-7].lower()
                try:
                    raw = base64.b64decode(body, validate=True)
                except (ValueError, binascii.Error):
                    pass
        else:
            response = self.resource(self.base, value)
            if response:
                raw, mime = response.body, media_type(response)
        cache_key = value if value.startswith("data:") else web_url(self.base, value)
        if raw and len(raw) <= self.image_budget and cache_key not in self.image_cache and len(self.image_cache) < 64:
            data, charged_pixels = image_data(raw, mime, self.pixel_budget)
            self.pixel_budget -= charged_pixels
            self.image_cache[cache_key] = data
        data = self.image_cache.get(cache_key) if len(raw) <= self.image_budget else None
        if not data:
            if raw or value.startswith("data:"):
                self.note("An image was omitted because its format, dimensions or size exceed static replay support.")
            self.parts.append("<span>[" + escape(alt or "Image unavailable") + "]</span>")
            return
        self.image_budget -= len(raw)
        values = {**self.keep_attributes(attrs), "src": data, "alt": alt}
        for key in ("width", "height"):
            if re.fullmatch(r"[1-9]\d{0,3}", attrs.get(key, "")):
                values[key] = attrs[key]
        self.parts.append("<img" + html_attributes(values) + ">")

    def handle_starttag(self, tag, attributes):
        self.nodes += 1
        if self.nodes > MAX_NODES:
            self.references_complete = False
            self.note("Only the first 25,000 elements are shown.")
            return
        if self.skip or self.style_text is not None:
            return
        attrs = {key: value or "" for key, value in attributes}
        if tag == "base" and not self.seen_base and attrs.get("href"):
            self.base = web_url(self.base, attrs["href"]) or self.base
            self.seen_base = True
        elif tag == "html":
            self.html_attributes = self.keep_attributes(attrs)
        elif tag == "head":
            self.in_head = True
        elif tag == "body":
            self.in_head = False
            self.body_attributes = self.keep_attributes(attrs)
        elif tag == "style":
            self.style_text = []
        elif tag == "link" and "stylesheet" in attrs.get("rel", "").lower().split():
            response = self.resource(self.base, attrs.get("href"))
            if response and media_type(response) == "text/css" and attrs.get("media", "").lower() in {"", "all", "screen"}:
                if len(response.body) > STYLES_LIMIT:
                    self.references_complete = False
                    self.note("Styles exceed the replay size limit.")
                else:
                    self.styles.append(self.css(decode_text(response, STYLES_LIMIT), response.url))
            elif response:
                self.note(OMITTED_STYLES)
            else:
                self.references_complete = False
        elif tag in {"script", "iframe", "object", "video", "audio", "embed", "source", "track", "frame", "canvas"}:
            self.resource(self.base, attrs.get("data" if tag == "object" else "src"))
            if tag == "video" and attrs.get("poster"):
                self.resource(self.base, attrs["poster"])
            self.note("Scripts and interactive or embedded media are omitted from static replay.")
            if tag in {"script", "iframe", "object", "canvas"}:
                self.skip = tag
        elif tag in {"svg", "math", "textarea", "select", "button", "template", "title"}:
            self.skip = tag
            if tag not in {"template", "title"}:
                self.note("Some embedded graphics or form controls are omitted from static replay.")
        elif not self.in_head:
            self.visible_tag(tag, attrs)

    def visible_tag(self, tag, attrs):
        if tag == "img":
            src = attrs.get("src", "").strip()
            if not src and attrs.get("srcset"):
                src = attrs["srcset"].split(",")[0].strip().split(" ")[0]
            self.image(src, attrs)
        elif tag == "a":
            url = web_url(self.base, attrs.get("href"))
            target = self.page_targets.get(url)
            if target and target.number != self.page.number:
                self.links[target.number] = {"page": target.number, "url": target.url, "title": target.title or target.url}
            self.parts.append("<a" + html_attributes(self.keep_attributes(attrs)) + ">")
        elif tag in STRUCTURE:
            values = self.keep_attributes(attrs)
            if tag in {"th", "td"}:
                for key in ("colspan", "rowspan"):
                    if re.fullmatch(r"[1-9]\d?", attrs.get(key, "")):
                        values[key] = attrs[key]
            self.parts.append("<" + tag + html_attributes(values) + ">")
        elif tag in {"input", "form"}:
            self.note("Form controls are inactive in static replay.")

    def handle_endtag(self, tag):
        if self.nodes > MAX_NODES:
            return
        if self.skip:
            if tag == self.skip:
                self.skip = ""
            return
        if self.style_text is not None:
            if tag == "style":
                self.styles.append(self.css("".join(self.style_text), self.base))
                self.style_text = None
            return
        if tag == "head":
            self.in_head = False
        elif not self.in_head and tag in (STRUCTURE | {"a"}) - {"br", "hr"}:
            self.parts.append("</" + tag + ">")

    def handle_data(self, data):
        if self.skip or self.nodes > MAX_NODES:
            return
        if self.style_text is not None:
            self.style_text.append(data)
        elif not self.in_head:
            self.parts.append(escape(data, quote=False))

    def result(self, unavailable=False):
        # A second HTML5 parser enforces the final element/attribute allowlist even for malformed captures.
        body = nh3.clean("".join(self.parts), tags=STRUCTURE | {"img", "a"}, attributes=ATTRIBUTES,
                         url_schemes={"data"}, link_rel=None)
        styles = "".join(self.styles) + "img{max-width:100%}pre{white-space:pre-wrap}"
        document = (f'<!doctype html><html{html_attributes(self.html_attributes)}><head><meta charset="utf-8">'
                    f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
                    f'<title>{escape(self.page.title)}</title><style>{styles}</style></head><body{html_attributes(self.body_attributes)}>{body}</body></html>')
        return {"html": document, "response_at": self.response_at, "links": list(self.links.values()), "missing": list(self.missing),
                "limitations": list(self.notes),
                "status": "unavailable" if unavailable else "partial" if self.missing or self.notes else "available"}


def render_wacz_page(archive, page):
    response, url, reason = selected_response(archive, page)
    replay = Replay(archive, page, response.url if response else page.url,
                    response.captured_at if response else page.captured_at)
    if response and response.captured_at != page.captured_at:
        replay.response_at = response.captured_at.isoformat()
    if not response or response.unavailable:
        if not response and not reason:
            replay.missing[url] = None
        replay.note(reason or (response.unavailable if response else "The archive has no response for this page capture."))
        return replay.result(unavailable=True)
    mime = media_type(response)
    if response.status >= 400:
        replay.note(f"The archived server returned HTTP {response.status}.")
    if mime not in HTML | TEXT and not mime.startswith("image/"):
        replay.note("This page's captured media type is unsupported for static replay.")
        return replay.result(unavailable=True)
    if mime.startswith("image/"):
        # Keep the exact selected capture rather than looking up another edition of its image.
        replay.resource_cache[web_url(page.url, response.url)] = response
        replay.image(response.url, {"alt": page.title})
        return replay.result(unavailable=not replay.parts[0].startswith("<img"))
    if len(response.body) > MAX_MARKUP:
        replay.note("Only the first 1,000,000 bytes of this page are shown.")
    source = decode_text(response)
    if mime in HTML:
        try:
            replay.feed(source)
            replay.close()
        except (ValueError, AssertionError, RecursionError):
            replay.note("The page contains markup that could only be replayed in part.")
    else:
        replay.parts.append("<pre>" + escape(source) + "</pre>")
    return replay.result()

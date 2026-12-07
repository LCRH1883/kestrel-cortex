"""HTML reading: original bytes kept as they are; reading blocks and a sanitized preview.

Blocks: headings, paragraphs, list items, table cells, preformatted text and
quotes in document order, extracted with lxml. Each block has a stable key
(its lxml element path, plus "#N" for the Nth loose text run inside a
container) and code-point offsets into its own text. Hidden elements
(`hidden`, `display:none`) are left out of the text.

Preview: an lxml pre-pass removes everything that could load or run anything
(scripts, styles' url()/@import/@font-face, forms, frames, objects, media,
SVG/MathML, external images, link targets, event handlers, <base>, <meta>)
and leaves a visible "[external resource omitted]" marker where content was.
nh3 then whitelists what is left. Nothing is ever fetched. The preview is
served with a CSP that blocks all network loads and rendered in an
`<iframe sandbox="">`, so even a sanitizer miss cannot run or load anything.
"""

import codecs
import hashlib
import re
from dataclasses import dataclass, field

import lxml.html
import nh3
from django.utils.html import escape
from lxml import etree

from . import pdf
from .models import Rendition
from .pdf import DerivedFile, Extracted, SectionText, StepFailed

PIPELINE = "html-v1"
MAX_BLOCK_KEY = 200
MAX_DATA_IMAGE = 2 * 1024 * 1024
PREVIEW_CSP = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"

# ------------------------------------------------------------------ decoding

META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_\-:.]+)""", re.I)
XML_DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)
# WHATWG encoding labels that Python spells differently or treats more narrowly.
WHATWG = {"euc-kr": "cp949", "ks_c_5601-1987": "cp949", "iso-8859-1": "cp1252", "latin1": "cp1252",
          "ascii": "cp1252", "us-ascii": "cp1252", "windows-874": "cp874", "x-user-defined": "cp1252"}


def decode(raw: bytes) -> tuple[str, dict]:
    """Decode like a browser would, without guessing wildly. Returns (text, facts)."""
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if raw.startswith(bom):
            return raw.decode(enc, errors="replace"), {"encoding": enc, "encoding_source": "bom"}
    m = META_CHARSET.search(raw[:4096])
    if m:
        label = m.group(1).decode("ascii", "ignore").lower()
        enc = WHATWG.get(label, label)
        try:
            codecs.lookup(enc)
        except LookupError:
            enc = None
        if enc:
            text = raw.decode(enc, errors="replace")
            return text, {"encoding": enc, "encoding_source": "meta", "declared": label,
                          "replacement_chars": text.count("�")}
    try:
        return raw.decode("utf-8"), {"encoding": "utf-8", "encoding_source": "default"}
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), {"encoding": "cp1252", "encoding_source": "fallback"}


def parse(text: str):
    text = XML_DECL.sub("", text, count=1)
    parser = lxml.html.HTMLParser(remove_comments=True, remove_pis=True, no_network=True)
    try:
        return lxml.html.document_fromstring(text or "<html></html>", parser=parser)
    except (etree.ParserError, ValueError) as exc:
        raise StepFailed("parse", f"HTML could not be parsed ({type(exc).__name__})") from exc


# ------------------------------------------------------------------ blocks

BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dialog", "div",
    "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hgroup", "hr", "legend", "li", "main", "menu", "nav", "ol", "p", "pre", "section", "summary",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
}
SKIP_TAGS = {
    "script", "style", "template", "noscript", "head", "title", "meta", "link", "base", "iframe", "frame",
    "frameset", "object", "embed", "applet", "svg", "math", "select", "textarea", "button", "input", "option",
    "datalist", "audio", "video", "canvas", "map", "area", "portal",
}
TYPE_OF = {
    **{f"h{i}": "heading" for i in range(1, 7)},
    "li": "list_item", "td": "table_cell", "th": "table_cell", "pre": "preformatted", "blockquote": "quote",
    "caption": "caption", "figcaption": "caption", "dt": "term", "dd": "definition",
}
WS = re.compile(r"[ \t\r\n\f\v]+")
BR = "\x00"


def _tag(el) -> str:
    return el.tag.lower() if isinstance(el.tag, str) else ""


def _hidden(el) -> bool:
    if el.get("hidden") is not None:
        return True
    style = (el.get("style") or "").replace(" ", "").lower()
    return "display:none" in style or "visibility:hidden" in style


def _clean(text: str, pre: bool) -> str:
    if pre:
        return text.replace(BR, "\n").strip("\n")
    text = WS.sub(" ", text)
    return "\n".join(part.strip() for part in text.split(BR)).strip()


@dataclass
class _Walker:
    root: object
    sections: list[SectionText] = field(default_factory=list)
    headings: list[tuple[int, str]] = field(default_factory=list)
    keys: set = field(default_factory=set)

    def key_for(self, el, n: int) -> str:
        path = self.root.getroottree().getpath(el)
        key = path if n == 0 else f"{path}#{n}"
        if len(key) > MAX_BLOCK_KEY:
            key = "h:" + hashlib.sha256(key.encode()).hexdigest()[:40]
        return key

    def emit(self, container, n: int, text: str):
        tag = _tag(container)
        pre = tag == "pre" or container.getparent() is not None and _tag(container.getparent()) == "pre"
        text = _clean(text, pre)
        if not text:
            return
        kind = TYPE_OF.get(tag, "paragraph")
        key = self.key_for(container, n)
        while key in self.keys:  # defensive: never two blocks with one key
            n += 1
            key = self.key_for(container, n)
        self.keys.add(key)
        path = [t for _, t in self.headings]
        if kind == "heading":
            level = int(tag[1])
            self.headings[:] = [h for h in self.headings if h[0] < level]
            path = [t for _, t in self.headings]
            self.headings.append((level, text[:200]))
        self.sections.append(SectionText(key=key, type=kind, text=text, heading_path=path))

    def inline(self, el, out: list[str]):
        """Text of an inline element (and any inline descendants)."""
        tag = _tag(el)
        if not tag or tag in SKIP_TAGS or _hidden(el):
            pass
        elif tag == "br":
            out.append(BR)
        elif tag == "img":
            pass
        elif tag in BLOCK_TAGS:
            # A block inside an inline element: treat as a boundary.
            out.append(BR)
            for piece in self._text_of(el):
                out.append(piece)
            out.append(BR)
        else:
            self.inline_children(el, out)

    def _text_of(self, el) -> list[str]:
        out: list[str] = []
        self.inline_children(el, out)
        return out

    def inline_children(self, el, out):
        if el.text:
            out.append(el.text)
        for child in el:
            self.inline(child, out)
            if child.tail:
                out.append(child.tail)

    def block(self, el):
        if _tag(el) in SKIP_TAGS or _hidden(el):
            return
        buf: list[str] = [el.text or ""]
        runs = 0

        def flush():
            nonlocal buf, runs
            text = "".join(buf)
            if text.replace(BR, "").strip():
                self.emit(el, runs, text)
                runs += 1
            buf = []

        for child in el:
            if not isinstance(child.tag, str):  # comments, PIs
                buf.append(child.tail or "")
                continue
            if _tag(child) in BLOCK_TAGS:
                flush()
                self.block(child)
            else:
                self.inline(child, buf)
            buf.append(child.tail or "")
        flush()


def blocks_of(doc) -> list[SectionText]:
    body = doc.find("body")
    walker = _Walker(root=doc)
    walker.block(body if body is not None else doc)
    return walker.sections


# ------------------------------------------------------------------ sanitizer

ALLOWED_TAGS = (set(nh3.ALLOWED_TAGS) - {"area", "map"}) | {
    "span", "div", "section", "article", "main", "header", "footer", "nav", "aside", "figure", "figcaption",
    "font", "center", "tbody", "thead", "tfoot", "caption", "col", "colgroup", "address",
}
GENERIC_ATTRS = {"style", "title", "lang", "dir", "class", "id", "hidden", "align", "valign", "width", "height",
                 "bgcolor", "color", "colspan", "rowspan", "border", "cellpadding", "cellspacing"}
ALLOWED_ATTRS = {
    "*": GENERIC_ATTRS,
    "img": {"src", "alt"},
    "a": {"href", "name"},
    "ol": {"start", "type", "reversed"},
    "font": {"face", "size"},
}
DATA_IMAGE = re.compile(r"^data:image/(png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=\s]+$", re.I)
CSS_DANGER = re.compile(r"url\s*\(|image-set\s*\(|expression\s*\(|@import|behavior\s*:|-moz-binding|\\|javascript:",
                        re.I)
OMIT_CLASS = "co-omitted"
BASE_CSS = (
    f"body{{font:15px/1.5 Georgia,'Noto Serif','Noto Serif KR',serif;margin:16px;color:#1f2933;}}"
    f".{OMIT_CLASS}{{display:inline-block;font:12px/1.4 system-ui,sans-serif;color:#7a4b00;background:#fff4d6;"
    f"border:1px dashed #d4a72c;border-radius:3px;padding:0 4px;margin:0 2px;}}"
    "table{border-collapse:collapse}td,th{border:1px solid #d9dde3;padding:2px 6px}img{max-width:100%}"
)
REMOVE_WITH_CONTENT = {"script", "noscript", "template", "style", "head", "title", "meta", "base", "link"}
FRAME_TAGS = {"iframe", "frame", "frameset", "portal", "object", "embed", "applet"}
MEDIA_TAGS = {"video", "audio", "source", "track", "picture", "canvas"}
CONTROL_TAGS = {"input", "button", "select", "textarea", "option", "datalist", "output", "keygen"}


def clean_css_declarations(style: str) -> tuple[str, int]:
    kept, removed = [], 0
    for decl in style.split(";"):
        if not decl.strip():
            continue
        if CSS_DANGER.search(decl) or "<" in decl:
            removed += 1
        else:
            kept.append(decl.strip())
    return "; ".join(kept), removed


def clean_stylesheet(css: str) -> tuple[str, int]:
    """Strip @import/@font-face/@namespace and every declaration that could load something."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    removed = 0

    def drop(m):
        nonlocal removed
        removed += 1
        return ""

    css = re.sub(r"@import[^;]*;?", drop, css, flags=re.I)
    css = re.sub(r"@namespace[^;]*;?", drop, css, flags=re.I)
    css = re.sub(r"@font-face\s*\{[^}]*\}", drop, css, flags=re.I)
    css = re.sub(r"[^;{}]*(?:url\s*\(|image-set\s*\(|expression\s*\(|behavior\s*:|-moz-binding|\\|javascript:)[^;{}]*;?",
                 drop, css, flags=re.I)
    return css.replace("<", "").replace(">", " "), removed


def _marker(what: str) -> etree._Element:
    span = etree.Element("span")
    span.set("class", OMIT_CLASS)
    span.text = f"[external resource omitted: {what}]"
    return span


def _replace(el, new):
    new.tail = el.tail
    el.getparent().replace(el, new)


def _drop(el):
    parent = el.getparent()
    if parent is None:
        return
    tail = el.tail
    prev = el.getprevious()
    parent.remove(el)
    if tail:
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail


def sanitize(doc) -> tuple[str, dict]:
    """Return (complete preview document, counts of what was removed). `doc` is modified."""
    omitted: dict[str, int] = {}

    def count(what: str, n: int = 1):
        omitted[what] = omitted.get(what, 0) + n

    def attached(el) -> bool:
        while el is not None:
            if el is doc:
                return True
            el = el.getparent()
        return False

    css_parts: list[str] = []
    for el in list(doc.iter()):
        if not isinstance(el.tag, str) or not attached(el):
            continue  # comments, or already removed with an ancestor
        tag = el.tag.lower()
        if tag == "style":
            css, n = clean_stylesheet(el.text or "")
            if n:
                count("stylesheet rule", n)
            css_parts.append(css)
            _drop(el)
        elif tag == "link":
            rel = (el.get("rel") or "").lower()
            if "stylesheet" in rel:
                count("stylesheet")
            elif any(r in rel for r in ("icon", "preload", "prefetch", "preconnect", "dns-prefetch", "import", "manifest")):
                count("linked file")
            _drop(el)
        elif tag == "script":
            count("script")
            _drop(el)
        elif tag in REMOVE_WITH_CONTENT and tag != "head":
            if tag == "meta" and (el.get("http-equiv") or "").lower() == "refresh":
                count("redirect")
            _drop(el)
        elif tag in FRAME_TAGS:
            count("frame" if tag in {"iframe", "frame", "frameset", "portal"} else "embedded object")
            _replace(el, _marker("frame" if tag in {"iframe", "frame", "frameset", "portal"} else "embedded object"))
        elif tag in MEDIA_TAGS:
            if tag in {"video", "audio", "picture", "canvas"}:
                count("media")
                _replace(el, _marker("media"))
            else:
                _drop(el)
        elif tag in {"svg", "math"}:
            count("graphic")
            _replace(el, _marker("graphic"))
        elif tag == "form":
            count("form")
            div = etree.Element("div")
            div.text = el.text
            for child in list(el):
                div.append(child)
            _replace(el, div)
            div.insert(0, _marker("form (not submittable)"))
        elif tag in CONTROL_TAGS:
            count("form control")
            _drop(el)
        elif tag == "img":
            src = (el.get("src") or "").strip()
            if DATA_IMAGE.match(src) and len(src) <= MAX_DATA_IMAGE:
                for attr in list(el.attrib):
                    if attr not in {"src", "alt", "width", "height", "style", "title"}:
                        del el.attrib[attr]
            else:
                count("image")
                alt = (el.get("alt") or "").strip()
                _replace(el, _marker(f"image “{alt[:60]}”" if alt else "image"))
        if not attached(el):
            continue
        # Attributes: event handlers, link targets, url-bearing styles.
        for attr in list(el.attrib):
            low = attr.lower()
            if low.startswith("on"):
                count("event handler")
                del el.attrib[attr]
            elif low in {"srcset", "background", "poster", "lowsrc", "dynsrc", "longdesc", "ping", "action",
                         "formaction", "xmlns:xlink", "data", "codebase", "cite", "manifest", "usemap"}:
                if low in {"background", "poster", "srcset"}:
                    count("image")
                del el.attrib[attr]
            elif low == "style":
                cleaned, n = clean_css_declarations(el.get("style") or "")
                if n:
                    count("style url", n)
                if cleaned:
                    el.set("style", cleaned)
                else:
                    del el.attrib[attr]
            elif "href" in low and tag != "a":
                del el.attrib[attr]
        if tag == "a" and el.get("href") is not None:
            href = el.get("href").strip()
            if not href.startswith("#"):
                count("link target")
                del el.attrib["href"]
                el.set("title", f"Link target omitted: {href[:300]}")

    body = doc.find("body")
    fragment = lxml.html.tostring(body if body is not None else doc, encoding="unicode", method="html")

    def attribute_filter(tag: str, attr: str, value: str):
        if attr == "src":
            return value if DATA_IMAGE.match(value) else None
        if attr == "href":
            return value if value.startswith("#") else None
        if attr == "style" and (CSS_DANGER.search(value) or "<" in value):
            return None
        return value

    clean = nh3.clean(
        fragment,
        tags=ALLOWED_TAGS,
        clean_content_tags={"script", "style", "template", "noscript", "iframe", "object", "embed", "svg", "math",
                            "select", "textarea", "title"},
        attributes=ALLOWED_ATTRS,
        attribute_filter=attribute_filter,
        url_schemes={"data"},
        strip_comments=True,
        link_rel=None,
    )
    user_css = "\n".join(p for p in css_parts if p.strip())
    lang = escape(doc.get("lang") or "")
    page = (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="referrer" content="no-referrer">'
        f"<style>{BASE_CSS}</style>"
        + (f"<style>{user_css}</style>" if user_css else "")
        + f"</head><body>{clean}</body></html>"
    )
    return page, omitted


# ------------------------------------------------------------------ entry point


def extract(src, expected_sha256: str, work_dir, languages: str = "eng+kor") -> Extracted:
    pdf.verify_original(src, expected_sha256)
    raw = src.read_bytes()
    text, facts = decode(raw)
    sections = blocks_of(parse(text))
    preview_html, omitted = sanitize(parse(text))
    preview = work_dir / "preview.html"
    preview.write_text(preview_html, encoding="utf-8")
    pdf.verify_original(src, expected_sha256, when="after")
    details = {**facts, "omitted": omitted, "sections": len(sections), "preview_csp": PREVIEW_CSP}
    return Extracted(
        pages=[],
        ocr_pages=[],
        rendition_path=None,
        tool_versions={"pipeline": PIPELINE, "lxml": ".".join(map(str, etree.LXML_VERSION)), "nh3": nh3.__version__},
        sections=sections,
        derived=[DerivedFile(kind=Rendition.Kind.SAFE_HTML, path=preview, media_type="text/html",
                             options={"sanitizer": PIPELINE, "omitted": omitted, "csp": PREVIEW_CSP})],
        details=details,
        pipeline=PIPELINE,
    )

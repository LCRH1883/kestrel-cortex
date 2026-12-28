"""Safe HTML view of an email body.

Layers, none relied on alone:
1. lxml pre-pass: remote/unknown images are replaced by a visible
   "[external image omitted]" marker; cid: images are rewritten to a signed
   same-origin part URL only when that stored part is visible in the
   proceeding; links lose their href (the address is shown as a title) so a
   click can never navigate the viewer; legacy background= attributes go.
2. nh3 allow-list sanitizing: no scripts, styles, forms, frames, objects,
   event handlers; only a short list of CSS properties, and any style value
   containing url(, expression, @import or escapes is dropped entirely.
3. The response carries CSP `default-src 'none'; img-src 'self';
   style-src 'unsafe-inline'; sandbox`, and the client shows it in an
   <iframe sandbox=""> (no scripts, opaque origin).
"""

import html as html_lib
import re
from urllib.parse import quote

import lxml.etree
import lxml.html
import nh3
from django.core import signing

from caseorg_core.extraction.html_encoding import decoded_markup
from caseorg_core.extraction.html_layout import remove_hidden

CSP = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'; sandbox"
PART_TOKEN_SALT = "correspondence.part"
PART_TOKEN_MAX_AGE = 15 * 60
OMITTED = "[external image omitted]"

TAGS = {
    "a", "abbr", "address", "b", "big", "blockquote", "br", "caption", "center", "cite", "code", "col",
    "colgroup", "dd", "del", "div", "dl", "dt", "em", "font", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i",
    "img", "ins", "kbd", "li", "ol", "p", "pre", "q", "s", "small", "span", "strike", "strong", "sub", "sup",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "tt", "u", "ul",
}
DROP_WITH_CONTENT = {"script", "style", "title", "head", "noscript", "template", "iframe", "frame", "frameset",
                     "object", "embed", "applet", "svg", "math", "form", "button", "select", "textarea",
                     "input", "link", "meta", "base", "audio", "video", "canvas", "portal"}
ATTRIBUTES = {
    "*": {"style", "title", "align", "dir", "lang", "class"},
    "a": {"title", "name"},
    "img": {"src", "alt", "width", "height"},
    "font": {"color", "face", "size"},
    "table": {"border", "cellpadding", "cellspacing", "width", "bgcolor"},
    "td": {"colspan", "rowspan", "width", "valign", "bgcolor", "nowrap"},
    "th": {"colspan", "rowspan", "width", "valign", "bgcolor"},
    "col": {"span", "width"},
    "ol": {"start", "type"},
}
STYLE_PROPERTIES = {
    "color", "background-color", "font", "font-family", "font-size", "font-style", "font-weight",
    "text-align", "text-decoration", "text-indent", "text-transform", "line-height", "letter-spacing",
    "vertical-align", "white-space", "margin", "margin-top", "margin-bottom", "margin-left", "margin-right",
    "padding", "padding-top", "padding-bottom", "padding-left", "padding-right", "border", "border-top",
    "border-bottom", "border-left", "border-right", "border-color", "border-style", "border-width",
    "border-collapse", "width", "max-width", "min-width", "height", "display",
}
UNSAFE_STYLE = re.compile(r"url\s*\(|expression|@import|\\|javascript:|behavior|-moz-binding|image-set|image\(",
                          re.IGNORECASE)

DOCUMENT = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="referrer" content="no-referrer">
<style>
body{{font:14px/1.5 -apple-system,"Segoe UI",Roboto,"Noto Sans","Noto Sans KR",sans-serif;color:#1f1f1f;
margin:12px;overflow-wrap:anywhere}}
img{{max-width:100%;height:auto}}
.omitted{{display:inline-block;padding:1px 6px;border:1px dashed #b26a00;color:#8a5300;background:#fff7e6;
font:12px/1.6 sans-serif;border-radius:3px}}
a[title]{{color:#0958d9;text-decoration:underline dotted;cursor:help}}
pre{{white-space:pre-wrap}}
</style></head><body>{body}</body></html>"""


def part_token(user_id: int, code: str, label: str, path: str) -> str:
    return signing.dumps({"u": user_id, "c": code, "l": label, "p": path}, salt=PART_TOKEN_SALT, compress=True)


def check_part_token(token: str, code: str, label: str, path: str) -> int | None:
    """User id for a valid, unexpired token bound to exactly this part, else None."""
    try:
        data = signing.loads(token, salt=PART_TOKEN_SALT, max_age=PART_TOKEN_MAX_AGE)
    except signing.BadSignature:
        return None
    if (data.get("c"), data.get("l"), data.get("p")) != (code, label, path):
        return None
    return data.get("u")


def part_url(code: str, label: str, path: str, token: str) -> str:
    return f"/api/proceedings/{quote(code)}/correspondence/{quote(label)}/parts/{quote(path)}?t={quote(token)}"


def _style_filter(tag: str, attr: str, value: str):
    if attr == "style" and UNSAFE_STYLE.search(value or ""):
        return None
    if attr == "src" and tag == "img" and not value.startswith("/api/proceedings/"):
        return None
    return value


def sanitize(html: str, resolve_cid) -> str:
    """Sanitized body fragment. resolve_cid(content_id) -> same-origin URL or None (not visible / unknown)."""
    if not (html or "").strip():
        return ""
    try:
        doc = lxml.html.document_fromstring(decoded_markup(html), parser=lxml.html.HTMLParser(no_network=True))
    except (ValueError, lxml.etree.ParserError):
        return nh3.clean(html_lib.escape(html))
    remove_hidden(doc)
    for el in list(doc.iter("img", "image", "input", "picture", "source")):
        src = (el.get("src") or "").strip()
        if el.tag == "img" and src.lower().startswith("cid:"):
            url = resolve_cid(src[4:].strip())
            if url:
                for attr in list(el.attrib):
                    if attr not in {"alt", "width", "height", "title"}:
                        del el.attrib[attr]
                el.set("src", url)
                continue
            _replace(el, "[inline image not available]")
            continue
        _replace(el, OMITTED if src or el.get("srcset") else "[image omitted]")
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in ("background", "srcset", "lowsrc", "dynsrc", "poster", "ping", "action", "formaction"):
            el.attrib.pop(attr, None)
        if el.tag == "a":
            href = (el.attrib.pop("href", "") or "").strip()
            if href and not href.startswith("#"):
                el.set("title", f"Link not opened in the evidence viewer: {href[:500]}")
    body = doc.find("body")
    if body is not None:
        fragment = "".join(lxml.html.tostring(child, encoding="unicode") for child in body)
    else:
        fragment = lxml.html.tostring(doc, encoding="unicode")
    if body is not None and body.text:
        fragment = html_lib.escape(body.text) + fragment
    return nh3.clean(
        fragment,
        tags=TAGS,
        clean_content_tags=DROP_WITH_CONTENT,
        attributes=ATTRIBUTES,
        attribute_filter=_style_filter,
        filter_style_properties=STYLE_PROPERTIES,
        url_schemes=set(),
        strip_comments=True,
        link_rel=None,
    )


def _replace(el, text: str) -> None:
    marker = lxml.html.Element("span")
    marker.set("class", "omitted")
    marker.text = text
    marker.tail = el.tail
    parent = el.getparent()
    if parent is not None:
        parent.replace(el, marker)


def document(fragment: str) -> str:
    return DOCUMENT.format(body=fragment)


def plain_document(text: str) -> str:
    return document(f"<pre>{html_lib.escape(text)}</pre>")

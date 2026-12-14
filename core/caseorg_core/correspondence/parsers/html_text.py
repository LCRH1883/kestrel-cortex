"""Readable text from an HTML email body, for search and passage anchors.

The HTML is first reduced by nh3 to plain structural tags (scripts, styles and
everything active are dropped with their content), then lxml walks the tree.
Block elements become line breaks and <blockquote> content is prefixed with
"> " so the quote segmenter recognises it.
"""

import re

import lxml.html
import nh3

BLOCK = {
    "p", "div", "section", "article", "header", "footer", "table", "tr", "ul", "ol", "li", "h1", "h2", "h3",
    "h4", "h5", "h6", "pre", "blockquote", "hr", "dl", "dt", "dd", "address",
}
TEXT_TAGS = BLOCK | {"br", "td", "th", "tbody", "thead", "span", "a", "b", "i", "u", "em", "strong", "code", "font",
                     "small", "big", "sub", "sup", "center"}
DROP_WITH_CONTENT = {"script", "style", "title", "head", "noscript", "template", "iframe", "object", "svg", "math"}


def html_to_text(html: str) -> str:
    cleaned = nh3.clean(html or "", tags=TEXT_TAGS, clean_content_tags=DROP_WITH_CONTENT, attributes={},
                        strip_comments=True, link_rel=None)
    if not cleaned.strip():
        return ""
    root = lxml.html.fragment_fromstring(cleaned, create_parent="div")
    text = _render(root, pre=False)
    lines = [line.rstrip() for line in text.split("\n")]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip("\n") + "\n"


def _inline(text: str | None, pre: bool) -> str:
    if not text:
        return ""
    return text if pre else re.sub(r"\s+", " ", text)


def _render(el, pre: bool, depth: int = 0) -> str:
    tag = el.tag if isinstance(el.tag, str) else ""
    pre = pre or tag == "pre"
    parts = []
    if tag == "br":
        parts.append("\n")
    if tag in {"td", "th"}:
        parts.append(" ")
    parts.append(_inline(el.text, pre))
    if depth < 200:
        for child in el:
            parts.append(_render(child, pre, depth + 1))
            parts.append(_inline(child.tail, pre))
    body = "".join(parts)
    if tag == "blockquote":
        quoted = [f"> {line.strip()}" if line.strip() else ">" for line in body.strip("\n").split("\n")]
        body = "\n".join(quoted)
    if tag in BLOCK:
        body = f"\n{body.strip(' ')}\n"
    return body

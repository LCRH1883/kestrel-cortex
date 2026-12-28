"""Render only document structure from an untrusted saved page. Keep the original bytes in the vault."""

from html import escape

import nh3


STRUCTURE = set("""
    article section main header footer nav aside div span p h1 h2 h3 h4 h5 h6 ol ul li dl dt dd
    table caption thead tbody tfoot tr th td strong em b i u small sup sub blockquote pre code
    br hr figure figcaption address abbr mark time details summary
""".split())
OMIT_CONTENT = {"head", "script", "style", "noscript", "template", "iframe", "object", "svg", "math", "textarea",
                "select", "button", "audio", "video", "canvas"}


def replay_html(packet):
    body = nh3.clean(packet.html, tags=STRUCTURE, clean_content_tags=OMIT_CONTENT,
                     attributes={"td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan"}},
                     strip_comments=True, link_rel=None)
    return f'<!doctype html><html><head><meta charset="utf-8"><title>{escape(packet.title)}</title></head><body>{body}</body></html>'

"""Find citation links in a draft: Markdown links (inline, reference-style, HTML <a>) and Word hyperlinks.

A citation is a link whose target is an in-app URL (see the step 8 contract):
- case: /c/<code>/authorities?id=<authorityId>[&pin=<pinpointId>]
- legislation: /c/<code>/legislation?section=<sectionId> (or ?inst=<instrumentId> for a whole instrument)
Nothing is guessed from visible text. Pure parsing, no database. Finding the links themselves is
``caseorg_core.drafts.text_links``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlsplit

from caseorg_core.drafts.text_links import (  # noqa: F401 - other files of this app use them through this module
    Link, docx_links, markdown_links, plain_text,
)

TOA_PARAM = "toa"  # marks the entries of an inserted table of authorities; they are not citations themselves

_PATH = re.compile(r"^/c/([^/]+)/(authorities|legislation)/?$")


@dataclass
class Ref:
    """What a citation link points at (ids as written; not yet checked)."""

    kind: str  # "case" | "legislation"
    code: str
    authority: str = ""
    pin: str = ""
    section: str = ""
    inst: str = ""
    toa: bool = False
    extra: dict = field(default_factory=dict)


def classify(href: str) -> Ref | None:
    """A Ref when the href looks like an in-app citation link, else None (ordinary links are ignored)."""
    try:
        parts = urlsplit((href or "").strip())
    except ValueError:
        return None
    if parts.scheme and parts.scheme not in ("http", "https"):
        return None
    m = _PATH.match(parts.path)
    if not m:
        return None
    q = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
    code = unquote(m.group(1))
    toa = q.get(TOA_PARAM, "") not in ("", "0")
    if m.group(2) == "authorities":
        if "id" not in q or q.get("tab"):
            return None  # the authorities list or the arguments tab, not a case
        return Ref("case", code, authority=q["id"].strip(), pin=q.get("pin", "").strip(), toa=toa)
    if "section" in q:
        return Ref("legislation", code, section=q["section"].strip(), toa=toa)
    if "inst" in q:
        return Ref("legislation", code, inst=q["inst"].strip(), toa=toa)
    return None

"""Which record an address in the app is showing, so a note opened there is linked to it."""

import re
from urllib.parse import parse_qs, unquote, urlsplit

from django.http import Http404

# Path inside the case -> (kinds to try in turn, where the key is: the path's group, or a query parameter).
PATHS = [
    (re.compile(r"^(?:evidence|read|evidence-emails)/([^/]+)$"), ("evidence", "mail", "file", "chat"), None),
    (re.compile(r"^correspondence/letter-(\d+)$"), ("letter",), None),
    (re.compile(r"^correspondence/([^/]+)$"), ("mail", "file"), None),
    (re.compile(r"^chats/(?!timeline$|compare$)([^/]+)$"), ("chat",), None),
    (re.compile(r"^claims/([^/]+)$"), ("claim",), None),
    (re.compile(r"^documents/(\d+)$"), ("document",), None),
    (re.compile(r"^applications/(\d+)$"), ("application",), None),
    (re.compile(r"^analysis/incidents/([^/]+)(?:/compare)?$"), ("incident",), None),
    (re.compile(r"^people$"), ("person",), "person"),
    (re.compile(r"^(?:chronology|analysis/(?:timeline|key-events|storyline))$"), ("event",), "event"),
    (re.compile(r"^tasks$"), ("task",), "id"),
    (re.compile(r"^authorities$"), ("argument",), "arg"),
    (re.compile(r"^authorities$"), ("authority",), "id"),
    (re.compile(r"^legislation$"), ("section",), "section"),
    (re.compile(r"^analysis/matrix$"), ("proposition",), "proposition"),
    (re.compile(r"^binders$"), ("binder",), "edition"),
]


def _filed_document(catalog, label):
    """The court document a source file belongs to, when the file is open in the reader."""
    return catalog.query("document").filter(
        versions__document_version__evidence_item__label=label,
        versions__document_version__in=catalog.versions,
    ).first()


def record_at(catalog, address: str):
    """(kind, object) of the record an app address shows in this case, or None."""
    parts = urlsplit(address or "")
    match = re.match(r"^/c/([^/]+)/(.+?)/?$", parts.path)
    if not match or unquote(match[1]) != catalog.case.code:
        return None
    query = parse_qs(parts.query)
    for pattern, kinds, param in PATHS:
        found = pattern.match(match[2])
        key = found and (query.get(param, [""])[0] if param else unquote(found[1]))
        if not key:
            continue
        for kind in kinds:
            try:
                return catalog.resolve(f"{kind}:{key}")
            except Http404:
                continue
        if match[2].startswith("read/") and (family := _filed_document(catalog, key)):
            return "document", family
    return None

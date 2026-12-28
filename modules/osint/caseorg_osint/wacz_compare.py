"""Compare selected visits from two already scoped, verified WACZ packages."""

from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urljoin, urldefrag

from .wacz_media import MAX_MARKUP, decode_text, media_type
from .wacz_records import url_key
from .wacz_render import (HTML, TEXT, MAX_NODES, MAX_REFS, Replay, read_wacz_page_text,
                          selected_response, web_url)
from .wacz_text_diff import MAX_CHANGES, text_changes


def _response_info(response, url, reason, digests):
    if response is None:
        return {"state": "unavailable" if reason else "missing", "status": None,
                "content_type": "", "sha256": None, "at": None, "url": url}
    digest = None
    if not response.unavailable:
        # Revisit records can share the same decoded byte buffer.
        key = id(response.body)
        if key not in digests:
            digests[key] = sha256(response.body).hexdigest()
        digest = digests[key]
    return {"state": "unavailable" if response.unavailable else "captured",
            "status": response.status or None, "content_type": response.content_type,
            "sha256": digest, "at": response.captured_at.isoformat(), "url": response.url}


def _link_target(base, value):
    if value is None or len(value) > 4096:
        return ""
    try:
        address, fragment = urldefrag(urljoin(base, value.strip()))
    except ValueError:
        return ""
    destination = url_key(web_url(base, address))
    return destination + "#" + fragment if destination and fragment else destination


class CaptureReferences(Replay):
    """Observe replay's resource lookups without decoding bitmaps or producing a replay frame."""

    def __init__(self, archive, page, response, digests):
        super().__init__(archive, page, response.url, response.captured_at)
        self.digests = digests
        self.records = {}
        self.destinations = set()
        self.links_complete = True

    def lookup_resource(self, url):
        response, final, reason = super().lookup_resource(url)
        self.records[url_key(url)] = _response_info(response, final, reason, self.digests)
        return response, final, reason

    def image(self, value, attrs):
        self.keep_attributes(attrs)
        if not value.startswith("data:"):
            self.resource(self.base, value)

    def visible_tag(self, tag, attrs):
        if tag == "a":
            url = _link_target(self.base, attrs.get("href"))
            if url and url not in self.destinations:
                if len(self.destinations) < MAX_REFS:
                    self.destinations.add(url)
                else:
                    self.links_complete = False
                    self.note(f"Only the first {MAX_REFS} distinct link destinations were compared.")
        super().visible_tag(tag, attrs)

    def handle_data(self, data):
        # Style text is needed to discover URLs in CSS. Page text comes from the pinned reading rules.
        if self.style_text is not None:
            super().handle_data(data)


@dataclass
class Snapshot:
    payload: dict
    text: str | None
    text_partial: bool
    resources: dict
    resources_complete: bool
    links: set
    links_complete: bool
    notes: list


def _snapshot(archive, page, digests):
    response, url, reason = selected_response(archive, page)
    payload = _response_info(response, url, reason, digests)
    snapshot = Snapshot(payload, None, True, {}, False, set(), False, [])
    if not response or response.unavailable:
        snapshot.notes.append(reason or (response.unavailable if response else "No response was recorded for this capture."))
        return snapshot
    if response.status >= 400:
        snapshot.notes.append(f"The recorded response returned HTTP {response.status}.")
    mime = media_type(response)
    if mime not in HTML | TEXT:
        snapshot.notes.append("This media type has no comparable page text or document references.")
        return snapshot

    text, partial = read_wacz_page_text(archive, page)
    snapshot.text = text if text or not partial else None
    snapshot.text_partial = partial
    if partial:
        snapshot.notes.append("Only part of the page has a comparable text reading.")
    if mime not in HTML:
        snapshot.resources_complete = snapshot.links_complete = True
        return snapshot

    refs = CaptureReferences(archive, page, response, digests)
    complete = len(response.body) <= MAX_MARKUP
    if not complete:
        refs.note("Only the first 1,000,000 bytes of markup were inspected.")
    try:
        refs.feed(decode_text(response))
        refs.close()
    except (ValueError, AssertionError, RecursionError):
        complete = False
        refs.note("Only part of the captured markup could be inspected.")
    complete = complete and refs.nodes <= MAX_NODES
    snapshot.resources = refs.records
    snapshot.links = refs.destinations
    snapshot.resources_complete = complete and refs.references_complete
    snapshot.links_complete = complete and refs.links_complete
    if refs.missing:
        count = len(refs.missing)
        snapshot.notes.append(f"Offline replay lists {count} missing resource{'s' if count != 1 else ''}.")
    notes = list(refs.notes)
    snapshot.notes.extend(notes[:12])
    if len(notes) > 12:
        snapshot.notes.append(f"{len(notes) - 12} further limitations are available in offline replay.")
    return snapshot


def _resource_changes(left, right):
    changes = []
    for url in sorted(left.resources.keys() | right.resources.keys()):
        before, after = left.resources.get(url), right.resources.get(url)
        if (before is None and not left.resources_complete) or (after is None and not right.resources_complete):
            continue
        # A later capture time alone is not a content change.
        if before and after and all(before[key] == after[key] for key in ("state", "status", "sha256", "url", "content_type")):
            continue
        changes.append({"url": url, "before": before, "after": after})
    complete = all(side.resources_complete and all(record["state"] == "captured" for record in side.resources.values())
                   for side in (left, right))
    return {"complete": complete,
            "changes": changes[:MAX_CHANGES], "omitted": max(0, len(changes) - MAX_CHANGES)}


def compare_captures(before_archive, before_page, after_archive, after_page):
    digests = {}
    left = _snapshot(before_archive, before_page, digests)
    right = _snapshot(after_archive, after_page, digests)
    before, after = left.payload["sha256"], right.payload["sha256"]
    added = sorted(right.links - left.links) if left.links_complete else []
    removed = sorted(left.links - right.links) if right.links_complete else []
    return {
        "payload": {"changed": before != after if before and after else None, "before": left.payload, "after": right.payload},
        "text": text_changes(left.text, right.text, left.text_partial, right.text_partial),
        "resources": _resource_changes(left, right),
        "links": {"complete": left.links_complete and right.links_complete,
                  "added": added[:MAX_CHANGES], "removed": removed[:MAX_CHANGES],
                  "omitted": max(0, len(added) - MAX_CHANGES) + max(0, len(removed) - MAX_CHANGES)},
        "limitations": {"before": left.notes, "after": right.notes},
    }

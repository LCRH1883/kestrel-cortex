"""Reportable observations derived from a verified, directional capture comparison."""

from hashlib import sha256
import json

from .comparison_findings import preserve_choices, reviewed_choices
from .wacz_anchors import pin_capture


def excerpt(value, limit=1200):
    if len(value) <= limit:
        return value
    half = limit // 2
    return value[:half] + " … " + value[-half:]


def resource_description(item, address):
    if item is None:
        return "No reference to this address in the inspected content."
    state = {"missing": "No matching archived response", "unavailable": "Recorded response unavailable",
             "captured": "Response captured"}
    parts = [state[item["state"]], f"HTTP {item['status']}" if item["status"] else "",
             item["content_type"], f"SHA-256 {item['sha256']}" if item["sha256"] else ""]
    if item["url"] != address:
        parts.append(f"Recorded destination {excerpt(item['url'], 540)}")
    return " · ".join(excerpt(part, 350) for part in parts if part)


def change_entries(result):
    text = result["text"]
    for index, row in enumerate(text["changes"]):
        body = (f"Baseline excerpt\n{row['before'] or '(No corresponding words in the compared passage.)'}\n\n"
                f"Comparison excerpt\n{row['after'] or '(No corresponding words in the compared passage.)'}")
        if text["partial"]:
            body += "\n\nThe comparison covers the available text excerpts."
        yield "text", index, "Page text changed", body, row

    resources = result["resources"]
    for index, row in enumerate(resources["changes"]):
        address = row["url"]
        body = (f"Resource · {excerpt(address)}\n\nBaseline\n{resource_description(row['before'], address)}"
                f"\n\nComparison\n{resource_description(row['after'], address)}")
        if not resources["complete"]:
            body += "\n\nResource coverage is incomplete for these captures."
        yield "resource", index, "Referenced resource changed", body, row

    links = result["links"]
    for direction in ("added", "removed"):
        for index, url in enumerate(links[direction]):
            origin, absent = ("comparison", "baseline") if direction == "added" else ("baseline", "comparison")
            body = (f"The {origin} capture links to {excerpt(url)}. "
                    f"This destination is absent from the link targets observed in the {absent} capture.")
            if not links["complete"]:
                body += "\n\nLink coverage is incomplete for these captures."
            yield "link_" + direction, index, f"Link destination {direction}", body, url

    payload = result["payload"]
    if payload["changed"] is True:
        body = (f"The recorded page response bodies have different SHA-256 fingerprints.\n\n"
                f"Baseline\n{payload['before']['sha256']}\n\nComparison\n{payload['after']['sha256']}")
        yield "payload", 0, "Page response changed", body, payload


def report_changes(investigation, user, left, left_page, right, right_page, result):
    pair = (left.pk, left.sha256, left_page.number, right.pk, right.sha256, right_page.number)
    entries = []
    for kind, index, title, body, evidence in change_entries(result):
        # Bind the selection to both immutable versions and the observed change. A stale
        # client must never select a different change simply because a row index moved.
        key_data = json.dumps([pair, kind, index, evidence], sort_keys=True, separators=(",", ":")).encode()
        if left_page.url != right_page.url:
            body += "\n\nThese captures identify different page addresses."
        identity = sha256(key_data).hexdigest()
        entries.append((identity, {"kind": kind, "index": index, "title": f"{title} · {left_page.title}"[:200],
                                   "body": body}))
    yield from reviewed_choices(investigation, user, entries)


def preserve_changes(investigation, selected, baseline, comparison):
    pair = None

    def pin_pair(_identity):
        nonlocal pair
        if pair is None:
            pair = (pin_capture(*baseline), pin_capture(*comparison))
        return pair

    return preserve_choices(investigation, selected, pin_pair)

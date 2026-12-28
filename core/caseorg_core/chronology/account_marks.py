"""What the records say about two accounts side by side: their dates, their file versions and their pages.

Worked out from accounts the reader may already open, never from wording. Whether two accounts agree is a person's
judgement and is not decided here.
"""

from __future__ import annotations

from . import date_compare

MAX_PEOPLE = 4  # as many as Compare has lanes
SHARED_PASSAGE, SAME_PAGE, OTHER_VERSION = "shared_passage", "same_page", "different_version"


def source_marks(first: list[dict], second: list[dict]) -> dict:
    """``{"file", "page"}`` for two sets of sources (``{"anchor_id", "item_id", "version", "page_start", "page_end"}``).
    A different file version is only said when no source of the two is the same version of that file."""
    pairs = [(a, b) for a in first for b in second if a and b]
    if any(a["anchor_id"] == b["anchor_id"] for a, b in pairs):
        return {"file": None, "page": SHARED_PASSAGE}
    same_file = [(a, b) for a, b in pairs if a["item_id"] == b["item_id"]]
    same_version = [(a, b) for a, b in same_file if a["version"] == b["version"]]
    page = any(a["page_start"] and b["page_start"]
               and a["page_start"] <= (b["page_end"] or b["page_start"])
               and b["page_start"] <= (a["page_end"] or a["page_start"]) for a, b in same_version)
    return {"file": OTHER_VERSION if same_file and not same_version else None, "page": SAME_PAGE if page else None}


def _closest(account: dict, others: list[dict]) -> tuple[dict, dict]:
    """The other side's account whose date comes closest, and the mark: different only when it fits none of them."""
    marks = [(date_compare.compare(other, account), other) for other in others]
    return min(marks, key=lambda m: (date_compare.CLOSENESS[m[0]["mark"]], m[0]["days_apart"] or 0, m[1]["id"]))


def people_marks(events: list[dict], people: list[int]) -> list[dict]:
    """Marks for ``people`` (party ids) against the first of them, from ``services.event_payload`` rows.

    One row for each account of the others, and one with ``only`` when just one side has an account here:
    ``{"event", "party", "left", "right", "date", "days_apart", "hint", "file", "page", "only"}``."""
    base, others = people[0], list(dict.fromkeys(p for p in people[1:] if p != people[0]))
    rows = []
    for event in events:
        said = {p: [a for a in event["accounts"] if a["party"] and a["party"]["id"] == p] for p in (base, *others)}
        for party in others:
            row = {"event": event["id"], "party": party, "left": None, "right": None, "date": None, "days_apart": None,
                   "hint": None, "file": None, "page": None, "only": None}
            if bool(said[base]) != bool(said[party]):
                rows.append({**row, "only": "left" if said[base] else "right"})
                continue
            for account in said[party]:
                mark, near = _closest(account, said[base])
                rows.append({**row, "left": near["id"], "right": account["id"], "date": mark["mark"],
                             "days_apart": mark["days_apart"], "hint": mark["hint"],
                             **source_marks([a["source"] for a in said[base]], [account["source"]])})
    return rows

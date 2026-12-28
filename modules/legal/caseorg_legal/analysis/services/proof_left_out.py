"""What the proof check keeps from the AI because it gives orders to an AI, and how that is said.

A passage kept back stays in the record as a link that was not read, so that it can never look like missing evidence.
"""

from __future__ import annotations

import re

from caseorg_core.ai.services import left_out
from caseorg_core.ai.services.left_out_text import anchors_left, mask, names

RECORDS = {"claim": "Allegation {}", "element": "An element of the allegation", "prop": "Proposition {}",
           "inference": "Inference {}"}
ASK = ("Some text was left out of the record. A linked passage marked not_read exists and may well be good evidence: never "
       "call it missing, and never call a target unsupported because of it.\n")
NOT_READ = ("The AI was not given every passage linked here, because some text is addressed to an AI. Read those passages "
            "before you rely on this.")


def keep_back(brief: dict) -> tuple[dict[int, dict], list[str], list[dict]]:
    """Takes such text out of ``brief``: (anchor id -> place of each passage not read, records with text left out,
    all places to name)."""
    links: list[tuple[int, dict]] = []

    def gather(node):
        if isinstance(node, dict) and re.fullmatch(r"anchor:\d+", str(node.get("anchor"))):
            links.append((int(node["anchor"].split(":")[1]), node))
        for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
            gather(child)

    gather(brief)
    unread = anchors_left({pk: row.get("quote") or "" for pk, row in links if row.get("quote")})
    places, found = [], []
    for pk, row in links:
        if pk in unread and "quote" in row:
            del row["quote"]
            row["not_read"] = left_out.NOTE
            places.append(unread[pk])

    def walk(node, name):
        if isinstance(node, dict):
            kind, _, ref = str(node.get("ref") or "").partition(":")
            if kind in RECORDS:
                name = RECORDS[kind].format(ref)
            elif kind == "use" and not name.startswith("The note"):
                name = f"The note on a passage linked to: {name}"
        for key, value in list(node.items() if isinstance(node, dict) else enumerate(node)):
            if isinstance(value, (dict, list)):
                walk(value, name)
            elif isinstance(value, str) and value != left_out.NOTE:
                node[key], marked = mask(value)
                if marked:
                    found.append(name)

    walk(brief, "A record of the allegation")
    return unread, names(found), left_out.places(places)


def of_target(links: dict, unread: dict[int, dict]) -> list[dict]:
    """The places not read among the passages linked to one target."""
    ids = {a for direction in links.values() for a in direction}
    return left_out.places([place for pk, place in unread.items() if f"anchor:{pk}" in ids])

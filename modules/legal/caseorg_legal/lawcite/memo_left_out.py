"""What a research memo's material keeps from the AI because it gives orders to an AI, and what is said about it.

Said beside the run on screen, never in the memo: the memo is a draft that may be filed.
"""

from __future__ import annotations

from caseorg_core.ai.services import left_out
from caseorg_core.ai.services.left_out_text import anchors_left, mask, names

ASK = ("\nSome text was left out of the material. Never treat it as missing authority or as a gap, never guess what it "
       "said, and do not write about it in the memo.")
PARTS = {"allegation": "The allegation", "legal_elements": "A legal element of the allegation",
         "arguments": "An argument on the allegation", "authorities": "The notes on an authority",
         "legislation": "A section of legislation"}


def keep_back(pack) -> dict:
    """Takes such text out of ``pack.material``. Returns what to store with the run; empty when there was none."""
    places, found = [], []
    rows = {pin["token"]: pin for a in pack.material["authorities"] for pin in a["pinpoints"]}
    given = [(pin, row) for pin in pack.pins.values()
             if (row := rows[f"[[A{pin.authority_id}.P{pin.id}]]"]).get("quote")]
    anchored = anchors_left({pin.anchor_id: pin.quote or pin.anchor.quote for pin, _ in given if pin.anchor_id})
    for pin, row in given:
        place = anchored.get(pin.anchor_id)
        if place is None and not left_out.spans(pin.quote or ""):
            continue
        del row["quote"]
        row["quote_not_read"] = True
        if place:
            places.append(place)
        else:
            found.append("A quotation saved with an authority")

    def walk(node, name):
        for key, value in list(node.items() if isinstance(node, dict) else enumerate(node)):
            if isinstance(value, (dict, list)):
                walk(value, name)
            elif isinstance(value, str):
                node[key], marked = mask(value)
                if marked:
                    found.append(name)

    for part, name in PARTS.items():
        walk(pack.material[part], name)
    return {"left_out": left_out.places(places), "left_out_text": names(found)} if places or found else {}


def shown(user, proceeding, counts: dict) -> dict:
    """For the run as one person sees it: ``some_left_out`` stands also where they may not see which documents they
    are. Nothing at all when nothing was left out."""
    places, found = counts.get("left_out") or [], names(counts.get("left_out_text"))
    if not places and not found:
        return {}
    return {"left_out": left_out.shown(user, proceeding, places) if user and places else [], "left_out_text": found,
            "some_left_out": True}

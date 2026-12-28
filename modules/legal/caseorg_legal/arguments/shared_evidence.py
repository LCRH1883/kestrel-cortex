"""The evidence two linked cases both have, in one table: what each uses it for, and where those uses differ.

Read from links and records already made; nothing is stored and nothing in the other case can be changed from here.
Both sides are cut down to what each case may see before anything is counted (``documents.shared_items``,
``services.visible_uses``), so a hidden item or use leaves no row, number or hint. The other case's notes, tags and
explanations are never included. The number of queries does not depend on how many rows there are.
"""

import re
from collections import defaultdict

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope, shared_items
from caseorg_core.documents.models import EvidenceItem

from .linked_cases import accounts_by_item, differences, use_target
from .models import EvidenceUse
from .services import visible_uses

PAGE_SIZE = 100
SHOWN = 1  # uses written out in a cell; the rest are counted in "more"


def _natural(label: str) -> list:
    return [(0, int(part), "") if part.isdecimal() else (1, 0, part) for part in re.split(r"(\d+)", label) if part]


def _uses(uses: list[EvidenceUse]) -> dict:
    return {
        "uses": [
            {"direction": u.direction, "direction_label": u.get_direction_display(), "target": use_target(u)}
            for u in uses[:SHOWN]
        ],
        "more": max(0, len(uses) - SHOWN),
    }


_MARKS = (  # the words the file's own details use for each
    ("privilege_asserted", "Not for court in {}"),
    ("privilege_disputed", "Privilege disputed in {}"),
    ("privilege_potential", "Privilege not decided in {}"),
    ("restricted", "Restricted in {}"),
)


def _marks(flags: list[dict], case: Proceeding) -> list[str]:
    codes = {f["code"] for f in flags}
    return [words.format(case.code) for code, words in _MARKS if code in codes]


def _by_item(uses: list[EvidenceUse]) -> dict[int, list[EvidenceUse]]:
    out = defaultdict(list)
    for use in uses:
        out[use.evidence_item_id].append(use)
    return out


def _kinds(case: Proceeding, items: list[EvidenceItem]) -> dict[int, tuple[str, str]]:
    """The kind and file name of the newest version of each item that ``case`` sees."""
    return {
        item_id: (kind, name)
        for item_id, kind, name in scope.all_visible_versions(case).filter(evidence_item__in=items)
        .order_by("evidence_item_id", "number").values_list("evidence_item_id", "kind", "original_name")
    }


def evidence_in_both(case: Proceeding, other: Proceeding, *, differs_only: bool = False, page: int = 1) -> dict:
    """The caller has already checked that the cases are linked and that the reader may read both."""
    evidence = {i.pk: i for i in scope.visible_items(case).filter(area="")}
    found = {}
    for pk, matches in shared_items.matches(case, evidence.values(), other).items():
        if matches := [m for m in matches if m.item.area == ""]:
            found[pk] = matches
    there_ids = {m.item.pk for matches in found.values() for m in matches}

    uses_here, uses_there = visible_uses(case, evidence_item__in=found), visible_uses(other, evidence_item__in=there_ids)
    accounts_here = accounts_by_item(case, found, uses_here)
    accounts_there = accounts_by_item(other, there_ids, uses_there)
    here, there = _by_item(uses_here), _by_item(uses_there)

    reasons = {
        pk: differences(
            here[pk], [u for m in matches for u in there[m.item.pk]],
            accounts_here[pk], [a for m in matches for a in accounts_there[m.item.pk]],
        )
        for pk, matches in found.items()
    }
    rows = sorted((pk for pk in found if reasons[pk] or not differs_only),
                  key=lambda pk: (_natural(evidence[pk].label), pk))
    shown = rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    kinds = _kinds(case, [evidence[pk] for pk in shown])
    flags = scope.flags_for_items(other, [m.item for pk in shown for m in found[pk]])

    def row(pk: int) -> dict:
        item, matches = evidence[pk], found[pk]
        kind, name = kinds.get(pk, ("", ""))
        return {
            "label": item.label,
            "title": item.title,
            "kind": kind,
            "file_name": name,
            "basis": matches[0].basis,
            "basis_label": shared_items.basis_label(matches[0].basis, other),
            "other_version": any(m.other_version for m in matches),
            "here": _uses(here[pk]),
            "there": [
                {
                    "label": m.item.label,
                    "basis": m.basis,
                    "basis_label": shared_items.basis_label(m.basis, other),
                    "other_version": m.other_version,
                    "copied_at": {
                        shared_items.COPY_SENT: m.item.created_at, shared_items.COPY_RECEIVED: item.created_at,
                    }.get(m.basis),
                    "flags": _marks(flags.get(m.item.pk, []), other),
                    **_uses(there[m.item.pk]),
                }
                for m in matches
            ],
            "differs": reasons[pk],
        }

    return {
        "total": len(rows), "page": page, "page_size": PAGE_SIZE,
        "case": {"code": other.code, "label": other.display_label},
        "rows": [row(pk) for pk in shown],
    }

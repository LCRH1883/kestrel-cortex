"""Where a found file belongs: with the evidence, or with the correspondence.

Letters and emails are stored like evidence, so a match in one comes back as an ``evidence_passage`` or
``evidence_item`` too. ``EvidenceItem.area`` says which it is. A caller may ask for one place by adding it to the
kind: ``evidence_passage.correspondence`` or ``evidence_passage.evidence``. A plain kind means both, as before.
"""

from __future__ import annotations

from collections.abc import Iterable

from caseorg_core.citations.services import current_run_ids

SPLIT_KINDS = ("evidence_passage", "evidence_item")
EVIDENCE = "evidence"
CORRESPONDENCE = "correspondence"  # also the EvidenceItem.area of a letter or email (correspondence.services.ingest)
PLACES = frozenset({EVIDENCE, CORRESPONDENCE})

Asked = dict[str, frozenset[str]]


def place_of(area: str) -> str:
    return CORRESPONDENCE if area == CORRESPONDENCE else EVIDENCE


def read(kinds: Iterable[str] | None, known: set[str]) -> Asked:
    """The kinds asked for, each with the places it may come from. Empty when none is known: search everything."""
    asked: Asked = {}
    for token in kinds or ():
        kind, _, place = token.partition(".")
        if kind not in known or (place and (kind not in SPLIT_KINDS or place not in PLACES)):
            continue
        asked[kind] = asked.get(kind, frozenset()) | (frozenset({place}) if place else PLACES)
    return asked


def allows(asked: Asked, row: dict) -> bool:
    """Whether a result comes from a place asked for."""
    if row["kind"] not in SPLIT_KINDS:
        return True
    return place_of(row.get("area") or "") in asked.get(row["kind"], PLACES)


def narrow(sc, asked: Asked):
    """Read only the places asked for, so a limit on hits is not used up by the other place. Skipped when another kind
    is wanted as well: its filters may look at any file."""
    wanted = frozenset().union(*(asked.get(k, frozenset()) for k in SPLIT_KINDS))
    if not wanted or wanted == PLACES or set(asked) - {*SPLIT_KINDS, "correspondence", "approved_snippet"}:
        return sc
    sc.versions = {pk: v for pk, v in sc.versions.items() if place_of(v.evidence_item.area) in wanted}
    sc.run_ids = list(current_run_ids(list(sc.versions)).values())
    sc.narrowed = True
    return sc


def as_messages(rows: list[dict]) -> list[dict]:
    """An email in correspondence is found as a file and as a message: list it once, as the message, where it first
    came. Its passages stay."""
    messages = {r["label"]: r for r in rows if r["kind"] == "correspondence" and r.get("label")}
    out = []
    for row in rows:
        message = messages.get(row.get("label"))
        if message and row["kind"] == "evidence_item" and place_of(row.get("area") or "") == CORRESPONDENCE:
            row = {**message, "match": list(dict.fromkeys([*row["match"], *message["match"]]))}
        out.append(row)
    return out


def counts(rows: Iterable[dict]) -> dict[str, int]:
    """Passages and files found in correspondence, by the kind a caller would ask for."""
    out: dict[str, int] = {}
    for row in rows:
        if row["kind"] in SPLIT_KINDS and place_of(row.get("area") or "") == CORRESPONDENCE:
            key = f"{row['kind']}.{CORRESPONDENCE}"
            out[key] = out.get(key, 0) + 1
    return out

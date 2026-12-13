"""Shared checks for analysis writes: errors with status codes, stale revisions, scope of references."""

from __future__ import annotations

import re

from caseorg_core.cases.models import PleadingParagraph, Proceeding, ProceedingParty


class AnalysisError(Exception):
    """A refused write. ``code`` lets the UI tell stale revisions from invalid input."""

    def __init__(self, message: str, status: int = 400, code: str = "invalid"):
        super().__init__(message)
        self.status = status
        self.code = code


def check_revision(obj, expected) -> None:
    """Refuse an update based on an older copy of the record."""
    if expected is None:
        raise AnalysisError("Send the revision you edited.", 400, "revision_required")
    if int(expected) != obj.revision:
        raise AnalysisError(
            "Someone changed this record since you opened it. Reload and apply your edit again.", 409, "stale_revision"
        )


def bump(obj) -> None:
    obj.revision += 1


def party_in(proceeding: Proceeding, party_id: int | None) -> ProceedingParty | None:
    if party_id is None:
        return None
    party = ProceedingParty.objects.select_related("party").filter(id=party_id, proceeding=proceeding).first()
    if party is None:
        raise AnalysisError("That party is not in this proceeding.")
    return party


def paragraph_in(proceeding: Proceeding, paragraph_id: int | None) -> PleadingParagraph | None:
    if paragraph_id is None:
        return None
    para = PleadingParagraph.objects.select_related("version").filter(
        id=paragraph_id, version__proceeding=proceeding
    ).first()
    if para is None:
        raise AnalysisError("That pleading paragraph is not in this proceeding.")
    return para


_NUM = re.compile(r"(\d+)$")


def next_local_id(existing: list[str], prefix: str, *, proceeding: Proceeding | None = None) -> str:
    """Next free ``<prefix>N`` (P1, P2, ...). IDs are unique within a proceeding.

    With ``proceeding``, the number comes from that proceeding's label series (sync/labels.py), so
    a synced desktop numbers from its own reserved block. On the hub a deleted highest ID is still
    reused, exactly as before.
    """
    highest = 0
    for value in existing:
        if value.startswith(prefix) and (m := _NUM.search(value)):
            highest = max(highest, int(m.group(1)))
    if proceeding is None:
        return f"{prefix}{highest + 1}"
    from caseorg_core.sync.labels import NoLabelBlock, analysis_series, next_number, next_provisional_label

    series = analysis_series(proceeding, prefix)
    try:
        return f"{prefix}{next_number(series, floor=highest + 1, reuse=True)}"
    except NoLabelBlock:
        taken = set(existing)
        while True:
            candidate = next_provisional_label(prefix, series, tag_len=4)
            if candidate not in taken:
                return candidate


def party_payload(pp: ProceedingParty | None) -> dict | None:
    from caseorg_core.cases.api import ProceedingPartySerializer

    return ProceedingPartySerializer(pp).data if pp is not None else None


def paragraph_payload(p: PleadingParagraph | None) -> dict | None:
    from caseorg_core.cases.api import ParagraphRefSerializer

    return ParagraphRefSerializer(p).data if p is not None else None

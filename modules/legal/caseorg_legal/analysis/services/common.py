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


def text_place(anchor) -> str:
    """"TR-0002 45:4–45:5" for a passage in a plain-text transcript, whose stored page only counts the pages of the
    file. Blank for every other source: its page, message or cells are what it is known by."""
    from caseorg_core.citations.services import TEXT_KINDS, passage_place

    if anchor.page_start is None or anchor.version.kind not in TEXT_KINDS:
        return ""
    return passage_place(anchor.version, anchor, anchor.page_start, anchor.page_end)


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
    from caseorg_legal.register.visibility import visible_legacy_pleadings

    para = visible_legacy_pleadings(proceeding, [paragraph_id]).select_related("version").first()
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
